"""Reading the tables a drawing needs from a repository.

Every table is one bulk projection of one class, matching its exact
``rdf:type``: a query for a parent class would otherwise also return the
objects of its subclasses, which a drawing reads under their own class.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections import defaultdict
from collections.abc import Iterable, Mapping
from typing import TYPE_CHECKING, Any

import pandas as pd

from lazycim.lazy import CIMClass

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository

Point = tuple[float, float]


def table(
    repo: CIMRepository, class_name: str, namespace: str | None = None, **columns: Any
) -> pd.DataFrame:
    """One bulk projection, with every requested column present even if empty."""
    query = repo.query(
        CIMClass(class_name, class_name), namespace=namespace, polymorphic=False
    )
    return query.to_dataframe(**columns).reindex(columns=list(columns))


def scalar(value: Any) -> Any:
    """A cell as one value: an unset or empty relationship becomes ``None``."""
    if isinstance(value, list):
        return value[0] if value else None
    if value is None or pd.isna(value):
        return None
    return value


def number(value: Any) -> float | None:
    """A cell as a float, or ``None`` when it is unset."""
    value = scalar(value)
    return None if value is None else float(value)


def ordered_points(
    rows: Iterable[Mapping[str, Any]], owner: str
) -> dict[str, list[Point]]:
    """The ``(x, y)`` points of each owner, in ``sequence`` order.

    Each row holds ``x``, ``y``, an optional ``sequence`` and the owner's id
    under the key ``owner``. A point without a sequence number counts as 0; a
    row without both coordinates or an owner is skipped.
    """
    found: dict[str, list[tuple[int, Point]]] = defaultdict(list)
    for row in rows:
        key, x, y = scalar(row.get(owner)), number(row.get("x")), number(row.get("y"))
        if key is None or x is None or y is None:
            continue
        sequence = number(row.get("sequence"))
        found[str(key)].append((0 if sequence is None else int(sequence), (x, y)))
    return {key: [p for _, p in sorted(points)] for key, points in found.items()}
