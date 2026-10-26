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

import re
import warnings
from dataclasses import replace
from typing import TYPE_CHECKING, Any

from lazycim.expressions import F
from lazycim.viz._read import ordered_points, table
from lazycim.viz.geometry import centroid
from lazycim.viz.graph import GridGraph
from lazycim.viz.layout.core import Layout, Point
from lazycim.viz.layout.projection import (
    _GEO_HINT,
    PROJECTIONS,
    Projection,
    transformer,
)
from lazycim.viz.layout.stations import spread_shared

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository

__all__ = ["PROJECTIONS", "epsg_code", "geo_layout", "project"]


def project(
    lon: float, lat: float, *, lat0: float, projection: str = "equirectangular"
) -> Point:
    """Project a longitude and latitude, in degrees, onto a plane.

    A shortcut for :meth:`Projection.forward
    <lazycim.viz.layout.projection.Projection.forward>` centred on ``lat0``.

    Parameters
    ----------
    lon, lat : float
        Position in degrees.
    lat0 : float
        The latitude the map is centred on. For ``"equirectangular"`` it sets how
        much a degree of longitude shrinks.
    projection : str
        One of :data:`PROJECTIONS` other than ``"auto"``.

    Returns
    -------
    tuple[float, float]
        ``(x, y)`` on the projected plane, ``y`` pointing north.
    """
    return Projection(projection, center=(0.0, lat0)).forward(lon, lat)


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


def _has_pyproj() -> bool:
    try:
        import pyproj  # noqa: F401
    except ImportError:
        return False
    return True


def _in_lonlat(
    located: dict[str, tuple[list[Point], int | None]], used: list[str]
) -> tuple[dict[str, list[Point]], int | None]:
    """The positions of ``used``, in longitude and latitude where they are.

    Returns the points by resource, and what they are in: ``None`` for
    degrees, the EPSG code of the plane they are on, or ``0`` for a plane in
    no stated system.

    Raises
    ------
    ValueError
        For positions in more than one coordinate system without pyproj.
    """
    codes = sorted({located[r][1] for r in used if located[r][1] is not None})
    if len(codes) > 1:
        if not _has_pyproj():
            named = " and ".join(f"EPSG:{code}" for code in codes)
            raise ValueError(
                f"The positions are in several coordinate systems ({named}); "
                f"drawing them on one map needs pyproj ({_GEO_HINT})."
            )
        points: dict[str, list[Point]] = {}
        for r in used:
            found, code = located[r]
            if code is not None and not _in_degrees(code):
                convert = transformer(f"EPSG:{code}", "EPSG:4326")
                found = [convert(*p) for p in found]
            points[r] = found
        return points, None

    points = {r: located[r][0] for r in used}
    if codes:
        return points, (None if _in_degrees(codes[0]) else codes[0])
    degrees = all(
        abs(x) <= 180 and abs(y) <= 90 for found in points.values() for x, y in found
    )
    if degrees:
        return points, None
    warnings.warn(
        "The positions state no coordinate system and are not longitude and "
        "latitude; they are drawn as a plane, as they are.",
        UserWarning,
        stacklevel=3,
    )
    return points, 0


def geo_layout(
    repo: CIMRepository,
    graph: GridGraph,
    *,
    projection: Any = "auto",
    center: Point | None = None,
    parallels: Point | None = None,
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
    projection : str | Projection | pyproj.CRS
        One of :data:`PROJECTIONS`, or with pyproj any coordinate system it
        knows (``"EPSG:3035"``). ``"auto"`` projects longitude and latitude
        equirectangular, and draws positions already on a plane as they are.
    center, parallels : tuple[float, float], optional
        The projection's centre ``(longitude, latitude)`` and Lambert's
        standard parallels; taken from the grid when not given.

    Returns
    -------
    Layout
        Its ``projection`` is the one used, with every parameter filled in.
        For positions drawn as they are on a plane, that is the plane's
        coordinate system when pyproj is installed, else ``"native"``. Nodes
        whose substation has no coordinates are left out;
        :func:`~lazycim.viz.layout.auto.complete_layout` places them.

    Raises
    ------
    ValueError
        For an unknown projection; or, without pyproj, positions in several
        coordinate systems or a projection asked of positions on a plane.

    Warns
    -----
    UserWarning
        When the model states no coordinate system and the positions are not
        longitude and latitude; they are then drawn as a plane.
    """
    wanted = None if projection == "auto" else Projection.of(projection)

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

    points, plane = _in_lonlat(located, [*stations.values(), *bent])
    if plane is not None and (wanted is None or wanted.name == "native"):
        # Already on a plane: drawn as stated, with the plane kept for later.
        named = bool(plane) and _has_pyproj()
        chosen = Projection.of(f"EPSG:{plane}") if named else Projection("native")

        def place(point: Point) -> Point:
            return point
    else:
        if plane is not None:
            if not plane or not _has_pyproj():
                system = f"EPSG:{plane}" if plane else "an unstated coordinate system"
                raise ValueError(
                    f"The positions are in {system}, already on a plane; projecting "
                    f"them needs pyproj ({_GEO_HINT}) and a stated system. Use "
                    "projection='native' to draw them as they are."
                )
            convert = transformer(f"EPSG:{plane}", "EPSG:4326")
            points = {r: [convert(*p) for p in found] for r, found in points.items()}
        base = wanted or Projection("equirectangular")
        chosen = replace(
            base,
            center=center or base.center,
            parallels=parallels or base.parallels,
        ).fitted(centroid(points[s]) for s in stations.values())

        def place(point: Point) -> Point:
            return chosen.forward(*point)

    anchors = {n: place(centroid(points[s])) for n, s in stations.items()}
    positions = spread_shared(graph, anchors)
    waypoints = {b: [place(p) for p in points[b][1:-1]] for b in bent}
    return Layout(positions, waypoints, projection=chosen)
