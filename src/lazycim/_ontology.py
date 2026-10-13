"""What the store's RDFS ontology says about CIM classes, read once and cached.

Every lookup here is against triples that do not change while a repository
is open, so each answer is paid for once and then served from a cache until
:meth:`Ontology.clear`. The failure mode these caches guard against is
invisible: the answers stay correct, only the query count grows.
"""

from __future__ import annotations

from collections.abc import Callable, Sequence
from typing import Any

from loguru import logger

from lazycim._names import local_name, property_name
from lazycim._rdf import is_xsd
from lazycim.constants import (
    CIMS_DATATYPE,
    RDFS_DOMAIN,
    RDFS_RANGE,
    RDFS_SUBCLASS_OF,
    XSD_TYPE_MAP,
)
from lazycim.sparql import iri, values_block

#: Runs one SPARQL query and returns its rows, counting it under ``kind``.
QueryFunction = Callable[..., list[dict[str, str]]]

#: Root OWL/RDFS types a resource may carry that never name its CIM class.
GENERIC_TYPE_SUFFIXES = ("#Thing", "#Resource", "/Thing", "/Resource")

#: The whole schema in one read: every subclass link, and every property with
#: its domain, range and datatype. Each pattern fixes its predicate, so the
#: read costs what the vocabulary is, never what the data is.
_SCHEMA_QUERY = f"""
SELECT ?child ?parent ?property ?cls ?range ?dataType
WHERE {{
    {{ ?child <{RDFS_SUBCLASS_OF}> ?parent . }}
    UNION
    {{ ?property <{RDFS_DOMAIN}> ?cls .
       OPTIONAL {{ ?property <{RDFS_RANGE}> ?range . }}
       OPTIONAL {{ ?property <{CIMS_DATATYPE}> ?dataType . }} }}
}}
"""


def python_type(range_uri: str | None) -> type:
    """Map an XSD datatype URI to the Python type of a field with that range."""
    return XSD_TYPE_MAP.get(range_uri, Any)


class Ontology:
    """Class hierarchy, properties and schemas, as declared in RDFS."""

    def __init__(
        self,
        query: QueryFunction,
        canonical: Callable[[str], str] | None = None,
        canonical_if_known: Callable[[str], str] | None = None,
    ) -> None:
        self._query = query
        #: The IRI the ontology declares a class or predicate under, for one
        #: the data states under another namespace that is an alias of it. May
        #: read the store (to find the aliases); only asked about what the
        #: ontology itself does not mention.
        self._canonical = canonical
        #: The same, from what is already known: never reads the store.
        self._canonical_if_known = canonical_if_known
        #: rdf:type -> field types, including fields discovered on instances.
        self.schemas: dict[str, dict[str, type]] = {}
        self._ontology_schemas: dict[str, dict[str, tuple[type, str]]] = {}
        self._field_predicates: dict[str, dict[str, tuple[str, ...]]] = {}
        self._chains: dict[str, tuple[str, ...]] = {}
        #: Parent class -> its direct subclasses; None until the one query ran.
        self._children: dict[str, tuple[str, ...]] | None = None
        self._ranges: dict[str, str | None] = {}
        self._domains: dict[str, list[tuple[str, str | None]]] = {}
        #: Properties that declare a ``cims:dataType``: attributes, not links.
        self._datatypes: set[str] = set()
        #: The range each property declared, as read with its class's domain.
        self._declared_ranges: dict[str, str | None] = {}
        #: Class -> its direct superclasses, once the whole schema is read;
        #: None until then, or while the store cannot answer that read.
        self._parents: dict[str, tuple[str, ...]] | None = None

    def clear(self) -> None:
        """Forget everything, so the next lookup re-reads the ontology."""
        self.schemas.clear()
        self._ontology_schemas.clear()
        self._field_predicates.clear()
        self._chains.clear()
        self._children = None
        self._ranges.clear()
        self._domains.clear()
        self._datatypes.clear()
        self._declared_ranges.clear()
        self._parents = None

    # ======================================================
    # The whole schema, read once
    # ======================================================

    def _read_schema(self) -> bool:
        """Read every subclass link and property once; whether it is in memory.

        One query answers every later chain, domain and range lookup, for any
        class. A store that cannot answer it (an error, not an empty answer) is
        asked again next time, and meanwhile each lookup asks for its own part.
        """
        if self._parents is not None:
            return True
        try:
            rows = self._query(_SCHEMA_QUERY, kind="ontology")
        except (ValueError, KeyError):
            return False
        parents: dict[str, set[str]] = {}
        children: dict[str, set[str]] = {}
        domains: dict[str, set[tuple[str, str | None]]] = {}
        for row in rows:
            if row.get("child") and row.get("parent"):
                parents.setdefault(row["child"], set()).add(row["parent"])
                children.setdefault(row["parent"], set()).add(row["child"])
            if row.get("property") and row.get("cls"):
                prop, declared = row["property"], row.get("range")
                domains.setdefault(row["cls"], set()).add((prop, declared))
                self._declared_ranges.setdefault(prop, declared)
                self._ranges.setdefault(prop, declared)
                if row.get("dataType"):
                    self._datatypes.add(prop)
        self._parents = {cls: tuple(sorted(found)) for cls, found in parents.items()}
        self._children = {cls: tuple(sorted(found)) for cls, found in children.items()}
        for cls, properties in domains.items():
            # Sorted so a colliding local name resolves the same way on every
            # run; SPARQL does not promise an order.
            self._domains.setdefault(
                cls, sorted(properties, key=lambda item: (item[0], item[1] or ""))
            )
        return True

    # ======================================================
    # Types
    # ======================================================

    def resolve_rdf_type(self, candidates: list[str]) -> str | None:
        """Pick the most specific rdf:type among those declared on a resource."""
        if not candidates:
            return None
        meaningful = [c for c in candidates if not c.endswith(GENERIC_TYPE_SUFFIXES)]
        return self.most_specific_type(meaningful or candidates)

    def most_specific_type(self, candidates: list[str]) -> str:
        """Pick the leaf/most-derived type among candidates sharing an rdfs:subClassOf chain.

        Reasoners (e.g. GraphDB) often materialize rdf:type triples for every
        ancestor class of an instance, and SPARQL row order is not guaranteed,
        so the first candidate cannot be trusted as the leaf type.
        """
        if len(candidates) <= 1:
            return candidates[0]

        chains = {t: set(self.chain(t)) for t in candidates}
        for candidate, chain in chains.items():
            if all(other in chain for other in candidates if other != candidate):
                return candidate

        return candidates[0]

    def chain(self, rdf_type: str) -> list[str]:
        """Discover the full rdfs:subClassOf inheritance hierarchy for an RDF class.

        The result is memoized per class, including every ancestor resolved
        along the way. This is the hottest ontology lookup in the library --
        schema discovery, leaf-type resolution and range matching all walk it --
        and without the cache each walk costs one query per class, every time.

        Returns a fresh list, so a caller mutating it cannot corrupt the cache.
        """
        chain, _complete = self._resolve_chain(rdf_type, set())
        return list(chain)

    def _resolve_chain(
        self, rdf_type: str, visited: set[str]
    ) -> tuple[tuple[str, ...], bool]:
        """Resolve one class's chain, reporting whether it is safe to cache.

        `visited` holds every class met during this resolution, so a cyclic
        `rdfs:subClassOf` terminates. A class met again is either cached by
        then, or part of a cycle and already in the chain being built.

        A chain that ran into a cycle is returned but never cached, because it
        is truncated at the point the cycle was cut and is therefore not the
        answer a standalone lookup should get.
        """
        cached = self._chains.get(rdf_type)
        if cached is not None:
            return cached, True

        if rdf_type in visited:
            return (), False

        visited.add(rdf_type)
        chain = [rdf_type]
        complete = True
        try:
            if self._read_schema():
                parents = list((self._parents or {}).get(rdf_type, ()))
            else:
                rows = self._query(
                    f"SELECT ?parent WHERE {{ <{rdf_type}> "
                    f"<{RDFS_SUBCLASS_OF}> ?parent . }}",
                    kind="ontology",
                )
                parents = [row["parent"] for row in rows]
            if not parents and self._canonical is not None:
                # No parent declared: a class of a namespace the data states
                # beside the ontology's has its hierarchy under the ontology's
                # name. (A class that is not an alias has the same IRI.)
                twin = self._canonical(rdf_type)
                parents = [twin] if twin != rdf_type else []
            for parent in parents:
                ancestors, ancestors_complete = self._resolve_chain(parent, visited)
                chain.extend(ancestors)
                complete = complete and ancestors_complete
        except (ValueError, KeyError):
            pass

        resolved = tuple(dict.fromkeys(chain))
        if complete:
            self._chains[rdf_type] = resolved
        return resolved, complete

    def descendants(self, class_iri: str) -> tuple[str, ...]:
        """The class and every class beneath it, however deep.

        The whole hierarchy is read once, in one query, and every later answer
        is served from it: the downward counterpart of :meth:`chain`, which
        walks up one class at a time. The class itself is first and the rest
        sorted, so the same store always gives the same list. A class the
        ontology does not mention has only itself, and a cyclic
        ``rdfs:subClassOf`` terminates, listing each class once.
        """
        children = self._subclasses()
        seen = {class_iri}
        frontier = [class_iri]
        while frontier:
            next_frontier = []
            for parent in frontier:
                for child in children.get(parent, ()):
                    if child not in seen:
                        seen.add(child)
                        next_frontier.append(child)
            frontier = next_frontier
        return (class_iri, *sorted(seen - {class_iri}))

    def _subclasses(self) -> dict[str, tuple[str, ...]]:
        """Parent -> direct subclasses, read once. Empty when the store cannot say."""
        if self._children is not None:
            return self._children
        if self._read_schema():
            return self._children or {}
        try:
            rows = self._query(
                f"SELECT ?child ?parent WHERE {{ ?child <{RDFS_SUBCLASS_OF}> ?parent . }}",
                kind="ontology",
            )
        except (ValueError, KeyError):
            # Not cached: a store that failed is asked again, not taken to
            # have no hierarchy.
            return {}
        grouped: dict[str, set[str]] = {}
        for row in rows:
            grouped.setdefault(row["parent"], set()).add(row["child"])
        self._children = {parent: tuple(sorted(c)) for parent, c in grouped.items()}
        return self._children

    # ======================================================
    # Properties
    # ======================================================

    def domain_properties(
        self, classes: Sequence[str]
    ) -> dict[str, list[tuple[str, str | None]]]:
        """Return `{class: [(property, range), ...]}` for every class given.

        Asked for the whole inheritance chain in one query rather than one per
        class: a CGMES leaf sits six levels deep, so the per-class form costs
        six round trips to learn one schema. Once the whole schema is read,
        every class is answered from it.
        """
        if self._read_schema():
            return {cls: self._domains.get(cls, []) for cls in classes}
        unknown = [cls for cls in classes if cls not in self._domains]

        if unknown:
            rows = self._query(
                f"""
                SELECT ?cls ?property ?range ?dataType
                WHERE {{
                    {values_block("?cls", unknown)}
                    ?property <{RDFS_DOMAIN}> ?cls .
                    OPTIONAL {{ ?property <{RDFS_RANGE}> ?range . }}
                    OPTIONAL {{ ?property <{CIMS_DATATYPE}> ?dataType . }}
                }}
                """,
                kind="ontology",
            )

            discovered: dict[str, set[tuple[str, str | None]]] = {
                cls: set() for cls in unknown
            }
            for row in rows:
                # A property with several datatypes would otherwise repeat.
                discovered[row["cls"]].add((row["property"], row.get("range")))
                self._declared_ranges.setdefault(row["property"], row.get("range"))
                if row.get("dataType"):
                    self._datatypes.add(row["property"])

            for cls, properties in discovered.items():
                # Sorted so a colliding local name resolves the same way on
                # every run; SPARQL does not promise an order.
                self._domains[cls] = sorted(
                    properties, key=lambda item: (item[0], item[1] or "")
                )

        return {cls: self._domains[cls] for cls in classes}

    def discovered_domain(self, cls: str) -> list[tuple[str, str | None]]:
        """The properties of `cls` already discovered; never queries."""
        return self._domains.get(cls, [])

    def range_of(self, predicate_uri: str) -> str | None:
        """Return the rdfs:range URI declared for `predicate_uri`, if any.

        Memoized including the absent case: this is called once per ontology
        predicate while resolving a relationship, so an uncached miss is
        re-queried on every attribute access.
        """
        if predicate_uri in self._ranges:
            return self._ranges[predicate_uri]

        if self._read_schema():
            declared = self._declared_ranges.get(predicate_uri)
        else:
            rows = self._query(
                f"SELECT ?range WHERE {{ {iri(predicate_uri)} <{RDFS_RANGE}> ?range . }}",
                kind="ontology",
            )
            declared = rows[0]["range"] if rows else None
        if declared is None and self._canonical is not None:
            twin = self._canonical(predicate_uri)
            if twin != predicate_uri:
                declared = self.range_of(twin)
        self._ranges[predicate_uri] = declared
        return declared

    def is_attribute(self, predicate_uri: str) -> bool:
        """Say whether ``predicate_uri`` is a literal attribute rather than a link.

        An attribute declares a ``cims:dataType``, or a range in XML Schema. It
        answers from what the domain queries already read, so it never costs a
        query, and is False for a predicate whose class has not been read.
        """
        predicate_uri = self._known_twin(predicate_uri)
        return predicate_uri in self._datatypes or is_xsd(
            self._declared_ranges.get(predicate_uri)
        )

    def declared_range(self, predicate_uri: str) -> str | None:
        """The range read with ``predicate_uri``'s class, without a query of its own."""
        return self._declared_ranges.get(self._known_twin(predicate_uri))

    def _known_twin(self, predicate_uri: str) -> str:
        """The ontology's name for a predicate, if it is already known to have one."""
        # A fast path only: a predicate the ontology declared is not an alias.
        if (
            predicate_uri in self._declared_ranges  # pragma: no mutate
            or self._canonical_if_known is None
        ):
            return predicate_uri
        return self._canonical_if_known(predicate_uri)

    def range_matches(self, range_uri: str | None, concrete_rdf_type: str) -> bool:
        """Return True if `concrete_rdf_type` is (or is a subclass of) `range_uri`.

        Real ontologies often declare a relationship's range as an ancestor class
        (e.g. `Measurement.Terminal` ranges over `ACDCTerminal`, not `Terminal`).
        """
        if range_uri is None:
            return False
        return range_uri in self.chain(concrete_rdf_type)

    # ======================================================
    # Schemas
    # ======================================================

    def schema(self, rdf_type: str) -> dict[str, type]:
        """Discover property names and types for an RDF type via ontology domain/range."""
        if rdf_type in self.schemas:
            return self.schemas[rdf_type]

        schema: dict[str, type] = {"mRID": str}
        try:
            for property_uri, range_uri in self._chain_properties(rdf_type):
                schema[property_name(property_uri)] = python_type(range_uri)
        except (ValueError, KeyError) as error:
            logger.trace("No ontology schema for {}: {}", rdf_type, error)

        self.schemas[rdf_type] = schema
        return schema

    def ontology_schema(
        self, class_name: str, namespace: str
    ) -> dict[str, tuple[type, str]]:
        """Discover field -> (type, predicate) strictly from the ontology (no discovered fields).

        `class_name` in `namespace`; see :meth:`ontology_schema_for`.
        """
        return self.ontology_schema_for(f"{namespace}{class_name}")

    def ontology_schema_for(self, class_iri: str) -> dict[str, tuple[type, str]]:
        """Discover field -> (type, predicate) for one class, strictly from the ontology.

        Fields discovered on instances are never included. Every class has an
        ``mRID`` field, so it is always present, even when the ontology does not
        declare it.
        """
        if class_iri in self._ontology_schemas:
            return self._ontology_schemas[class_iri]

        schema: dict[str, tuple[type, str]] = {
            "mRID": (str, self._mrid_predicate(class_iri)),
        }
        for property_uri, range_uri in self._chain_properties(class_iri):
            schema[property_name(property_uri)] = (python_type(range_uri), property_uri)

        self._ontology_schemas[class_iri] = schema
        return schema

    def field_predicates_for(self, class_iri: str) -> dict[str, tuple[str, ...]]:
        """Field -> every predicate that name can mean on one class.

        A short name can be declared more than once on a class's chain: in two
        namespaces (``cim:`` and ``eu:`` both declare ``shortName``), or by two
        classes of one namespace (``IdentifiedObject.name``, ``Terminal.name``).
        They are listed leaf first, ancestors after, so the last is the one
        :meth:`ontology_schema_for` keeps: what the name meant before
        namespaces were told apart. ``mRID`` is always there.
        """
        if class_iri in self._field_predicates:
            return self._field_predicates[class_iri]

        found: dict[str, list[str]] = {}
        for property_uri, _range in self._chain_properties(class_iri):
            predicates = found.setdefault(property_name(property_uri), [])
            if property_uri not in predicates:
                predicates.append(property_uri)
        found.setdefault("mRID", [self._mrid_predicate(class_iri)])

        resolved = {name: tuple(predicates) for name, predicates in found.items()}
        self._field_predicates[class_iri] = resolved
        return resolved

    def _mrid_predicate(self, class_iri: str) -> str:
        """The ``mRID`` predicate of a class whose ontology does not declare one.

        The one of its ``IdentifiedObject`` ancestor, which is where CIM
        declares it: a Network Code class in ``nc:`` takes ``cu:``'s, not its
        own. A class with no such ancestor takes its own namespace's.
        """
        for ancestor in self.chain(class_iri):
            if local_name(ancestor) == "IdentifiedObject":
                return f"{ancestor}.mRID"
        namespace = class_iri[: len(class_iri) - len(local_name(class_iri))]
        return f"{namespace}IdentifiedObject.mRID"

    def _chain_properties(self, rdf_type: str) -> list[tuple[str, str | None]]:
        """Every `(property, range)` declared on the class and its ancestors.

        Leaf first, ancestors after, so a caller writing them into a dict lets
        the most distant ancestor win a colliding local name. Preserved
        deliberately -- it is what makes `name` resolve to IdentifiedObject.name.
        """
        chain = self.chain(rdf_type)
        by_class = self.domain_properties(chain)
        return [prop for cls in chain for prop in by_class[cls]]
