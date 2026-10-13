"""Which predicates each class and each property name can mean, read once.

The vocabulary answers it: each property's ``rdfs:domain`` says whose it is,
and ``rdfs:subClassOf`` passes it down to the subclasses. That read fixes a
predicate in every lookup, so its cost follows the size of the vocabulary,
never of the store. Only a store that declares no RDFS at all is asked about
its instance triples instead -- every predicate with the types of the
subjects that state it -- because nothing else can answer there. The
compiler consults the catalog for every property and collection hop it lowers.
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

_RDFS = "http://www.w3.org/2000/01/rdf-schema#"

#: What the vocabulary says: each property with its domain, and each class
#: with its direct superclasses. Every pattern fixes its predicate.
_SCHEMA_QUERY = f"""
SELECT DISTINCT ?predicate ?type ?class ?parent
WHERE {{
    {{ ?predicate <{_RDFS}domain> ?type . }}
    UNION
    {{ ?class <{_RDFS}subClassOf> ?parent . }}
}}
"""

#: For a store with no vocabulary: every predicate with the type of each
#: subject that states it (absent for an untyped subject). This reads every
#: triple, so it is asked only when the vocabulary says nothing.
_DATA_QUERY = """
SELECT DISTINCT ?predicate ?type
WHERE {
    ?subject ?predicate ?object .
    OPTIONAL { ?subject a ?type }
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
    """Everything one read says, indexed for lookup."""

    #: Namespace -> its predicates.
    by_namespace: dict[str, NamespacePredicates]
    #: The same, over every namespace at once.
    everywhere: NamespacePredicates
    #: Type IRI -> the predicates its objects can state, inherited ones too.
    used_on: dict[str, frozenset[str]]
    #: Local class name -> the type IRIs with it.
    types: dict[str, tuple[str, ...]]


class PredicateCatalog:
    """Predicate and type indexes, read from the vocabulary on first use.

    Parameters
    ----------
    query : Callable
        Runs a SPARQL query (``CIMRepository._query``).
    split : Callable | None
        Splits an IRI into its namespace and local name; the namespace
        registry's. Defaults to cutting at the last ``#`` or ``/``.
    has_schema : Callable | None
        Whether the store declares a vocabulary (the registry's
        ``has_ontology``); without one, only the instance triples are read.
        Defaults to asking the vocabulary first.
    """

    def __init__(
        self,
        query: QueryFunction,
        split: SplitFunction | None = None,
        has_schema: Callable[[], bool] | None = None,
    ):
        self._query = query
        self._split = split or _plain_split
        self._has_schema = has_schema or (lambda: True)
        self._loaded = False
        self._pairs: set[tuple[str, str | None]] = set()
        self._parents: dict[str, set[str]] = {}
        self._index_cache: _Index | None = None

    def clear(self) -> None:
        """Forget everything, so the next lookup reads again."""
        self._loaded = False
        self._pairs = set()
        self._parents = {}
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
        """The predicates an object typed `class_iri` can state; empty if unknown."""
        return self._read().used_on.get(class_iri, frozenset())

    def types_named(self, local: str) -> tuple[str, ...]:
        """The types whose local name is `local`, in any namespace."""
        return self._read().types.get(local, ())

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
            self._parents = {}
            if self._has_schema():
                for row in self._query(_SCHEMA_QUERY, kind="catalog"):
                    if "predicate" in row:
                        self._pairs.add((row["predicate"], row.get("type")))
                    if "class" in row and "parent" in row:
                        self._parents.setdefault(row["class"], set()).add(
                            row["parent"]
                        )
            if not self._pairs:
                for row in self._query(_DATA_QUERY, kind="catalog"):
                    if "predicate" in row:
                        self._pairs.add((row["predicate"], row.get("type")))
            self._loaded = True
            self._index_cache = None
        if self._index_cache is None:
            self._index_cache = self._build()
        return self._index_cache

    def _ancestors(self, iri: str) -> set[str]:
        """`iri` and every class above it, through the subclass links."""
        seen = {iri}
        pending = [iri]
        while pending:
            for parent in self._parents.get(pending.pop(), ()):
                if parent not in seen:
                    seen.add(parent)
                    pending.append(parent)
        return seen

    def _build(self) -> _Index:
        predicates = {predicate for predicate, _type in self._pairs} - {RDF_TYPE}
        grouped: defaultdict[str, set[str]] = defaultdict(set)
        for predicate in predicates:
            grouped[self._split(predicate)[0]].add(predicate)
        own: defaultdict[str, set[str]] = defaultdict(set)
        for predicate, subject_type in self._pairs:
            if subject_type is not None and predicate != RDF_TYPE:
                own[subject_type].add(predicate)
        classes = (
            set(own)
            | set(self._parents)
            | {p for parents in self._parents.values() for p in parents}
        )
        used_on = {
            iri: frozenset(
                p for ancestor in self._ancestors(iri) for p in own.get(ancestor, ())
            )
            for iri in classes
        }
        typed: defaultdict[str, set[str]] = defaultdict(set)
        for iri in classes:
            typed[self._split(iri)[1]].add(iri)
        return _Index(
            {
                namespace: NamespacePredicates.from_uris(namespace, uris)
                for namespace, uris in grouped.items()
            },
            NamespacePredicates.from_any(predicates, self._split),
            used_on,
            _sorted_values(typed),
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
