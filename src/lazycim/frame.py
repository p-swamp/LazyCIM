"""A query result that can be brought up to date without asking the store again."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from pandas import DataFrame

    from lazycim.expressions import Path
    from lazycim.query import CIMQuery

#: The name of the index: the mRID of the resource each row was matched for.
INDEX = "mRID"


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
