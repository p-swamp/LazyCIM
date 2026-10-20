"""Layouts from CIM diagram layout (the DL profile).

A CIM model can carry the diagrams its authors drew: each ``Diagram`` holds
``DiagramObject``s that point at a CIM object and give it one or more
``DiagramObjectPoint``s. This reads the positions of the objects a graph
needs, so a figure can follow an existing drawing instead of an automatic
arrangement.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass
from typing import TYPE_CHECKING

from loguru import logger

from lazycim.expressions import F
from lazycim.lazy import CIMClass
from lazycim.viz.graph import GridGraph
from lazycim.viz.layout.core import Layout, Point
from lazycim.viz.layout.stations import spread_shared

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository

__all__ = ["DiagramInfo", "dl_layout", "list_diagrams"]


@dataclass(frozen=True)
class DiagramInfo:
    """A diagram in a model.

    Attributes
    ----------
    objects : int
        How many diagram objects it holds.
    y_down : bool
        Whether its ``y`` axis grows downward, which CIM calls a negative
        orientation. Such coordinates are turned over when read.
    """

    id: str
    name: str
    objects: int
    y_down: bool


def _text(value: object) -> str | None:
    if isinstance(value, list):
        value = value[0] if value else None
    return None if value is None or value != value else str(value)  # noqa: PLR0124


def _read(
    repo: CIMRepository,
) -> tuple[list[DiagramInfo], dict[str, dict[str, list[Point]]]]:
    """Every diagram, and for each the points of each object it draws."""
    diagrams = repo.query(
        CIMClass("Diagram", "Diagram"), polymorphic=False
    ).to_dataframe(id=F._root, name=F.name, orientation=F.orientation)
    if diagrams.empty:
        return [], {}

    objects = repo.query(
        CIMClass("DiagramObject", "DiagramObject"), polymorphic=False
    ).to_dataframe(id=F._root, diagram=F.Diagram, target=F.IdentifiedObject)
    points = repo.query(
        CIMClass("DiagramObjectPoint", "DiagramObjectPoint"), polymorphic=False
    ).to_dataframe(
        object=F.DiagramObject, x=F.xPosition, y=F.yPosition, sequence=F.sequenceNumber
    )

    ordered: dict[str, list[tuple[int, Point]]] = defaultdict(list)
    for row in points.to_dict("records"):
        owner = _text(row.get("object"))
        if owner is None or row.get("x") is None or row.get("y") is None:
            continue
        order = _text(row.get("sequence"))
        sequence = int(float(order)) if order is not None else 0
        ordered[owner].append((sequence, (float(row["x"]), float(row["y"]))))

    drawn: dict[str, dict[str, list[Point]]] = defaultdict(dict)
    counts: dict[str, int] = defaultdict(int)
    for row in objects.to_dict("records"):
        diagram, target = _text(row["diagram"]), _text(row["target"])
        if diagram is None:
            continue
        counts[diagram] += 1
        if target is not None:
            drawn[diagram][target] = [p for _, p in sorted(ordered.get(row["id"], []))]

    infos = [
        DiagramInfo(
            id=row["id"],
            name=_text(row["name"]) or row["id"],
            objects=counts.get(row["id"], 0),
            y_down="negative" in (_text(row["orientation"]) or ""),
        )
        for row in diagrams.to_dict("records")
    ]
    return infos, drawn


def _anchor(
    graph: GridGraph, objects: dict[str, list[Point]], node_id: str
) -> list[Point] | None:
    """The diagram points a node is drawn at: its own, else its substation's.

    Diagrams draw substations, busbars and connectivity nodes, rarely the
    topological nodes a bus-level graph is made of, so a node the diagram does
    not show takes the place of the substation that holds it.
    """
    own = objects.get(node_id)
    if own:
        return own
    station = graph.nodes[node_id].substation
    return objects.get(station.id) if station else None


def list_diagrams(repo: CIMRepository) -> list[DiagramInfo]:
    """The diagrams a model carries, in no particular order."""
    return _read(repo)[0]


def dl_layout(
    repo: CIMRepository, graph: GridGraph, diagram: str | None = None
) -> Layout:
    """Place a graph by the positions in a CIM diagram.

    A node sits at the middle of its diagram object, so a node drawn as a
    busbar line sits at the middle of the bar. A branch drawn with more than
    two points keeps the inner ones as waypoints. A node the diagram does not
    show sits at its substation, spread from the other nodes there. Diagrams
    whose ``y`` axis points down are turned over.

    Parameters
    ----------
    repo : CIMRepository
        The model the graph came from.
    graph : GridGraph
        The graph to place.
    diagram : str | None
        A diagram's name or mRID. ``None`` picks the diagram that shows the most
        of the graph's nodes.

    Returns
    -------
    Layout
        With ``coordinate_system="diagram"``. Nodes the diagram does not show
        are left out; :func:`~lazycim.viz.layout.auto.complete_layout` places them.
        Empty when the model has no usable diagram.

    Raises
    ------
    ValueError
        When ``diagram`` names none of the model's diagrams.
    """
    infos, drawn = _read(repo)
    if not infos:
        return Layout(coordinate_system="diagram")

    if diagram is not None:
        chosen = next((d for d in infos if diagram in (d.id, d.name)), None)
        if chosen is None:
            raise ValueError(
                f"No diagram {diagram!r}; the model has {sorted(d.name for d in infos)}."
            )
    else:

        def coverage(info: DiagramInfo) -> tuple[int, int, int, str]:
            """Nodes it draws itself, nodes only via their substation, size, name."""
            objects = drawn.get(info.id, {})
            direct = sum(1 for n in graph.nodes if objects.get(n))
            inherited = sum(
                1
                for n in graph.nodes
                if not objects.get(n) and _anchor(graph, objects, n)
            )
            return (direct, inherited, info.objects, info.name)

        chosen = max(infos, key=coverage)
        if sum(coverage(chosen)[:2]) == 0:
            logger.warning("No diagram in the model shows these nodes")
            return Layout(coordinate_system="diagram")

    objects = drawn.get(chosen.id, {})
    sign = -1.0 if chosen.y_down else 1.0

    def turned(point: Point) -> Point:
        return (point[0], sign * point[1] + 0.0)

    anchors: dict[str, Point] = {}
    bars: dict[str, tuple[str, float]] = {}
    for node_id in graph.nodes:
        points = _anchor(graph, objects, node_id)
        if points:
            anchors[node_id] = turned(
                (
                    sum(x for x, _ in points) / len(points),
                    sum(y for _, y in points) / len(points),
                )
            )
        own = objects.get(node_id)
        if own and len(own) > 1:
            width = max(x for x, _ in own) - min(x for x, _ in own)
            height = max(y for _, y in own) - min(y for _, y in own)
            if max(width, height) > 0:
                bars[node_id] = ("h", width) if width >= height else ("v", height)
    positions = spread_shared(graph, anchors)

    waypoints = {
        branch_id: [turned(p) for p in objects[branch_id][1:-1]]
        for branch_id in graph.branches
        if len(objects.get(branch_id, ())) > 2
    }
    return Layout(positions, waypoints, "diagram", bars)
