"""What the parts of a scene builder share, declared once for the type checker."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from lazycim.viz.graph import GridGraph
    from lazycim.viz.layout import Layout
    from lazycim.viz.overlay import (
        Brace,
        Highlight,
        Land,
        Mark,
        Outline,
        RegionOverlay,
        ValueOverlay,
    )
    from lazycim.viz.scene import Point, Primitive
    from lazycim.viz.style import Style


class SceneState:
    """The attributes `SceneBuilder.__init__` sets and its layers read.

    Only annotations: the values are assigned in `SceneBuilder`. The layers
    (`OverlayLayer`, `LegendLayer`) are mixed into it, so without this the type
    checker cannot tell that `self.graph` or `self.pos` exist in them.
    """

    graph: GridGraph
    layout: Layout
    style: Style
    title: str | None
    show_attachments: bool
    primitives: list[Primitive]

    values: list[ValueOverlay]
    used_values: list[ValueOverlay]
    node_values: dict[str, tuple[ValueOverlay, float]]
    branch_values: dict[str, tuple[ValueOverlay, float]]
    highlights: list[Highlight]
    regions: list[RegionOverlay]
    marks: list[Mark]
    outlines: list[Outline]
    braces: list[Brace]
    lands: list[Land]
    flows: dict[str, float]

    pos: dict[str, Point]
    paths: dict[str, list[Point]]
    obstacles: list[tuple[float, float, float, float]]
    width: float
    height: float
    bottom: float
    top: float
    legend_height: float

    if TYPE_CHECKING:
        # Defined on `SceneBuilder`, and called from the layers.
        def _page(self, point: Point) -> Point: ...

        def _attachment_symbol(self, kind: str) -> str: ...

        def _symbol(
            self,
            name: str,
            at: Point,
            size: float,
            *,
            rotation: float = 0.0,
            color: str = ...,
            fill: str | None = ...,
            width: float = 0.8,
            alpha: float = 1.0,
            z: float = ...,
            id: str | None = None,
            kind: str,
            reserve: bool = True,
        ) -> None: ...
