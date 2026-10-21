"""Turn a graph and a layout into a topology :class:`~lazycim.viz.scene.Scene`.

Nodes are markers and branches straight lines, or bent through a layout's
waypoints; loads, generators and shunts sit beside their node. The building
itself is :class:`~lazycim.viz.builder.base.SceneBuilder`'s.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections.abc import Iterable
from typing import Any

from lazycim.viz.builder.base import (
    CROWDED_NODES_PER_INCH,
    LABEL_MODES,
    SceneBuilder,
    prepare,
)
from lazycim.viz.graph import GridGraph
from lazycim.viz.kinds import register_kind
from lazycim.viz.layout import Layout
from lazycim.viz.overlay import Overlay
from lazycim.viz.scene import Scene
from lazycim.viz.style import Style

__all__ = ["CROWDED_NODES_PER_INCH", "LABEL_MODES", "build_topology_scene"]

#: What prepare() checks, with the defaults of a build.
_CHECKED = {
    "style": None,
    "grayscale": None,
    "overlays": (),
    "labels": "stations",
    "overlap": "drop",
    "attachments": None,
}


def _pick(options: dict[str, Any]) -> dict[str, Any]:
    return {key: value for key, value in options.items() if key in _CHECKED}


def check_topology(graph: GridGraph, layout: Layout, **options: Any) -> None:
    """Raise what :func:`build_topology_scene` would, without building."""
    prepare(graph, layout, **{**_CHECKED, **_pick(options)})


@register_kind("topology", labels="stations", check=check_topology)
def build_topology_scene(
    graph: GridGraph,
    layout: Layout,
    *,
    style: Style | str | None = None,
    grayscale: bool | None = None,
    overlays: Iterable[Overlay] = (),
    labels: str = "stations",
    overlap: str = "drop",
    title: str | None = None,
    legend: bool = True,
    attachments: bool | None = None,
) -> Scene:
    """Build the drawing of a graph.

    Parameters
    ----------
    graph : GridGraph
        What to draw.
    layout : Layout
        A position for every node, and optionally waypoints for branches.
    style : Style | str | None
        A style or preset name; the default preset when ``None``.
    grayscale : bool | None
        Force grayscale on or off.
    overlays : Iterable[Overlay]
        Values, highlights, notes, regions and marks to draw on top.
    labels : str
        What gets a label; one of :data:`LABEL_MODES`.
    overlap : str
        What happens to a label with no room; one of
        :data:`~lazycim.viz.builder.base.OVERLAP_POLICIES`.
    title : str | None
        A title above the drawing.
    legend : bool
        Whether to add a legend of voltages and equipment.
    attachments : bool | None
        Draw loads, generators and shunts beside their nodes. ``None`` draws
        them unless the figure is crowded: more than
        :data:`CROWDED_NODES_PER_INCH` nodes per inch of width.

    Raises
    ------
    ValueError
        For an unknown label mode, or a layout with no position for some node.
    TypeError
        For something in ``overlays`` that is not an overlay.
    """
    resolved, chosen, attachments = prepare(
        graph,
        layout,
        style=style,
        grayscale=grayscale,
        overlays=overlays,
        labels=labels,
        overlap=overlap,
        attachments=attachments,
    )
    return SceneBuilder(
        graph, layout, resolved, chosen, labels, overlap, title, legend, attachments
    ).build()
