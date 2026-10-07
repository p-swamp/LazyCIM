"""The :class:`Layout` container and its JSON sidecar format."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
from collections.abc import Iterable, Mapping, Sequence
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any

__all__ = ["Layout"]

Point = tuple[float, float]

#: The ``format`` marker and current ``version`` of the sidecar file.
SIDECAR_FORMAT = "lazycim-layout"
SIDECAR_VERSION = 1


def _point(value: Sequence[float]) -> Point:
    if len(value) != 2:
        raise ValueError(f"A position needs two numbers, got {value!r}.")
    return (float(value[0]), float(value[1]))


BAR_ORIENTATIONS = ("h", "v")


def _bar(node_id: str, bar: Sequence[object]) -> tuple[str, float]:
    orientation, length = bar
    if orientation not in BAR_ORIENTATIONS:
        raise ValueError(
            f"Bar {node_id!r} has orientation {orientation!r}; "
            f"use one of {BAR_ORIENTATIONS}."
        )
    length = float(length)  # type: ignore[arg-type]
    if length <= 0:
        raise ValueError(f"Bar {node_id!r} needs a positive length, got {length}.")
    return (str(orientation), length)


@dataclass
class Layout:
    """Positions of nodes and, optionally, the bends of branches.

    Attributes
    ----------
    positions : dict[str, tuple[float, float]]
        Node id to ``(x, y)``. Ids are mRIDs, so a layout saved for one graph
        applies to any other graph that shares them.
    waypoints : dict[str, list[tuple[float, float]]]
        Branch id to the points a drawn branch passes through between its end
        nodes.
    bars : dict[str, tuple[str, float]]
        Node id to ``("h" or "v", length)``: a node drawn as a busbar, its
        orientation and its length in layout units. Optional; a single-line
        diagram sizes the bars it is not told about.
    coordinate_system : str
        ``"abstract"`` for a schematic layout, ``"geographic"`` for longitude
        and latitude, or ``"diagram"`` for a CIM diagram layout.

    Examples
    --------
    >>> layout = Layout({"a": (0, 0)}).update({"b": (1, 2)})
    >>> layout["b"]
    (1.0, 2.0)
    """

    positions: dict[str, Point] = field(default_factory=dict)
    waypoints: dict[str, list[Point]] = field(default_factory=dict)
    coordinate_system: str = "abstract"
    bars: dict[str, tuple[str, float]] = field(default_factory=dict)

    def __post_init__(self) -> None:
        self.positions = {key: _point(value) for key, value in self.positions.items()}
        self.waypoints = {
            key: [_point(p) for p in points] for key, points in self.waypoints.items()
        }
        self.bars = {key: _bar(key, bar) for key, bar in self.bars.items()}

    # ------------------------------------------------------
    # Mapping behaviour
    # ------------------------------------------------------

    def __getitem__(self, node_id: str) -> Point:
        return self.positions[node_id]

    def __contains__(self, node_id: object) -> bool:
        return node_id in self.positions

    def __len__(self) -> int:
        return len(self.positions)

    def update(self, positions: Mapping[str, Sequence[float]]) -> Layout:
        """Move or add nodes by hand, in place; returns the layout for chaining."""
        self.positions.update({key: _point(value) for key, value in positions.items()})
        return self

    def copy(self) -> Layout:
        """An independent copy."""
        return Layout(
            dict(self.positions),
            {key: list(points) for key, points in self.waypoints.items()},
            self.coordinate_system,
            dict(self.bars),
        )

    def restricted(
        self, node_ids: Iterable[str], *, waypoints: Iterable[str] = ()
    ) -> Layout:
        """The part of the layout for the given nodes and branches."""
        keep = set(node_ids)
        keep_branches = set(waypoints)
        return Layout(
            {k: v for k, v in self.positions.items() if k in keep},
            {k: list(v) for k, v in self.waypoints.items() if k in keep_branches},
            self.coordinate_system,
            {k: v for k, v in self.bars.items() if k in keep},
        )

    def missing(self, node_ids: Iterable[str]) -> list[str]:
        """The ids among ``node_ids`` that have no position, in the order given."""
        return [n for n in node_ids if n not in self.positions]

    def bounds(self) -> tuple[float, float, float, float]:
        """``(xmin, ymin, xmax, ymax)`` over positions and waypoints."""
        points = [
            *self.positions.values(),
            *(p for w in self.waypoints.values() for p in w),
        ]
        for node_id, (orientation, length) in self.bars.items():
            if node_id in self.positions:
                x, y = self.positions[node_id]
                half = length / 2
                points += (
                    [(x - half, y), (x + half, y)]
                    if orientation == "h"
                    else [(x, y - half), (x, y + half)]
                )
        if not points:
            raise ValueError("An empty layout has no bounds.")
        xs, ys = zip(*points, strict=True)
        return (min(xs), min(ys), max(xs), max(ys))

    # ------------------------------------------------------
    # The JSON sidecar
    # ------------------------------------------------------

    def save(self, path: str | Path) -> None:
        """Write the layout as a JSON sidecar, keyed by mRID.

        The file is sorted and ends with a newline, so it diffs cleanly under
        version control.
        """
        document: dict[str, Any] = {
            "format": SIDECAR_FORMAT,
            "version": SIDECAR_VERSION,
            "coordinate_system": self.coordinate_system,
            "positions": {k: list(self.positions[k]) for k in sorted(self.positions)},
            "waypoints": {
                k: [list(p) for p in self.waypoints[k]] for k in sorted(self.waypoints)
            },
            "bars": {k: list(self.bars[k]) for k in sorted(self.bars)},
        }
        text = json.dumps(document, indent=2, sort_keys=True) + "\n"
        Path(path).write_bytes(text.encode("utf-8"))

    @classmethod
    def load(cls, path: str | Path) -> Layout:
        """Read a layout written by :meth:`save`.

        Raises
        ------
        ValueError
            When the file is not a LazyCIM layout, or is from a newer version.
        """
        document = json.loads(Path(path).read_text(encoding="utf-8"))
        if not isinstance(document, dict) or document.get("format") != SIDECAR_FORMAT:
            raise ValueError(f"{path} is not a LazyCIM layout file.")
        version = document.get("version")
        if version != SIDECAR_VERSION:
            raise ValueError(
                f"{path} is layout version {version}; this release reads "
                f"version {SIDECAR_VERSION}."
            )
        return cls(
            document["positions"],
            document.get("waypoints", {}),
            document.get("coordinate_system", "abstract"),
            {k: tuple(v) for k, v in document.get("bars", {}).items()},
        )
