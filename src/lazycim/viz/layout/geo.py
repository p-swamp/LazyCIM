"""Layouts from CIM geographical locations (the GL profile).

Substations, and the bends of lines, carry ``PositionPoint``s. A ``Location``
says which coordinate system they are in (``CoordinateSystem.crsUrn``). Longitude
and latitude are projected onto a plane with a simple formula, which is all a
schematic map of a grid needs and keeps this pure Python: no map library, no
tiles, no data fetched. Positions already on a plane, such as UTM metres, are
drawn as they are.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
import re
import warnings
from typing import TYPE_CHECKING

from lazycim.expressions import F
from lazycim.viz._read import ordered_points, table
from lazycim.viz.geometry import centroid
from lazycim.viz.graph import GridGraph
from lazycim.viz.layout.core import Layout, Point
from lazycim.viz.layout.stations import spread_shared

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository

__all__ = ["PROJECTIONS", "epsg_code", "geo_layout", "project"]

PROJECTIONS: tuple[str, ...] = ("equirectangular", "mercator")

#: The latitude a Mercator map stops at, as web maps do (degrees).
_MERCATOR_EDGE = 85.05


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
        distances at ``lat0``. ``"mercator"``: ``x = lon``, ``y`` the Mercator
        ordinate in degrees, so shapes are kept everywhere and high latitudes
        are drawn larger; ``lat0`` plays no part, and latitudes beyond
        ±85.05° are drawn at that edge.

    Returns
    -------
    tuple[float, float]
        ``(x, y)`` in degrees of the projected plane, ``y`` pointing north.
    """
    if projection == "equirectangular":
        return (lon * math.cos(math.radians(lat0)), lat)
    if projection == "mercator":
        # Its y already stretches by sec(lat), so x must not shrink as well.
        # The poles are infinitely far; draw them at the usual edge instead.
        clamped = max(-_MERCATOR_EDGE, min(_MERCATOR_EDGE, lat))
        y = math.degrees(math.log(math.tan(math.pi / 4 + math.radians(clamped) / 2)))
        return (lon, y)
    raise ValueError(f"Unknown projection {projection!r}; use one of {PROJECTIONS}.")


def epsg_code(urn: object) -> int | None:
    """The EPSG code a ``crsUrn`` names, in any of the forms models use.

    ``urn:ogc:def:crs:EPSG::4326``, ``EPSG:25833``,
    ``http://www.opengis.net/def/crs/EPSG/0/3035``, and OGC's ``CRS84`` (which is
    WGS 84 longitude and latitude, EPSG:4326). ``None`` for anything else.

    Examples
    --------
    >>> epsg_code("urn:ogc:def:crs:EPSG::4326")
    4326
    """
    text = str(urn).strip()
    if re.search(r"CRS84$", text, re.IGNORECASE):
        return 4326
    found = re.search(r"EPSG\W.*?(\d+)$", text, re.IGNORECASE)
    return int(found.group(1)) if found else None


def _in_degrees(code: int) -> bool:
    """Whether an EPSG coordinate system is longitude and latitude."""
    try:
        from pyproj import CRS
        from pyproj.exceptions import CRSError
    except ImportError:
        # EPSG numbers its geographic systems 4000 to 4999.
        return 4000 <= code < 5000
    try:
        return bool(CRS.from_epsg(code).is_geographic)
    except CRSError:
        return 4000 <= code < 5000


def _points_by_resource(
    repo: CIMRepository,
) -> dict[str, tuple[list[Point], int | None]]:
    """The positions of each located resource, in sequence order, and the EPSG
    code of the coordinate system they are in (``None`` when the model does not
    say)."""
    points = table(
        repo,
        "PositionPoint",
        location=F.Location,
        x=F.xPosition,
        y=F.yPosition,
        sequence=F.sequenceNumber,
    )
    locations = table(
        repo,
        "Location",
        id=F._root,
        resources=F.PowerSystemResources,
        system=F.CoordinateSystem,
    )
    systems = {
        row["id"]: epsg_code(row["urn"])
        for row in table(repo, "CoordinateSystem", id=F._root, urn=F.crsUrn).to_dict(
            "records"
        )
        if isinstance(row["urn"], str)
    }
    by_location = ordered_points(points.to_dict("records"), "location")

    by_resource: dict[str, tuple[list[Point], int | None]] = {}
    for row in locations.to_dict("records"):
        resources = (
            row["resources"]
            if isinstance(row["resources"], list)
            else [row["resources"]]
        )
        ordered = by_location.get(row["id"], [])
        code = systems.get(row["system"]) if isinstance(row["system"], str) else None
        for resource in resources:
            if isinstance(resource, str) and ordered:
                by_resource[resource] = (ordered, code)
    return by_resource


def _flat(used: list[tuple[list[Point], int | None]]) -> bool:
    """Whether the positions drawn are on a plane already, rather than degrees.

    Raises
    ------
    ValueError
        When they are in more than one coordinate system.
    """
    codes = sorted({code for _, code in used if code is not None})
    if len(codes) > 1:
        named = " and ".join(f"EPSG:{code}" for code in codes)
        raise ValueError(
            f"The positions are in several coordinate systems ({named}); a map "
            "is drawn from one."
        )
    if codes:
        return not _in_degrees(codes[0])
    degrees = all(
        abs(x) <= 180 and abs(y) <= 90 for points, _ in used for x, y in points
    )
    if not degrees:
        warnings.warn(
            "The positions state no coordinate system and are not longitude and "
            "latitude; they are drawn as a plane, as they are.",
            UserWarning,
            stacklevel=3,
        )
    return not degrees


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
        Nodes whose substation has no coordinates are left out;
        :func:`~lazycim.viz.layout.auto.complete_layout` places them.

    Raises
    ------
    ValueError
        For an unknown projection, or positions in more than one coordinate
        system.

    Warns
    -----
    UserWarning
        When the model states no coordinate system and the positions are not
        longitude and latitude; they are then drawn as a plane.
    """
    if projection not in PROJECTIONS:
        raise ValueError(
            f"Unknown projection {projection!r}; use one of {PROJECTIONS}."
        )

    located = _points_by_resource(repo)

    def station(node_id: str) -> str | None:
        node = graph.nodes[node_id]
        if node.level == "substation":
            return node.id
        return node.substation.id if node.substation else None

    stations = {n: s for n in graph.nodes if (s := station(n)) in located}
    bent = [b for b in graph.branches if b in located and len(located[b][0]) > 2]
    if not stations:
        return Layout()

    used = [located[s] for s in stations.values()] + [located[b] for b in bent]
    if _flat(used):

        def place(point: Point) -> Point:
            return point
    else:
        lats = [centroid(located[s][0])[1] for s in stations.values()]
        lat0 = (min(lats) + max(lats)) / 2

        def place(point: Point) -> Point:
            return project(*point, lat0=lat0, projection=projection)

    anchors = {n: place(centroid(located[s][0])) for n, s in stations.items()}
    positions = spread_shared(graph, anchors)
    waypoints = {b: [place(p) for p in located[b][0][1:-1]] for b in bent}
    return Layout(positions, waypoints)
