"""Which predicates, types and names the data actually uses, read once.

Unlike the ontology, this is read from instance triples, so it works on a
store that declares no RDFS at all. One query lists every predicate with the
types of the subjects that state it, and the enumeration-value IRIs the data
points at; everything is then partitioned by namespace in memory. The compiler
consults it for every property and collection hop it lowers, and alias
detection reads the names of each namespace the data states.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from lazycim._names import property_name
from lazycim.constants import RDF_TYPE

#: Runs one SPARQL query and returns its rows, counting it under ``kind``.
QueryFunction = Callable[..., list[dict[str, str]]]

#: Splits an IRI into ``(namespace, local name)``.
SplitFunction = Callable[[str], tuple[str, str]]

#: Every predicate with the type of each subject that states it (the type is
#: absent for an untyped subject), and, in the same pass, every IRI object that
#: reads as an enumeration value (``...#LimitKind.highVoltage``): the last
#: segment carries a dot. A resource is named ``#_uuid`` or ``urn:uuid:...``,
#: which has none.
_CATALOG_QUERY = """
SELECT DISTINCT ?predicate ?type ?value
WHERE {
    { ?subject ?predicate ?object .
      OPTIONAL { ?subject a ?type } }
    UNION
    { ?subject ?other ?value .
      FILTER(isIRI(?value) && REGEX(STR(?value), "[#/][^#/.]+[.][^#/]+$")) }
}
"""


@dataclass(frozen=True)
class NamespacePredicates:
    """The predicates of one namespace, indexed both ways the compiler asks."""

    #: Local property name -> every predicate with it, e.g. ``name`` ->
    #: ``IdentifiedObject.name`` and ``Terminal.name``.
    by_name: dict[str, tuple[str, ...]]
    #: Owning class -> its dotted predicates, e.g. ``Terminal`` ->
    #: ``Terminal.ConnectivityNode``.
    by_owner: dict[str, tuple[str, ...]]

    @classmethod
    def from_uris(cls, namespace: str, uris: Iterable[str]) -> NamespacePredicates:
        """Index predicate URIs, all of which start with `namespace`."""
        by_name: defaultdict[str, set[str]] = defaultdict(set)
        by_owner: defaultdict[str, set[str]] = defaultdict(set)
        for uri in uris:
            by_name[property_name(uri)].add(uri)
            owner, dot, _ = uri.removeprefix(namespace).partition(".")
            if dot:
                by_owner[owner].add(uri)
        return cls(_sorted_values(by_name), _sorted_values(by_owner))

    @classmethod
    def from_any(cls, uris: Iterable[str], split: SplitFunction) -> NamespacePredicates:
        """Index predicate URIs of any namespace, cutting each with `split`."""
        by_name: defaultdict[str, set[str]] = defaultdict(set)
        by_owner: defaultdict[str, set[str]] = defaultdict(set)
        for uri in uris:
            by_name[property_name(uri)].add(uri)
            owner, dot, _ = split(uri)[1].partition(".")
            if dot:
                by_owner[owner].add(uri)
        return cls(_sorted_values(by_name), _sorted_values(by_owner))


def _sorted_values(index: dict[str, set[str]]) -> dict[str, tuple[str, ...]]:
    """Freeze each set as a sorted tuple, so lookups are deterministic."""
    return {key: tuple(sorted(uris)) for key, uris in index.items()}


@dataclass(frozen=True)
class _Index:
    """Everything one read of the data says, indexed for lookup."""

    #: Namespace -> its predicates.
    by_namespace: dict[str, NamespacePredicates]
    #: The same, over every namespace at once.
    everywhere: NamespacePredicates
    #: Type IRI -> the predicates its subjects state.
    used_on: dict[str, frozenset[str]]
    #: Local class name -> the type IRIs the data states with it.
    types: dict[str, tuple[str, ...]]
    #: Namespace -> the distinct local names the data states in it.
    names: dict[str, frozenset[str]]


class PredicateCatalog:
    """Predicate, type and name indexes of the data, discovered on first use.

    Parameters
    ----------
    query : Callable
        Runs a SPARQL query (``CIMRepository._query``).
    split : Callable | None
        Splits an IRI into its namespace and local name; the namespace
        registry's. Defaults to cutting at the last ``#`` or ``/``.
    """

    def __init__(self, query: QueryFunction, split: SplitFunction | None = None):
        self._query = query
        self._split = split or _plain_split
        self._loaded = False
        self._pairs: set[tuple[str, str | None]] = set()
        self._values: set[str] = set()
        self._index_cache: _Index | None = None

    def clear(self) -> None:
        """Forget everything, so the next lookup re-reads the data."""
        self._loaded = False
        self._pairs = set()
        self._values = set()
        self._index_cache = None

    def add(self, predicate: str, subject_type: str | None = None) -> None:
        """Record a predicate a commit just wrote, with the type of its subject.

        A catalog that was never read has nothing to keep in step: reading it
        will find what was written. For ``rdf:type`` the object is the type, so
        pass it as `subject_type`.
        """
        if not self._loaded or (predicate, subject_type) in self._pairs:
            return
        self._pairs.add((predicate, subject_type))
        self._index_cache = None

    # ======================================================
    # Lookups
    # ======================================================

    def named(self, namespace: str, name: str) -> tuple[str, ...]:
        """The predicates in `namespace` whose local property name is `name`."""
        return self._of(namespace).by_name.get(name, ())

    def owned_by(
        self, namespace: str, owner: str, target_class: str | None = None
    ) -> tuple[str, ...]:
        """The dotted predicates of `owner`, optionally only those naming `target_class`."""
        return _targeting(self._of(namespace).by_owner.get(owner, ()), target_class)

    def named_any(self, name: str) -> tuple[str, ...]:
        """The predicates, in any namespace, whose local property name is `name`."""
        return self._read().everywhere.by_name.get(name, ())

    def owned_by_any(
        self, owner: str, target_class: str | None = None
    ) -> tuple[str, ...]:
        """The dotted predicates of `owner` in any namespace, optionally naming `target_class`."""
        return _targeting(self._read().everywhere.by_owner.get(owner, ()), target_class)

    def used_on(self, class_iri: str) -> frozenset[str]:
        """The predicates stated by subjects typed `class_iri`; empty if none are."""
        return self._read().used_on.get(class_iri, frozenset())

    def types_named(self, local: str) -> tuple[str, ...]:
        """The types the data states whose local name is `local`, in any namespace."""
        return self._read().types.get(local, ())

    def data_namespaces(self) -> dict[str, frozenset[str]]:
        """Each namespace the data states, with the distinct names it states in it.

        A name is the part of an IRI after the namespace: a predicate
        (``IdentifiedObject.shortName``), a type (``OperationalLimitType``) or
        an enumeration value (``LimitKind.highVoltage``). ``rdf:type`` itself is
        not a name the data states.
        """
        return self._read().names

    # ======================================================
    # Reading
    # ======================================================

    def _of(self, namespace: str) -> NamespacePredicates:
        by_namespace = self._read().by_namespace
        if namespace not in by_namespace:
            return NamespacePredicates({}, {})
        return by_namespace[namespace]

    def _read(self) -> _Index:
        if not self._loaded:
            self._pairs = set()
            self._values = set()
            for row in self._query(_CATALOG_QUERY, kind="catalog"):
                if "predicate" in row:
                    self._pairs.add((row["predicate"], row.get("type")))
                if "value" in row:
                    self._values.add(row["value"])
            self._loaded = True
            self._index_cache = None
        if self._index_cache is None:
            self._index_cache = self._build()
        return self._index_cache

    def _build(self) -> _Index:
        predicates = {predicate for predicate, _type in self._pairs}
        grouped: defaultdict[str, set[str]] = defaultdict(set)
        for predicate in predicates:
            grouped[self._split(predicate)[0]].add(predicate)
        used_on: defaultdict[str, set[str]] = defaultdict(set)
        names: defaultdict[str, set[str]] = defaultdict(set)
        for predicate, subject_type in self._pairs:
            if subject_type is not None:
                used_on[subject_type].add(predicate)
        for predicate in predicates - {RDF_TYPE}:
            namespace, local = self._split(predicate)
            names[namespace].add(local)
        for iri in {t for _p, t in self._pairs if t is not None} | self._values:
            namespace, local = self._split(iri)
            names[namespace].add(local)
        typed: defaultdict[str, set[str]] = defaultdict(set)
        for subject_type in {t for _p, t in self._pairs if t is not None}:
            typed[self._split(subject_type)[1]].add(subject_type)
        return _Index(
            {
                namespace: NamespacePredicates.from_uris(namespace, uris)
                for namespace, uris in grouped.items()
            },
            NamespacePredicates.from_any(predicates, self._split),
            {iri: frozenset(found) for iri, found in used_on.items()},
            _sorted_values(typed),
            {namespace: frozenset(found) for namespace, found in names.items()},
        )


def _targeting(
    predicates: tuple[str, ...], target_class: str | None
) -> tuple[str, ...]:
    if target_class is None:
        return predicates
    return tuple(p for p in predicates if p.endswith(f".{target_class}"))


def _plain_split(iri: str) -> tuple[str, str]:
    separator = "#" if "#" in iri else "/"
    head, sep, local = iri.rpartition(separator)
    return (head + sep, local) if sep else ("", iri)
