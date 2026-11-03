"""A query result that can be brought up to date without asking the store again."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections.abc import Sequence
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
            # An mRID never changes, so it is read once, when its row appears.
            if row[0] not in self._mrids:
                self._mrids[row[0]] = repository.from_uri(row[0]).mRID
        records = query._records(scope_rows, self.columns, self.depth, scope_count)
        index = pd.Index([self._mrids[row[0]] for row in scope_rows], name=INDEX)
        return pd.DataFrame(records, index=index)

    def refresh(self, *, members: bool = False, force: bool = False) -> FrameDelta:
        """Bring the table up to date and report what changed.

        Reads again what the repository's cache policy has expired, in the
        same batches a projection uses, and nothing else: with nothing expired
        it costs no query. To refresh several frames at once for fewer queries,
        see :func:`refresh_frames`.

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
        return refresh_frames([self], members=members, force=force)[0]

    def _apply(self, rows: list[dict[int, str]]) -> FrameDelta:
        """Read the table of `rows` again, and say how it differs from the last."""
        query = self.query
        scope_count = len(query._compile_plan().scope_variables)
        before = self.df

        query._prefetch_for_projection(rows, self.columns, self.depth)
        self.scope_rows = rows
        after = self._table(rows, scope_count)

        delta = FrameDelta(
            added=[m for m in after.index if m not in before.index],
            removed=[m for m in before.index if m not in after.index],
        )
        # Compared as whole columns first, so only a cell that may have moved
        # is looked at one by one. NaN is never equal to itself, which makes
        # every missing cell a candidate that `_differs` then settles.
        kept = after.index.intersection(before.index)
        columns = list(self.columns)
        if len(kept) and columns:
            old = before.loc[kept, columns].to_numpy(dtype=object)
            new = after.loc[kept, columns].to_numpy(dtype=object)
            for row, col in zip(*(old != new).nonzero(), strict=True):
                if _differs(old[row, col], new[row, col]):
                    delta.changes.append(
                        CellChange(
                            kept[row], columns[col], old[row, col], new[row, col]
                        )
                    )

        if delta.added or delta.removed:
            self.df = after
        else:
            for change in delta.changes:
                before.at[change.mrid, change.column] = change.new
        return delta

    @property
    def _is_plain(self) -> bool:
        """Whether the plan is only "every instance of a class"."""
        query = self.query
        return (
            query.root_class is not None
            and not query.traversal
            and not query.expressions
        )


def refresh_frames(
    frames: Sequence[LiveFrame], *, members: bool = False, force: bool = False
) -> list[FrameDelta]:
    """Refresh many frames for fewer queries than refreshing each.

    What each frame holds is read again in one batch, not one per frame, and
    with ``members`` the plans of frames that match every instance of a class
    run as one query. The result is what each frame's
    :meth:`~LiveFrame.refresh` would have returned, in the order of ``frames``.
    """
    live = [frame for frame in frames if not frame._matches_nothing]
    rows = {id(frame): frame.scope_rows for frame in live}
    if members:
        rows.update(_members(live))

    for repository, uris in _roots(live, rows):
        repository.prefetch(uris, fresh=force)

    # An object the store no longer holds is evicted by the refresh.
    for frame in live:
        cache = frame.query.repository.object_cache
        rows[id(frame)] = [row for row in rows[id(frame)] if row[0] in cache]

    deltas = {id(frame): frame._apply(rows[id(frame)]) for frame in live}
    return [deltas.get(id(frame), FrameDelta()) for frame in frames]


def _roots(
    frames: Sequence[LiveFrame], rows: dict[int, list[dict[int, str]]]
) -> list[tuple[Any, list[str]]]:
    """Per repository, the URIs of every frame's rows."""
    found: list[tuple[Any, list[str]]] = []
    for frame in frames:
        repository = frame.query.repository
        uris = next((u for r, u in found if r is repository), None)
        if uris is None:
            uris = []
            found.append((repository, uris))
        uris.extend(row[0] for row in rows[id(frame)])
    return found


def _members(frames: Sequence[LiveFrame]) -> dict[int, list[dict[int, str]]]:
    """The rows each frame's plan matches now, from as few queries as possible.

    Frames matching every instance of a class share one query; any other asks
    its own.
    """
    found: dict[int, list[dict[int, str]]] = {}
    plain = [frame for frame in frames if frame._is_plain]
    for frame in frames:
        if frame not in plain:
            query = frame.query
            found[id(frame)] = query._scope_rows(query._compile_plan())

    for repository in {
        id(f.query.repository): f.query.repository for f in plain
    }.values():
        group = [f for f in plain if f.query.repository is repository]
        branches = [
            f"{{ {f.query._compile_plan().patterns} BIND({i} AS ?frame) }}"
            for i, f in enumerate(group)
        ]
        union = " UNION ".join(branches)
        answer = repository._query(
            f"SELECT DISTINCT ?frame ?root WHERE {{ {union} }}", kind="plan"
        )
        for i, f in enumerate(group):
            found[id(f)] = [{0: r["root"]} for r in answer if int(r["frame"]) == i]
    return found
