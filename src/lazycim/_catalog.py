"""Which predicates a namespace actually uses, discovered once from the data.

Unlike the ontology, this is read from instance triples, so it works on a
store that declares no RDFS at all. It costs one query per namespace, and
the compiler consults it for every property and collection hop it lowers.
"""

from __future__ import annotations

from collections import defaultdict
from collections.abc import Callable, Iterable
from dataclasses import dataclass

from lazycim._names import property_name
from lazycim.sparql import literal

#: Runs one SPARQL query and returns its rows, counting it under ``kind``.
QueryFunction = Callable[..., list[dict[str, str]]]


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


def _sorted_values(index: dict[str, set[str]]) -> dict[str, tuple[str, ...]]:
    """Freeze each set as a sorted tuple, so lookups are deterministic."""
    return {key: tuple(sorted(uris)) for key, uris in index.items()}


class PredicateCatalog:
    """Per-namespace predicate indexes, each discovered on first use."""

    def __init__(self, query: QueryFunction) -> None:
        self._query = query
        self._namespaces: dict[str, NamespacePredicates] = {}

    def clear(self) -> None:
        """Forget every namespace, so the next lookup re-reads the data."""
        self._namespaces.clear()

    def named(self, namespace: str, name: str) -> tuple[str, ...]:
        """The predicates in `namespace` whose local property name is `name`."""
        return self._index(namespace).by_name.get(name, ())

    def owned_by(
        self, namespace: str, owner: str, target_class: str | None = None
    ) -> tuple[str, ...]:
        """The dotted predicates of `owner`, optionally only those naming `target_class`."""
        predicates = self._index(namespace).by_owner.get(owner, ())
        if target_class is None:
            return predicates
        return tuple(p for p in predicates if p.endswith(f".{target_class}"))

    def _index(self, namespace: str) -> NamespacePredicates:
        if namespace not in self._namespaces:
            rows = self._query(
                f"""
                SELECT DISTINCT ?predicate
                WHERE {{
                    ?subject ?predicate ?object .
                    FILTER(STRSTARTS(STR(?predicate), {literal(namespace)}))
                }}
                """,
                kind="catalog",
            )
            self._namespaces[namespace] = NamespacePredicates.from_uris(
                namespace, (row["predicate"] for row in rows)
            )
        return self._namespaces[namespace]
