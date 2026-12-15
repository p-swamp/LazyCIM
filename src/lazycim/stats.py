"""Counters for the work a repository asks of its backend.

Every read goes through :meth:`CIMRepository._query` and every write through
the repository's commit path, so counting in those two places gives an
accurate picture of the round trips an operation costs. Over a remote
triplestore that count, not the local CPU time, is what a user waits for.

The cache counters say why a read did or did not cost a round trip: an object
served from the cache is a hit, one whose fields expired is refreshed, and one
the store no longer holds is evicted.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, fields, replace

#: Query kinds recorded in :attr:`QueryStats.by_kind`.
#:
#: ``ontology``   schema discovery: subClassOf, domain and range lookups
#: ``instance``   loading the triples of concrete resources
#: ``refresh``    reloading cached resources whose fields expired
#: ``plan``       executing a compiled :class:`~lazycim.query.CIMQuery`
#: ``catalog``    discovering the predicate names available in a namespace
#: ``lookup``     resolving an identifier, such as mRID to URI
#: ``probe``      fingerprinting the store to see whether it changed
#: ``history``    netting a commit against the store and describing its objects,
#:                reading the history, and asking once whether the store keeps one
#: ``other``      anything not yet attributed
QUERY_KINDS = (
    "ontology",
    "instance",
    "refresh",
    "plan",
    "catalog",
    "lookup",
    "probe",
    "history",
    "other",
)

#: Counters shown by ``repr`` only when non-zero, under these names.
_CACHE_COUNTERS = {
    "cache_hits": "hits",
    "objects_expired": "expired",
    "objects_refreshed": "refreshed",
    "objects_evicted": "evicted",
}


@dataclass
class QueryStats:
    """A snapshot of backend work, or the difference between two snapshots.

    Attributes
    ----------
    cache_hits : int
        Lookups by URI or mRID answered from the cache.
    objects_expired : int
        Cached objects found expired, on a read or while loading a batch.
    objects_refreshed : int
        Cached objects reloaded in place.
    objects_evicted : int
        Cached objects dropped because the store no longer holds them.
    """

    queries: int = 0
    rows: int = 0
    seconds: float = 0.0
    by_kind: Counter[str] = field(default_factory=Counter)
    write_calls: int = 0
    triples_written: int = 0
    triples_removed: int = 0
    cache_hits: int = 0
    objects_expired: int = 0
    objects_refreshed: int = 0
    objects_evicted: int = 0

    def record_query(self, kind: str, rows: int, seconds: float) -> None:
        """Count one executed query."""
        self.queries += 1
        self.rows += rows
        self.seconds += seconds
        self.by_kind[kind] += 1

    def record_write(self, written: int = 0, removed: int = 0) -> None:
        """Count one backend write call and the triples it carried."""
        self.write_calls += 1
        self.triples_written += written
        self.triples_removed += removed

    def copy(self) -> QueryStats:
        """Return an independent copy, so a later mutation cannot alter it."""
        return replace(self, by_kind=Counter(self.by_kind))

    def reset(self) -> None:
        """Zero every counter in place."""
        for counter in fields(self):
            if counter.name == "by_kind":
                self.by_kind.clear()
            else:
                setattr(self, counter.name, type(getattr(self, counter.name))())

    def __sub__(self, other: QueryStats) -> QueryStats:
        """Return the work done between ``other`` and this snapshot."""
        if not isinstance(other, QueryStats):
            return NotImplemented
        return QueryStats(
            **{
                counter.name: (
                    Counter(self.by_kind) - Counter(other.by_kind)
                    if counter.name == "by_kind"
                    else getattr(self, counter.name) - getattr(other, counter.name)
                )
                for counter in fields(self)
            }
        )

    def __repr__(self) -> str:
        kinds = ", ".join(
            f"{kind}={count}" for kind, count in sorted(self.by_kind.items()) if count
        )
        cache = ", ".join(
            f"{label}={getattr(self, name)}"
            for name, label in _CACHE_COUNTERS.items()
            if getattr(self, name)
        )
        return (
            f"QueryStats(queries={self.queries}, rows={self.rows}, "
            f"seconds={self.seconds:.3f}, writes={self.write_calls}"
            + (f", {kinds}" if kinds else "")
            + (f", {cache}" if cache else "")
            + ")"
        )


__all__ = ["QUERY_KINDS", "QueryStats"]
