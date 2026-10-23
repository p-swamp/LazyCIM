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
from typing import TYPE_CHECKING

from lazycim.expressions import F
from lazycim.viz._read import ordered_points, table
from lazycim.viz.geometry import centroid
from lazycim.viz.graph import GridGraph
from lazycim.viz.layout.core import Layout, Point
from lazycim.viz.layout.projection import PROJECTIONS, Projection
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
    projection: str = "auto",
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
    projection : str
        One of :data:`PROJECTIONS`. ``"auto"`` projects longitude and latitude
        equirectangular, and draws positions already on a plane as they are.
    center, parallels : tuple[float, float], optional
        The projection's centre ``(longitude, latitude)`` and Lambert's
        standard parallels; taken from the grid when not given.

    Returns
    -------
    Layout
        Its ``projection`` is the one used, with every parameter filled in.
        Nodes whose substation has no coordinates are left out;
        :func:`~lazycim.viz.layout.auto.complete_layout` places them.

    Raises
    ------
    ValueError
        For an unknown projection, positions in more than one coordinate
        system, or a projection asked of positions already on a plane.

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
    centres = {n: centroid(located[s][0]) for n, s in stations.items()}
    if _flat(used):
        if projection not in ("auto", "native"):
            codes = sorted({c for _, c in used if c is not None})
            system = f"EPSG:{codes[0]}" if codes else "an unstated coordinate system"
            raise ValueError(
                f"The positions are in {system}, already on a plane; projecting "
                f"them with {projection!r} needs pyproj (pip install "
                "'LazyCIM[geo]'). Use projection='native' to draw them as they are."
            )
        chosen = Projection("native")
    else:
        name = "equirectangular" if projection == "auto" else projection
        chosen = Projection(name, center, parallels).fitted(centres.values())

    anchors = {n: chosen.forward(*c) for n, c in centres.items()}
    positions = spread_shared(graph, anchors)
    waypoints = {b: [chosen.forward(*p) for p in located[b][0][1:-1]] for b in bent}
    return Layout(positions, waypoints, projection=chosen)
