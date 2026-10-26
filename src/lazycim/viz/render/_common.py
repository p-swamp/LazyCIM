"""What the three renderers agree on, so their outputs look the same.

Each renderer turns a :class:`~lazycim.viz.scene.Scene` into its own format; the
choices about how a symbol is placed, how a halo or a box looks and how a region
is outlined are made once, here.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections.abc import Callable, Iterator

from lazycim.viz.geometry import Point, place
from lazycim.viz.scene import Primitive, Scene, SymbolRef

#: A glyph's font size, as a multiple of its size in the symbol's unit box.
GLYPH_SCALE = 1.15

#: The edge of a boxed label, and the halo behind a plain one.
BOX_EDGE = "#444444"
HALO_COLOR = "#ffffff"
HALO_OPACITY = 0.65

#: How a region's outline is drawn: width and dash pattern, in points.
REGION_EDGE_WIDTH = 0.6
REGION_DASHES = (4.0, 2.0)


def placer(ref: SymbolRef) -> Callable[[Point], Point]:
    """Map points of a symbol's unit box onto the page for one placed symbol."""
    scale = ref.size / 2.0

    def to_page(point: Point) -> Point:
        return place(point, scale, ref.rotation, ref.position)

    return to_page


def face(ref: SymbolRef, filled: bool) -> str | None:
    """The fill of one shape of a symbol: the ink if the shape is solid."""
    return ref.color if filled else ref.fill


def drawing_order(scene: Scene) -> Iterator[tuple[float, Primitive]]:
    """Primitives back to front, each with a z that keeps insertion order among equals."""
    for order, primitive in enumerate(scene.in_drawing_order()):
        yield primitive.z + order * 1e-6, primitive
