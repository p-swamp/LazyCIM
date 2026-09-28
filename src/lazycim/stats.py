"""Counters for the work a repository asks of its backend.

Every read goes through :meth:`CIMRepository._query` and every write through
the repository's commit path, so counting in those two places gives an
accurate picture of the round trips an operation costs. Over a remote
triplestore that count, not the local CPU time, is what a user waits for.
"""

from __future__ import annotations

from collections import Counter
from dataclasses import dataclass, field, replace

#: Query kinds recorded in :attr:`QueryStats.by_kind`.
#:
#: ``ontology``   schema discovery: subClassOf, domain and range lookups
#: ``instance``   loading the triples of concrete resources
#: ``plan``       executing a compiled :class:`~lazycim.query.CIMQuery`
#: ``catalog``    discovering the predicate names available in a namespace
#: ``lookup``     resolving an identifier, such as mRID to URI
#: ``other``      anything not yet attributed
QUERY_KINDS = ("ontology", "instance", "plan", "catalog", "lookup", "other")


@dataclass
class QueryStats:
    """A snapshot of backend work, or the difference between two snapshots."""

    queries: int = 0
    rows: int = 0
    seconds: float = 0.0
    by_kind: Counter[str] = field(default_factory=Counter)
    write_calls: int = 0
    triples_written: int = 0
    triples_removed: int = 0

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
        self.queries = 0
        self.rows = 0
        self.seconds = 0.0
        self.by_kind.clear()
        self.write_calls = 0
        self.triples_written = 0
        self.triples_removed = 0

    def __sub__(self, other: QueryStats) -> QueryStats:
        """Return the work done between ``other`` and this snapshot."""
        if not isinstance(other, QueryStats):
            return NotImplemented
        return QueryStats(
            queries=self.queries - other.queries,
            rows=self.rows - other.rows,
            seconds=self.seconds - other.seconds,
            by_kind=Counter(self.by_kind) - Counter(other.by_kind),
            write_calls=self.write_calls - other.write_calls,
            triples_written=self.triples_written - other.triples_written,
            triples_removed=self.triples_removed - other.triples_removed,
        )

    def __repr__(self) -> str:
        kinds = ", ".join(
            f"{kind}={count}" for kind, count in sorted(self.by_kind.items()) if count
        )
        return (
            f"QueryStats(queries={self.queries}, rows={self.rows}, "
            f"seconds={self.seconds:.3f}, writes={self.write_calls}"
            + (f", {kinds}" if kinds else "")
            + ")"
        )


__all__ = ["QUERY_KINDS", "QueryStats"]
