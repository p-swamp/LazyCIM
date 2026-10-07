"""The public drawing functions."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections.abc import Iterable
from os import PathLike
from typing import Any

from loguru import logger

from lazycim.repository import CIMRepository
from lazycim.viz import select as selection_module
from lazycim.viz.figure import Figure
from lazycim.viz.graph import GridGraph
from lazycim.viz.layout import Layout
from lazycim.viz.layout.auto import auto_layout, complete_layout
from lazycim.viz.layout.dl import dl_layout
from lazycim.viz.layout.geo import geo_layout
from lazycim.viz.overlay import Overlay
from lazycim.viz.results import resolve_overlays
from lazycim.viz.select import Selection
from lazycim.viz.style import Style
from lazycim.viz.topology import build_topology_scene

__all__ = ["draw_topology"]


def draw_topology(
    source: CIMRepository | GridGraph,
    *,
    subset: Any = None,
    select: Selection | None = None,
    level: str = "auto",
    layout: Layout | str | PathLike[str] | None = None,
    layout_method: str = "auto",
    projection: str = "equirectangular",
    diagram: str | None = None,
    root: str | None = None,
    seed: int = 0,
    style: Style | str | None = None,
    grayscale: bool | None = None,
    overlays: Iterable[Overlay | str] = (),
    labels: str = "auto",
    title: str | None = None,
    legend: bool = True,
    switches: bool | None = None,
    attachments: bool | None = None,
) -> Figure:
    """Draw the grid as a topology graph: nodes joined by lines.

    Parameters
    ----------
    source : CIMRepository | GridGraph
        The model to draw, or a graph already extracted from one.
    subset : CIMQuery | iterable of objects, optional
        Draw only these objects and whatever connects them.
    select : Selection, optional
        Restrict the drawing: by container, neighbourhood or voltage, see
        :mod:`lazycim.viz.select`. Combined with ``subset`` by intersection.
    level : str
        What a node stands for: ``"topological_node"``, ``"connectivity_node"``,
        ``"substation"`` or ``"auto"`` (the finest the model has).
    layout : Layout | path, optional
        Positions to use, or a JSON sidecar written by :meth:`Layout.save`. Nodes
        it lacks are placed automatically, around the ones it has.
    layout_method : str
        ``"auto"``, ``"stress"``, ``"radial"``, ``"layered"``;
        ``"geographic"`` to use the coordinates in the model; or ``"diagram"`` to
        follow a CIM diagram layout. The last two need a repository and cannot
        be combined with ``layout``; nodes they have no position for are placed
        among those that have one.
    projection : str
        For the geographic layout: ``"equirectangular"`` or ``"mercator"``.
    diagram : str, optional
        For the diagram layout: the name or mRID of the diagram. By default the
        one that shows most of the graph.
    root : str, optional
        For the radial layout: the node or container at the centre.
    seed : int
        Makes automatic layouts reproducible.
    style : Style | str, optional
        A preset such as ``"ieee_1col"`` or ``"elsevier_2col"``, or a
        :class:`~lazycim.viz.style.Style`.
    grayscale : bool, optional
        Force grayscale on or off.
    overlays : iterable of overlays or names
        Values, highlights, notes, regions and marks; see
        :mod:`lazycim.viz.overlay`. The names ``"sv.voltage"``, ``"sv.angle"``,
        ``"loading"`` and ``"flow_arrows"`` read a solved case from the model;
        see :mod:`lazycim.viz.results`.
    labels : str
        ``"auto"`` (one per station, dropping those that do not fit), ``"all"``,
        ``"nodes"`` or ``"none"``.
    title : str, optional
        A title above the drawing.
    legend : bool
        Add a legend of voltages and equipment.
    switches : bool, optional
        Draw switches. ``None`` draws them only at connectivity-node level,
        where they are the point; elsewhere they are left out, along with any
        node only a switch reached, so open disconnectors do not pull the
        layout about.
    attachments : bool, optional
        Draw loads, generators and shunts. ``None`` draws them unless the figure
        is crowded; see :data:`lazycim.viz.topology.CROWDED_NODES_PER_INCH`.

    Returns
    -------
    Figure
        Call ``.save("grid.pdf")``, or let a notebook show it.

    Raises
    ------
    TypeError
        When ``source`` is neither a repository nor a graph.
    ValueError
        When nothing is left to draw after selection.

    Examples
    --------
    >>> from lazycim.demo import load_toy
    >>> from lazycim.viz import draw_topology
    >>> figure = draw_topology(load_toy(), style="ieee_1col", title="Toy grid")
    >>> len(figure.graph.nodes)
    4
    """
    repository = source if isinstance(source, CIMRepository) else None
    if isinstance(source, GridGraph):
        graph = source
    elif repository is not None:
        graph = GridGraph.from_repository(source, level)
    else:
        raise TypeError(
            f"Expected a repository or a GridGraph, got {type(source).__name__}."
        )

    if switches is None:
        switches = graph.level == "connectivity_node"
    if not switches:
        graph = graph.without_switches()

    chosen = select
    if subset is not None:
        joined = selection_module.from_query(subset)
        chosen = joined if chosen is None else joined & chosen
    if chosen is not None:
        graph = chosen.apply(graph)
    if not graph.nodes:
        raise ValueError("The selection is empty: there is nothing to draw.")

    positions = _positions(
        graph, repository, layout, layout_method, projection, diagram, root, seed
    )
    logger.debug("Drew {} nodes and {} branches", len(graph.nodes), len(graph.branches))

    scene = build_topology_scene(
        graph,
        positions,
        style=style,
        grayscale=grayscale,
        overlays=resolve_overlays(repository, graph, overlays),
        labels=labels,
        title=title,
        legend=legend,
        attachments=attachments,
    )
    return Figure(scene, graph, positions)


def _positions(
    graph: GridGraph,
    repository: CIMRepository | None,
    layout: Layout | str | PathLike[str] | None,
    method: str,
    projection: str,
    diagram: str | None,
    root: str | None,
    seed: int,
) -> Layout:
    """Where the nodes go: given, read from the model, or automatic."""
    if method in ("geographic", "diagram"):
        if layout is not None:
            raise ValueError(
                f"Give either layout or layout_method={method!r}, not both."
            )
        if repository is None:
            raise ValueError(
                f"A {method} layout needs the repository, not a bare graph."
            )
        if method == "geographic":
            read = geo_layout(repository, graph, projection=projection)
        else:
            read = dl_layout(repository, graph, diagram)
        if len(read) == 0:
            logger.warning(
                "The model has no {} positions for these nodes; using an automatic layout",
                method,
            )
            return auto_layout(graph, "auto", root=root, seed=seed)
        return complete_layout(graph, read, method="auto", seed=seed)

    if layout is None:
        return auto_layout(graph, method, root=root, seed=seed)
    given = layout if isinstance(layout, Layout) else Layout.load(layout)
    return complete_layout(graph, given, method=method, seed=seed)
