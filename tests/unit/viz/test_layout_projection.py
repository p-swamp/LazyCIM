"""Map projections, and the geographic layout that chooses one."""

from __future__ import annotations

import math

import pytest

from lazycim.viz import draw, layout
from lazycim.viz.graph import GridGraph
from lazycim.viz.layout import Layout
from lazycim.viz.layout.geo import geo_layout
from lazycim.viz.layout.projection import PROJECTIONS, Projection

#: Southern Norway to mid Sweden, about as much map as Nordic44 needs.
NORDIC = [(5.0, 58.0), (12.0, 64.0), (8.5, 61.0)]


def local_ratio(projection, lon, lat, step=1e-4):
    """Drawn east-west length over drawn north-south length, for equal ground steps."""
    x0, y0 = projection.forward(lon, lat)
    x1, y1 = projection.forward(lon + step, lat)
    x2, y2 = projection.forward(lon, lat + step)
    east = math.hypot(x1 - x0, y1 - y0) / math.cos(math.radians(lat))
    north = math.hypot(x2 - x0, y2 - y0)
    return east / north


# ======================================================
# The projections
# ======================================================


@pytest.mark.parametrize("name", ["mercator", "lambert", "transverse_mercator", "utm"])
@pytest.mark.parametrize(("lon", "lat"), [(5.0, 58.0), (12.0, 64.0), (8.0, 70.0)])
def test_the_conformal_projections_keep_shapes_everywhere(name, lon, lat):
    projection = Projection(name).fitted(NORDIC)

    assert local_ratio(projection, lon, lat) == pytest.approx(1.0, rel=1e-3)


def test_equirectangular_keeps_shapes_at_its_centre_latitude():
    projection = Projection("equirectangular").fitted(NORDIC)

    assert local_ratio(projection, 8.5, 61.0) == pytest.approx(1.0, rel=1e-3)


def test_lambert_parallels_sit_inside_the_span_of_latitude():
    assert Projection("lambert").fitted(NORDIC).parallels == (59.0, 63.0)


def test_parallels_given_are_kept():
    fitted = Projection("lambert", parallels=(60.0, 62.0)).fitted(NORDIC)

    assert fitted.parallels == (60.0, 62.0)


def test_lambert_is_true_to_scale_on_its_parallels_and_not_beyond():
    """Between the parallels a degree is drawn a little short, outside a little long."""
    projection = Projection("lambert").fitted(NORDIC)

    def metres_per_degree_north(lat):
        _, y0 = projection.forward(8.5, lat)
        _, y1 = projection.forward(8.5, lat + 1e-4)
        return (y1 - y0) / 1e-4

    on = metres_per_degree_north(59.0)
    between = metres_per_degree_north(61.0)
    outside = metres_per_degree_north(66.0)
    assert between < on < outside


def test_utm_takes_the_central_meridian_of_the_zone():
    """10.75° E is in zone 32, whose central meridian is 9° E."""
    projection = Projection("utm", center=(10.75, 60.0))

    x, _ = projection.forward(9.0, 60.0)

    assert x == pytest.approx(0.0, abs=1e-6)


def test_native_draws_the_positions_as_they_are():
    assert Projection("native").forward(297_000.0, 6_700_000.0) == (
        297_000.0,
        6_700_000.0,
    )


def test_an_unknown_projection_lists_the_known_ones():
    with pytest.raises(ValueError, match="lambert"):
        Projection("sinusoidal")


def test_auto_is_a_choice_for_the_layout_not_a_projection():
    assert "auto" in PROJECTIONS
    with pytest.raises(ValueError):
        Projection("auto")


def test_a_projection_round_trips_through_a_dict():
    fitted = Projection("lambert").fitted(NORDIC)

    assert Projection.from_dict(fitted.to_dict()) == fitted


# ======================================================
# The layout keeps the projection it was drawn with
# ======================================================


def _located(make_store, **options):
    from lazycim import CIMRepository

    from ...fixtures.graphs import mini_grid_graph

    repo = CIMRepository(make_store(mini_grid_graph(locations=True, **options)))
    return repo, GridGraph.from_repository(repo, level="substation")


@pytest.mark.parametrize("name", ["equirectangular", "mercator", "lambert", "utm"])
def test_a_geographic_layout_records_its_projection_with_its_parameters(
    make_store, name
):
    repo, graph = _located(make_store)

    placed = geo_layout(repo, graph, projection=name)

    assert placed.projection.name == name
    assert placed.projection.center is not None
    assert placed["S2"] == placed.projection.forward(5.32, 60.39)


def test_auto_projects_degrees_equirectangular_and_leaves_a_plane_as_it_is(
    make_store, no_pyproj
):
    degrees, graph = _located(make_store)
    metres, _ = _located(make_store, crs="EPSG:25833", planar=True)

    assert geo_layout(degrees, graph).projection.name == "equirectangular"
    assert geo_layout(metres, graph).projection.name == "native"


def test_a_projection_cannot_be_applied_to_metres_without_pyproj(make_store, no_pyproj):
    repo, graph = _located(make_store, crs="EPSG:25833", planar=True)

    with pytest.raises(ValueError, match=r"geo.*native"):
        geo_layout(repo, graph, projection="lambert")


def test_the_projection_survives_a_sidecar_round_trip(make_store, tmp_path):
    repo, graph = _located(make_store)
    placed = geo_layout(repo, graph, projection="lambert")

    again = Layout.load(placed.save(tmp_path / "map.layout.json"))

    assert again.projection == placed.projection


def test_a_sidecar_without_a_projection_still_loads(tmp_path):
    path = Layout({"a": (0, 0)}).save(tmp_path / "plain.layout.json")

    assert Layout.load(path).projection is None


def test_a_copy_and_a_part_keep_the_projection():
    kept = Layout({"a": (0, 0), "b": (1, 1)}, projection=Projection("mercator"))

    assert kept.copy().projection == kept.projection
    assert kept.restricted(["a"]).projection == kept.projection


# ======================================================
# Through draw()
# ======================================================


def test_the_projection_is_chosen_with_the_layout_spec(make_store):
    repo, _ = _located(make_store)

    figure = draw(
        repo,
        level="substation",
        layout=layout.geographic(projection="lambert", parallels=(60.0, 62.0)),
    )

    assert figure.layout.projection == Projection(
        "lambert", center=figure.layout.projection.center, parallels=(60.0, 62.0)
    )


def test_an_unknown_projection_is_refused_by_the_spec():
    with pytest.raises(ValueError, match="sinusoidal"):
        layout.geographic(projection="sinusoidal")


# ======================================================
# Any coordinate system pyproj knows (the 'geo' extra)
# ======================================================


def test_a_crs_names_a_projection_of_its_own():
    pyproj = pytest.importorskip("pyproj")

    projection = Projection.of("EPSG:3035")
    expected = pyproj.Transformer.from_crs(4326, 3035, always_xy=True).transform(10, 52)

    assert projection.name == "crs" and projection.crs == "EPSG:3035"
    assert projection.forward(10.0, 52.0) == pytest.approx(expected)
    assert Projection.of(pyproj.CRS.from_epsg(3035)) == projection


def test_a_built_in_name_is_a_projection_too():
    assert Projection.of("lambert") == Projection("lambert")
    assert Projection.of(Projection("utm")) == Projection("utm")


def test_a_crs_needs_pyproj(no_pyproj):
    with pytest.raises(ValueError, match=r"LazyCIM\[geo\]"):
        Projection.of("EPSG:3035")


def test_a_layout_is_drawn_in_any_crs(make_store, tmp_path):
    pytest.importorskip("pyproj")
    repo, _ = _located(make_store)

    figure = draw(
        repo, level="substation", layout=layout.geographic(projection="EPSG:3035")
    )

    assert figure.layout.projection == Projection.of("EPSG:3035")
    assert figure.layout["S2"] == pytest.approx(
        Projection.of("EPSG:3035").forward(5.32, 60.39)
    )
    again = Layout.load(figure.layout.save(tmp_path / "laea.layout.json"))
    assert again.projection == figure.layout.projection


def test_metres_can_be_drawn_in_another_projection(make_store):
    pyproj = pytest.importorskip("pyproj")
    repo, graph = _located(make_store, crs="EPSG:25833", planar=True)
    lon, lat = pyproj.Transformer.from_crs(25833, 4326, always_xy=True).transform(
        297_000.0, 6_700_000.0
    )

    placed = geo_layout(repo, graph, projection="lambert")

    assert placed.projection.name == "lambert"
    assert placed["S2"] == pytest.approx(placed.projection.forward(lon, lat))


def test_metres_drawn_natively_stay_as_stated_and_keep_their_crs(make_store):
    """So that land, in degrees, can later be drawn in the same metres."""
    pytest.importorskip("pyproj")
    repo, graph = _located(make_store, crs="EPSG:25833", planar=True)

    placed = geo_layout(repo, graph)

    assert placed["S2"] == (297_000.0, 6_700_000.0)
    assert placed.projection == Projection.of("EPSG:25833")


def test_positions_in_two_coordinate_systems_are_drawn_in_one(make_store):
    pyproj = pytest.importorskip("pyproj")
    from rdflib import RDF, Literal, URIRef

    from lazycim import CIMRepository

    from ...fixtures.graphs import CIM, MINI, mini_grid_graph

    data = mini_grid_graph(locations=True, crs="urn:ogc:def:crs:EPSG::4326")
    other = URIRef(f"{MINI}CRS-UTM")
    data.add((other, RDF.type, URIRef(f"{CIM}CoordinateSystem")))
    data.add((other, URIRef(f"{CIM}CoordinateSystem.crsUrn"), Literal("EPSG:25833")))
    data.set(
        (URIRef(f"{MINI}LOC-S3"), URIRef(f"{CIM}Location.CoordinateSystem"), other)
    )
    x, y = pyproj.Transformer.from_crs(4326, 25833, always_xy=True).transform(
        10.40, 63.43
    )
    point = URIRef(f"{MINI}PT-S3-1")
    data.set((point, URIRef(f"{CIM}PositionPoint.xPosition"), Literal(x)))
    data.set((point, URIRef(f"{CIM}PositionPoint.yPosition"), Literal(y)))
    repo = CIMRepository(make_store(data))
    graph = GridGraph.from_repository(repo, level="substation")

    placed = geo_layout(repo, graph, projection="mercator")

    assert placed["S3"] == pytest.approx(
        placed.projection.forward(10.40, 63.43), abs=1e-6
    )
