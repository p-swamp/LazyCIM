"""A query result that can be brought up to date without asking the store again."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pandas import DataFrame

    from lazycim.expressions import Path
    from lazycim.query import CIMQuery

#: The name of the index: the mRID of the resource each row was matched for.
INDEX = "mRID"


def _missing(value: Any) -> bool:
    """Whether `value` stands for "the store holds nothing": None or NaN."""
    return value is None or (isinstance(value, float) and math.isnan(value))


def _differs(old: Any, new: Any) -> bool:
    if _missing(old) or _missing(new):
        return _missing(old) != _missing(new)
    return bool(old != new)


@dataclass(frozen=True)
class CellChange:
    """One value of a frame that differs after a refresh."""

    mrid: str
    column: str
    old: Any
    new: Any


@dataclass
class FrameDelta:
    """What a refresh found different in a frame.

    ``changes`` are the values that moved in rows the frame already had.
    ``added`` and ``removed`` are the mRIDs of rows that appeared or went.
    """

    changes: list[CellChange] = field(default_factory=list)
    added: list[str] = field(default_factory=list)
    removed: list[str] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.changes or self.added or self.removed)


class LiveFrame:
    """A table built from a query, which remembers how to refresh itself.

    ``df`` is the same table :meth:`CIMQuery.to_dataframe` returns, indexed by
    the mRID of the matched resource. The frame also keeps the rows the query
    matched and the columns that were projected.

    A refresh patches the values of ``df`` in place. When rows appear or go it
    replaces ``df`` with a new table, so read it from the frame each time
    rather than keeping it.
    """

    def __init__(self, query: CIMQuery, columns: dict[str, Path], depth: int = 0):
        self.query = query
        self.columns = dict(columns)
        self.depth = depth
        #: The mRID of each row's resource, by its URI.
        self._mrids: dict[str, str] = {}
        self.scope_rows, self.df = self._load()

    @property
    def _matches_nothing(self) -> bool:
        return not self.query.uris and self.query.root_class is None

    def _load(self) -> tuple[list[dict[int, str]], DataFrame]:
        import pandas as pd

        query = self.query
        if self._matches_nothing:
            return [], pd.DataFrame(columns=list(self.columns))

        plan = query._compile_plan()
        scope_count = len(plan.scope_variables)
        for column in self.columns.values():
            query._resolve_scope_index(column, scope_count)

        scope_rows = query._scope_rows(plan)
        query._prefetch_for_projection(scope_rows, self.columns, self.depth)
        return scope_rows, self._table(scope_rows, scope_count)

    def _table(self, scope_rows: list[dict[int, str]], scope_count: int) -> DataFrame:
        """The table of `scope_rows`, read from the cached objects."""
        import pandas as pd

        query = self.query
        repository = query.repository
        for row in scope_rows:
            self._mrids.setdefault(row[0], repository.from_uri(row[0]).mRID)
        records = query._records(scope_rows, self.columns, self.depth, scope_count)
        index = pd.Index([self._mrids[row[0]] for row in scope_rows], name=INDEX)
        return pd.DataFrame(records, index=index)

    def refresh(self, *, members: bool = False, force: bool = False) -> FrameDelta:
        """Bring the table up to date and report what changed.

        Reads again what the repository's cache policy has expired, in the
        same batches a projection uses, and nothing else: with nothing expired
        it costs no query.

        Parameters
        ----------
        members : bool
            Also run the query's plan again, one query, to find rows the store
            gained or lost. The policy says nothing about which rows exist, so
            without this the frame keeps the rows it was built with, and drops
            one only when its object turns out to be gone.
        force : bool
            Treat the objects of the rows as expired, whatever the policy says.
            What a column reaches through a relationship still follows the
            policy.
        """
        if self._matches_nothing:
            return FrameDelta()

        query = self.query
        repository = query.repository
        plan = query._compile_plan()
        scope_count = len(plan.scope_variables)
        before = self.df

        rows = query._scope_rows(plan) if members else self.scope_rows
        if force:
            cache = repository.object_cache
            repository.expire(*(cache[row[0]] for row in rows if row[0] in cache))

        query._prefetch_for_projection(rows, self.columns, self.depth)
        # An object the store no longer holds is evicted by the refresh.
        rows = [row for row in rows if row[0] in repository.object_cache]
        self.scope_rows = rows
        after = self._table(rows, scope_count)

        delta = FrameDelta(
            added=[m for m in after.index if m not in before.index],
            removed=[m for m in before.index if m not in after.index],
        )
        for mrid in after.index.intersection(before.index):
            for column in self.columns:
                old, new = before.at[mrid, column], after.at[mrid, column]
                if _differs(old, new):
                    delta.changes.append(CellChange(mrid, column, old, new))

        if delta.added or delta.removed:
            self.df = after
        else:
            for change in delta.changes:
                before.at[change.mrid, change.column] = change.new
        return delta
