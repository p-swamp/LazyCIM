"""Layouts from CIM geographical locations."""

from __future__ import annotations

import math

import pytest

from lazycim.viz.graph import GridGraph
from lazycim.viz.layout.geo import PROJECTIONS, geo_layout, project

# ======================================================
# Projection
# ======================================================


def test_equirectangular_keeps_latitude_and_shrinks_longitude():
    x, y = project(10.0, 60.0, lat0=60.0)

    assert y == 60.0
    assert x == pytest.approx(10.0 * math.cos(math.radians(60.0)))


def test_at_the_equator_nothing_shrinks():
    assert project(10.0, 0.0, lat0=0.0) == (10.0, 0.0)


def test_mercator_stretches_high_latitudes():
    _, low = project(0.0, 10.0, lat0=0.0, projection="mercator")
    _, high = project(0.0, 60.0, lat0=0.0, projection="mercator")

    assert (high - low) > 50.0  # more than the 50 degrees of plain latitude


def _local_ratio(projection, lon, lat, lat0, step=1e-4):
    """Drawn east-west length over drawn north-south length, for equal ground steps."""
    x0, y0 = project(lon, lat, lat0=lat0, projection=projection)
    x1, _ = project(lon + step, lat, lat0=lat0, projection=projection)
    _, y1 = project(lon, lat + step, lat0=lat0, projection=projection)
    # On the ground a degree of longitude is cos(lat) degrees of latitude long.
    return ((x1 - x0) / math.cos(math.radians(lat))) / (y1 - y0)


@pytest.mark.parametrize("lat", [0.0, 30.0, 60.0, 70.0])
def test_mercator_keeps_shapes_at_every_latitude(lat):
    """Conformal: a small square on the ground is a square on the map."""
    assert _local_ratio("mercator", 10.0, lat, lat0=lat) == pytest.approx(1.0, rel=1e-3)
    assert _local_ratio("mercator", 10.0, lat, lat0=0.0) == pytest.approx(1.0, rel=1e-3)


def test_equirectangular_keeps_shapes_at_its_centre_latitude():
    assert _local_ratio("equirectangular", 10.0, 60.0, lat0=60.0) == pytest.approx(1.0)


@pytest.mark.parametrize("lat", [-90.0, 90.0])
def test_mercator_draws_the_poles_at_its_edge_instead_of_failing(lat):
    _, y = project(0.0, lat, lat0=0.0, projection="mercator")
    _, edge = project(0.0, math.copysign(85.05, lat), lat0=0.0, projection="mercator")

    assert y == pytest.approx(edge, abs=0.1)


def test_an_unknown_projection_is_refused():
    with pytest.raises(ValueError, match="projection"):
        project(0, 0, lat0=0, projection="sinusoidal")


def test_the_projections_are_listed():
    assert set(PROJECTIONS) == {
        "auto",
        "equirectangular",
        "mercator",
        "lambert",
        "transverse_mercator",
        "utm",
        "native",
    }


# ======================================================
# From a repository
# ======================================================


def test_substation_level_nodes_sit_at_their_substations(located_repository):
    graph = GridGraph.from_repository(located_repository, level="substation")

    layout = geo_layout(located_repository, graph)

    assert set(layout.positions) == {"S1", "S2", "S3"}
    # Oslo is east of Bergen and a little south of it; Trondheim is far north.
    assert layout["S1"][0] > layout["S2"][0]
    assert layout["S3"][1] > layout["S2"][1] > layout["S1"][1]


def test_the_scale_is_the_same_in_both_directions(located_repository):
    """Degrees of longitude shrink with the cosine of the middle latitude."""
    graph = GridGraph.from_repository(located_repository, level="substation")

    layout = geo_layout(located_repository, graph)

    dx = layout["S1"][0] - layout["S2"][0]
    dy = layout["S2"][1] - layout["S1"][1]
    expected = 5.43 * math.cos(math.radians(61.67)) / 0.48
    assert dx / dy == pytest.approx(expected, rel=0.01)


def test_nodes_in_one_substation_are_spread_around_it(located_repository):
    graph = GridGraph.from_repository(located_repository, level="bus")

    layout = geo_layout(located_repository, graph)

    assert layout["TN3"] != layout["TN4"]
    nearby = math.dist(layout["TN3"], layout["TN4"])
    far = math.dist(layout["TN3"], layout["TN2"])
    assert nearby < far / 10


def test_a_lone_node_sits_exactly_on_its_substation(located_repository):
    substations = GridGraph.from_repository(located_repository, level="substation")
    buses = GridGraph.from_repository(located_repository)

    centre = geo_layout(located_repository, substations)["S1"]

    assert geo_layout(located_repository, buses)["TN1"] == centre


def test_a_line_with_a_bend_keeps_it_as_a_waypoint(located_repository):
    graph = GridGraph.from_repository(located_repository)

    layout = geo_layout(located_repository, graph)

    assert set(layout.waypoints) == {"L12"}
    (bend,) = layout.waypoints["L12"]
    assert bend[1] > layout["TN1"][1]  # the bend is north of both ends


def test_a_straight_line_needs_no_waypoints(located_repository):
    layout = geo_layout(
        located_repository, GridGraph.from_repository(located_repository)
    )

    assert "L23" not in layout.waypoints


def test_nodes_without_coordinates_are_left_for_the_caller(mini_repository):
    graph = GridGraph.from_repository(mini_repository)

    layout = geo_layout(mini_repository, graph)

    assert len(layout) == 0


def test_a_mercator_layout_differs_from_the_default(located_repository):
    graph = GridGraph.from_repository(located_repository, level="substation")

    plain = geo_layout(located_repository, graph)
    mercator = geo_layout(located_repository, graph, projection="mercator")

    assert plain.positions != mercator.positions
    assert set(plain.positions) == set(mercator.positions)


def test_a_position_point_without_a_sequence_number_is_still_read(make_store):
    """sequenceNumber is optional in CIM; a substation's lone point needs no order."""
    from rdflib import URIRef

    from lazycim import CIMRepository

    from ...fixtures.graphs import CIM, MINI, mini_grid_graph

    full = mini_grid_graph(locations=True)
    stripped = mini_grid_graph(locations=True)
    stripped.remove(
        (URIRef(f"{MINI}PT-S1-1"), URIRef(f"{CIM}PositionPoint.sequenceNumber"), None)
    )
    with_order = CIMRepository(make_store(full))
    without = CIMRepository(make_store(stripped))
    graph = GridGraph.from_repository(with_order, level="substation")

    assert geo_layout(without, graph)["S1"] == geo_layout(with_order, graph)["S1"]


# ======================================================
# The coordinate system the positions are in
# ======================================================


def _located(make_store, **options):
    from lazycim import CIMRepository

    from ...fixtures.graphs import mini_grid_graph

    repo = CIMRepository(make_store(mini_grid_graph(locations=True, **options)))
    return repo, GridGraph.from_repository(repo, level="substation")


@pytest.mark.parametrize(
    ("urn", "code"),
    [
        ("urn:ogc:def:crs:EPSG::4326", 4326),
        ("urn:ogc:def:crs:EPSG:6.18:3:25833", 25833),
        ("EPSG:25833", 25833),
        ("http://www.opengis.net/def/crs/EPSG/0/3035", 3035),
        ("urn:ogc:def:crs:OGC:1.3:CRS84", 4326),
        ("something else", None),
    ],
)
def test_a_crs_urn_names_its_epsg_code(urn, code):
    from lazycim.viz.layout.geo import epsg_code

    assert epsg_code(urn) == code


def test_degrees_stated_as_wgs84_are_projected_as_before(make_store):
    stated, graph = _located(make_store, crs="urn:ogc:def:crs:EPSG::4326")
    unstated, _ = _located(make_store)

    assert geo_layout(stated, graph).positions == geo_layout(unstated, graph).positions


def test_metres_in_a_projected_crs_are_drawn_as_they_are(make_store):
    """EPSG:25833 is UTM 33N: already a plane, in metres. No degrees to project."""
    repo, graph = _located(make_store, crs="urn:ogc:def:crs:EPSG::25833", planar=True)

    layout = geo_layout(repo, graph)

    assert layout["S2"] == (297_000.0, 6_700_000.0)
    assert layout.waypoints["L12"] == [(440_000.0, 6_740_000.0)]


def test_metres_without_a_crs_are_taken_as_a_plane_with_a_warning(make_store):
    repo, graph = _located(make_store, planar=True)

    with pytest.warns(UserWarning, match="coordinate system"):
        layout = geo_layout(repo, graph)

    assert layout["S2"] == (297_000.0, 6_700_000.0)


def test_degrees_without_a_crs_raise_no_warning(make_store, recwarn):
    repo, graph = _located(make_store)

    geo_layout(repo, graph)

    assert not [w for w in recwarn if issubclass(w.category, UserWarning)]


def test_positions_in_two_coordinate_systems_are_refused_without_pyproj(
    make_store, no_pyproj
):
    from rdflib import RDF, Literal, URIRef

    from lazycim import CIMRepository

    from ...fixtures.graphs import CIM, MINI, mini_grid_graph

    data = mini_grid_graph(locations=True, crs="urn:ogc:def:crs:EPSG::4326")
    other = URIRef(f"{MINI}CRS-UTM")
    data.add((other, RDF.type, URIRef(f"{CIM}CoordinateSystem")))
    data.add((other, URIRef(f"{CIM}CoordinateSystem.crsUrn"), Literal("EPSG:25833")))
    location = URIRef(f"{MINI}LOC-S3")
    data.set((location, URIRef(f"{CIM}Location.CoordinateSystem"), other))
    repo = CIMRepository(make_store(data))
    graph = GridGraph.from_repository(repo, level="substation")

    with pytest.raises(ValueError, match=r"4326.*25833"):
        geo_layout(repo, graph)
