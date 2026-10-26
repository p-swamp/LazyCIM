"""The public drawing functions: :func:`draw`, and its two named forms."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from typing import Any

from loguru import logger

from lazycim.repository import CIMRepository
from lazycim.viz import select as selection_module
from lazycim.viz.figure import Figure
from lazycim.viz.graph import GridGraph
from lazycim.viz.kinds import get_kind
from lazycim.viz.layout.core import Layout
from lazycim.viz.layout.specs import resolve_layout
from lazycim.viz.overlay import Overlay
from lazycim.viz.scene import Scene
from lazycim.viz.select import Selection
from lazycim.viz.style import Style, resolve_style

__all__ = ["draw", "draw_sld", "draw_topology"]


def draw(
    source: CIMRepository | GridGraph,
    *,
    kind: str = "topology",
    select: Any = None,
    level: Any = "auto",
    layout: Any = "auto",
    style: Style | str | None = None,
    labels: str | None = None,
    overlap: str = "drop",
    title: str | None = None,
    legend: bool = True,
    attachments: bool | None = None,
    switches: bool | None = None,
    seed: int = 0,
) -> Figure:
    """Draw the grid.

    Parameters
    ----------
    source : CIMRepository | GridGraph
        The model to draw, or a graph already extracted from one.
    kind : str
        The kind of drawing: ``"topology"`` (nodes joined by lines, the
        default), ``"sld"`` (a single-line diagram: buses as bars, orthogonal
        links) or any kind added with :func:`~lazycim.viz.kinds.register_kind`.
    select : Selection | CIMQuery | object | str | iterable, optional
        What to draw. A :class:`~lazycim.viz.select.Selection` as it is; a
        query, objects or mRIDs as those objects and whatever connects them.
    level : str | CIMClass
        What a node stands for: ``"bus"`` (``L.TopologicalNode``), ``"node"``
        (``L.ConnectivityNode``), ``"substation"`` (``L.Substation``), or
        ``"auto"``, the finest the model has of those the kind can draw: a
        single-line diagram takes buses, else substations.
    layout : str | spec | Layout | path
        Where the nodes go. A name: ``"auto"`` (the kind's choice),
        ``"stress"``, ``"radial"``, ``"layered"``, ``"geographic"`` (the
        coordinates in the model) or ``"diagram"`` (a CIM diagram). A spec with
        options: :func:`~lazycim.viz.layout.geographic`,
        :func:`~lazycim.viz.layout.diagram`, :func:`~lazycim.viz.layout.radial`.
        Or positions: a :class:`~lazycim.viz.layout.Layout`, or the path of a
        sidecar saved from one. Nodes without a position are placed among
        those with one.
    style : Style | str, optional
        A preset such as ``"ieee_1col"`` or ``"elsevier_2col"``, its grayscale
        twin such as ``"ieee_1col_gray"``, or a
        :class:`~lazycim.viz.style.Style`.
    labels : str, optional
        What gets a label: ``"stations"``, ``"nodes"`` or ``"none"``. By default
        the kind's choice: one per station for a topology, one per bar for a
        single-line diagram.
    overlap : str
        A label with no room is left out with ``"drop"`` (the default, and
        reported in ``scene.meta["dropped_labels"]``) or pushed further out on a
        leader line with ``"keep"``.
    title : str, optional
        A title above the drawing.
    legend : bool
        Add a legend of voltages and equipment.
    attachments : bool, optional
        Draw loads, generators and shunts. ``None`` draws them unless the figure
        is crowded; see :data:`lazycim.viz.topology.CROWDED_NODES_PER_INCH`.
    switches : bool, optional
        Draw switches. ``None`` draws them only at node level, where they are
        the point; elsewhere they are left out, along with any node only a
        switch reached, so open disconnectors do not pull the layout about. A
        single-line diagram never draws them.
    seed : int
        Makes automatic layouts reproducible.

    Returns
    -------
    Figure
        Add values, highlights, notes, regions and marks with its methods
        (``figure.values("voltage")``, ``figure.highlight(line)``, ...), then
        call ``.save("grid.pdf")``, or let a notebook show it.

    Raises
    ------
    TypeError
        When ``source`` is neither a repository nor a graph.
    ValueError
        For an unknown kind, level or layout, or when nothing is left to draw.

    Examples
    --------
    >>> from lazycim.demo import load_toy
    >>> from lazycim.viz import draw
    >>> figure = draw(load_toy(), style="ieee_1col", title="Toy grid")
    >>> len(figure.graph.nodes)
    4
    """
    chosen_kind = get_kind(kind)
    if switches and chosen_kind.switches is False:
        raise ValueError(f"A {kind!r} drawing never draws switches.")

    repository = source if isinstance(source, CIMRepository) else None
    if isinstance(source, GridGraph):
        graph = source
    elif repository is not None:
        graph = GridGraph.from_repository(repository, level, among=chosen_kind.levels)
    else:
        raise TypeError(
            f"Expected a repository or a GridGraph, got {type(source).__name__}."
        )

    shown = chosen_kind.switches if switches is None else switches
    if shown is None:
        shown = graph.level == "node"
    if not shown:
        graph = graph.without_switches()
    if not graph.nodes:
        drawn = (
            f"; a {kind!r} drawing draws only {' or '.join(chosen_kind.levels)} levels"
            if chosen_kind.levels
            else ""
        )
        raise ValueError(
            f"Nothing in the model can be drawn at {graph.level} level{drawn}."
        )

    if select is not None:
        selection = (
            select
            if isinstance(select, Selection)
            else selection_module.from_objects(select)
        )
        graph = selection.apply(graph)
    if not graph.nodes:
        raise ValueError("The selection is empty: there is nothing to draw.")

    positions = resolve_layout(layout).place(
        graph, repository, kind=chosen_kind, seed=seed
    )
    logger.trace("Drew {} nodes and {} branches", len(graph.nodes), len(graph.branches))

    options = {
        "style": resolve_style(style),
        "labels": chosen_kind.labels if labels is None else labels,
        "overlap": overlap,
        "title": title,
        "legend": legend,
        "attachments": attachments,
    }

    if chosen_kind.check is not None:
        chosen_kind.check(graph, positions, **options)

    def build(overlays: tuple[Overlay, ...], layout: Layout) -> Scene:
        return chosen_kind.build(graph, layout, overlays=overlays, **options)

    return Figure(graph, positions, build, repository=repository)


def draw_topology(source: CIMRepository | GridGraph, **options: Any) -> Figure:
    """Draw the grid as a topology graph: nodes joined by lines.

    :func:`draw` with ``kind="topology"``; it takes the same options.
    """
    return draw(source, kind="topology", **options)


def draw_sld(source: CIMRepository | GridGraph, **options: Any) -> Figure:
    """Draw the grid as a single-line diagram: buses as bars, orthogonal links.

    :func:`draw` with ``kind="sld"``; it takes the same options. Each bus is a
    thick bar, links run at right angles from ports along the bars,
    generators, loads and shunts hang on stubs, and transformers sit on their
    links. The automatic layout is the stress layout snapped to a grid:
    readable, not pretty. For a diagram worth printing, save it, edit the
    positions and bar lengths, and draw again::

        figure = draw_sld(repo)
        figure.layout.save("grid.layout.json")   # edit this file
        draw_sld(repo, layout="grid.layout.json")
    """
    return draw(source, kind="sld", **options)
