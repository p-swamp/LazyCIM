"""A drawing as a list of primitives, independent of any renderer.

Everything is in *page coordinates*: points (1/72 inch) from the lower-left
corner of the figure, ``y`` up. A renderer therefore only has to put each
primitive where it says, and a test can check a drawing by reading numbers
instead of comparing pixels.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from dataclasses import dataclass, field
from typing import Any

from lazycim.viz.style import Style, colormap_color, gray_shade

__all__ = [
    "Colorbar",
    "Marker",
    "Point",
    "Polyline",
    "Primitive",
    "Region",
    "Scene",
    "SymbolRef",
    "Text",
    "text_extent",
]

Point = tuple[float, float]

#: Average advance of a character as a multiple of the font size, and of the
#: line height. Deliberately a little generous: a label that is placed with room
#: to spare never collides, one placed too tightly does.
_CHARACTER_WIDTH = 0.6
_BOLD_FACTOR = 1.08
_LINE_HEIGHT = 1.2


def text_extent(text: str, size: float, *, bold: bool = False) -> tuple[float, float]:
    """The width and height of a line of text in points, estimated."""
    width = _CHARACTER_WIDTH * size * len(text) * (_BOLD_FACTOR if bold else 1.0)
    return (width, _LINE_HEIGHT * size)


@dataclass(frozen=True)
class Polyline:
    """A line through points. ``dashes`` is an on/off pattern in points."""

    points: tuple[Point, ...]
    color: str
    width: float
    dashes: tuple[float, ...] | None = None
    alpha: float = 1.0
    z: float = 1.0
    id: str | None = None
    kind: str = "branch"


@dataclass(frozen=True)
class Marker:
    """A node marker. ``shape`` is a matplotlib marker code."""

    position: Point
    size: float
    shape: str
    face: str
    edge: str
    edge_width: float = 0.5
    alpha: float = 1.0
    z: float = 3.0
    id: str | None = None
    kind: str = "node"


@dataclass(frozen=True)
class SymbolRef:
    """A symbol from the style's symbol set, drawn at a position.

    ``size`` is the side of the symbol's unit box in points; ``rotation`` is in
    degrees, counter-clockwise. ``fill`` is the colour behind the strokes, or
    ``None`` to leave it open.
    """

    symbol: str
    position: Point
    size: float
    rotation: float = 0.0
    color: str = "#000000"
    fill: str | None = "#ffffff"
    width: float = 0.6
    alpha: float = 1.0
    z: float = 3.5
    id: str | None = None
    kind: str = "symbol"


@dataclass(frozen=True)
class Text:
    """A line of text. ``position`` is the point ``ha`` and ``va`` refer to."""

    position: Point
    text: str
    size: float
    color: str = "#000000"
    ha: str = "center"
    va: str = "center"
    bold: bool = False
    halo: bool = True
    boxed: bool = False
    z: float = 5.0
    id: str | None = None
    kind: str = "label"

    def bbox(self) -> tuple[float, float, float, float]:
        """``(x0, y0, x1, y1)`` the text occupies, from the estimated extent."""
        width, height = text_extent(self.text, self.size, bold=self.bold)
        x, y = self.position
        x0 = {"left": x, "center": x - width / 2, "right": x - width}[self.ha]
        y0 = {"bottom": y, "center": y - height / 2, "top": y - height}[self.va]
        return (x0, y0, x0 + width, y0 + height)


@dataclass(frozen=True)
class Region:
    """A filled polygon: round a group, dash-edged; or, with ``outline=False``,
    only filled, as land on a map is."""

    points: tuple[Point, ...]
    color: str
    alpha: float = 0.1
    z: float = 0.2
    id: str | None = None
    kind: str = "region"
    outline: bool = True


@dataclass(frozen=True)
class Colorbar:
    """A colour scale: the bar sits at ``position`` with the given size."""

    position: Point
    width: float
    height: float
    cmap: str
    vmin: float
    vmax: float
    label: str = ""
    grayscale: bool = False
    size: float = 7.0
    z: float = 4.0
    id: str | None = None
    kind: str = "colorbar"

    def color_at(self, fraction: float) -> str:
        """The colour the bar shows a fraction of the way along, as ``#rrggbb``."""
        if self.grayscale:
            return gray_shade(fraction)
        return colormap_color(self.cmap, fraction)


Primitive = Polyline | Marker | SymbolRef | Text | Region | Colorbar


@dataclass
class Scene:
    """Everything a renderer needs: page size, style, and the primitives.

    Attributes
    ----------
    width, height : float
        Page size in points.
    style : Style
        The style the scene was built with, for the renderer's fonts and
        symbol set.
    primitives : list[Primitive]
        In no particular order; use :meth:`in_drawing_order`.
    meta : dict
        What building the scene found worth reporting:

        - ``"level"``: the level of the graph drawn (``"bus"``, ``"node"`` or
          ``"substation"``).
        - ``"dropped_labels"``: the ids of the labels left out for want of room.
        - ``"values"``: by element id, the values drawn on it, by colour bar
          label; what an interactive figure shows on hover.
        - ``"scale"``: page points per layout unit, to turn a bar length in a
          sidecar into points.
        - ``"bar_overlaps"``: in a single-line diagram, how many pairs of bars
          overlap.

    Notes
    -----
    Each primitive's ``kind`` says what it draws, and :meth:`of_kind` finds
    them by it. The grid: ``"node"``, ``"bar"`` (a single-line diagram's bus),
    ``"branch"``, ``"branch_symbol"`` (a transformer, switch or compensator on
    a branch), ``"stub"`` and ``"attachment"`` (a load, generator or shunt and
    its lead), ``"count"`` (how many share one symbol). Text: ``"label"`` and
    its ``"leader"`` line, ``"title"``. What a figure's methods add:
    ``"highlight"``, ``"mark"``, ``"flow_arrow"``, ``"callout"`` with its
    ``"callout_link"`` and ``"callout_arrow"``, ``"region"`` and
    ``"region_label"``, ``"brace"`` and ``"brace_label"``, ``"colorbar"``. The
    legend's pieces are all ``"legend"``.
    """

    width: float
    height: float
    style: Style
    primitives: list[Primitive] = field(default_factory=list)
    meta: dict[str, Any] = field(default_factory=dict)

    def of_type(self, kind: type) -> list[Any]:
        """The primitives of one class."""
        return [p for p in self.primitives if isinstance(p, kind)]

    def of_kind(self, *kinds: str) -> list[Primitive]:
        """The primitives whose ``kind`` is one of those named."""
        return [p for p in self.primitives if p.kind in kinds]

    def in_drawing_order(self) -> list[Primitive]:
        """Back to front: by ``z``, and in insertion order among equals."""
        return sorted(self.primitives, key=lambda p: p.z)
