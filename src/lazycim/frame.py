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
    """What a refresh found different in a frame."""

    changes: list[CellChange] = field(default_factory=list)

    def __bool__(self) -> bool:
        return bool(self.changes)


class LiveFrame:
    """A table built from a query, which remembers how to refresh itself.

    ``df`` is the same table :meth:`CIMQuery.to_dataframe` returns, indexed by
    the mRID of the matched resource. The frame also keeps the rows the query
    matched and the columns that were projected.
    """

    def __init__(self, query: CIMQuery, columns: dict[str, Path], depth: int = 0):
        self.query = query
        self.columns = dict(columns)
        self.depth = depth
        self.scope_rows, self.df = self._load()

    def _load(self) -> tuple[list[dict[int, str]], DataFrame]:
        import pandas as pd

        query = self.query
        if not query.uris and query.root_class is None:
            return [], pd.DataFrame(columns=list(self.columns))

        plan = query._compile_plan()
        scope_count = len(plan.scope_variables)
        for column in self.columns.values():
            query._resolve_scope_index(column, scope_count)

        scope_rows = query._scope_rows(plan)
        query._prefetch_for_projection(scope_rows, self.columns, self.depth)
        records = query._records(scope_rows, self.columns, self.depth, scope_count)
        table = pd.DataFrame(records, index=self._index(scope_rows))
        return scope_rows, table

    def _index(self, scope_rows: list[dict[int, str]]) -> Any:
        import pandas as pd

        repository = self.query.repository
        mrids = [repository.from_uri(row[0]).mRID for row in scope_rows]
        return pd.Index(mrids, name=INDEX)

    def refresh(self) -> FrameDelta:
        """Bring the table up to date and report what changed.

        Reads again what the repository's cache policy has expired, in the
        same batches a projection uses, and nothing else: with nothing expired
        it costs no query. Rows are the ones the query matched when the frame
        was built.
        """
        query = self.query
        scope_count = len(query._compile_plan().scope_variables)
        query._prefetch_for_projection(self.scope_rows, self.columns, self.depth)
        records = query._records(self.scope_rows, self.columns, self.depth, scope_count)

        delta = FrameDelta()
        for mrid, record in zip(self.df.index, records, strict=True):
            for column, new in record.items():
                old = self.df.at[mrid, column]
                if _differs(old, new):
                    delta.changes.append(CellChange(mrid, column, old, new))
                    self.df.at[mrid, column] = new
        return delta
