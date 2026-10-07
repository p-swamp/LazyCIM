"""Layouts from CIM geographical locations (the GL profile).

Substations, and the bends of lines, carry ``PositionPoint``s in longitude and
latitude. They are projected onto a plane with a simple formula, which is all a
schematic map of a grid needs and keeps this pure Python: no map library, no
tiles, no data fetched.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections import defaultdict
from typing import TYPE_CHECKING

from lazycim.expressions import F
from lazycim.lazy import CIMClass
from lazycim.viz.graph import GridGraph
from lazycim.viz.layout.core import Layout, Point
from lazycim.viz.layout.stations import spread_shared

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository

__all__ = ["PROJECTIONS", "geo_layout", "project"]

PROJECTIONS: tuple[str, ...] = ("equirectangular", "mercator")


def project(
    lon: float, lat: float, *, lat0: float, projection: str = "equirectangular"
) -> Point:
    """Project a longitude and latitude, in degrees, onto a plane.

    Parameters
    ----------
    lon, lat : float
        Position in degrees.
    lat0 : float
        The latitude the map is centred on. For ``"equirectangular"`` it sets how
        much a degree of longitude shrinks.
    projection : str
        ``"equirectangular"``: ``x = lon * cos(lat0)``, ``y = lat``, with true
        distances at ``lat0``. ``"mercator"``: conformal, stretching high
        latitudes.

    Returns
    -------
    tuple[float, float]
        ``(x, y)`` in degrees of the projected plane, ``y`` pointing north.
    """
    if projection == "equirectangular":
        return (lon * math.cos(math.radians(lat0)), lat)
    if projection == "mercator":
        y = math.degrees(math.log(math.tan(math.pi / 4 + math.radians(lat) / 2)))
        return (lon * math.cos(math.radians(lat0)), y)
    raise ValueError(f"Unknown projection {projection!r}; use one of {PROJECTIONS}.")


def _points_by_resource(repo: CIMRepository) -> dict[str, list[Point]]:
    """Longitude and latitude of each located resource, in sequence order."""
    points = repo.query(CIMClass("PositionPoint", "PositionPoint")).to_dataframe(
        location=F.Location, x=F.xPosition, y=F.yPosition, sequence=F.sequenceNumber
    )
    locations = repo.query(CIMClass("Location", "Location")).to_dataframe(
        id=F._root, resources=F.PowerSystemResources
    )

    by_location: dict[str, list[tuple[int, Point]]] = defaultdict(list)
    for row in points.to_dict("records"):
        if row.get("x") is None or row.get("y") is None or not row.get("location"):
            continue
        order = int(row["sequence"]) if row.get("sequence") is not None else 0
        by_location[row["location"]].append((order, (float(row["x"]), float(row["y"]))))

    by_resource: dict[str, list[Point]] = {}
    for row in locations.to_dict("records"):
        resources = (
            row["resources"]
            if isinstance(row["resources"], list)
            else [row["resources"]]
        )
        ordered = [p for _, p in sorted(by_location.get(row["id"], []))]
        for resource in resources:
            if isinstance(resource, str) and ordered:
                by_resource[resource] = ordered
    return by_resource


def geo_layout(
    repo: CIMRepository,
    graph: GridGraph,
    *,
    projection: str = "equirectangular",
) -> Layout:
    """Place a graph by the coordinates in the model.

    A node sits at its substation. Nodes that share a substation are spread on
    a small circle around it, highest voltage first, so a substation with
    several buses stays legible. A line with intermediate points keeps them as
    waypoints.

    Parameters
    ----------
    repo : CIMRepository
        The model the graph was extracted from.
    graph : GridGraph
        The graph to place.
    projection : str
        One of :data:`PROJECTIONS`.

    Returns
    -------
    Layout
        With ``coordinate_system="geographic"``. Nodes whose substation has no
        coordinates are left out; :func:`~lazycim.viz.layout.auto.complete_layout`
        places them.
    """
    if projection not in PROJECTIONS:
        raise ValueError(
            f"Unknown projection {projection!r}; use one of {PROJECTIONS}."
        )

    located = _points_by_resource(repo)

    def centre(node_id: str) -> tuple[float, float] | None:
        node = graph.nodes[node_id]
        station = (
            node.id
            if node.level == "substation"
            else (node.substation.id if node.substation else None)
        )
        points = located.get(station) if station else None
        if not points:
            return None
        return (
            sum(x for x, _ in points) / len(points),
            sum(y for _, y in points) / len(points),
        )

    anchors = {n: c for n in graph.nodes if (c := centre(n)) is not None}
    if not anchors:
        return Layout(coordinate_system="geographic")

    lat0 = (
        min(y for _, y in anchors.values()) + max(y for _, y in anchors.values())
    ) / 2
    flat = {
        n: project(*c, lat0=lat0, projection=projection) for n, c in anchors.items()
    }

    positions = spread_shared(graph, flat)

    waypoints: dict[str, list[Point]] = {}
    for branch_id in graph.branches:
        points = located.get(branch_id)
        if points and len(points) > 2:
            waypoints[branch_id] = [
                project(*p, lat0=lat0, projection=projection) for p in points[1:-1]
            ]

    return Layout(positions, waypoints, "geographic")
