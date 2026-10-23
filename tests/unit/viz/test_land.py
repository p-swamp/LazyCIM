"""Land and sea under a map: figure.land()."""

from __future__ import annotations

import json

import pytest

from lazycim.viz import draw, layout
from lazycim.viz.scene import Polyline, Region

#: Three made-up countries in GeoJSON: one round the mini grid's stations
#: (Oslo, Bergen, Trondheim), one beside it that runs off the map, and one far
#: away that is not on it at all.
COUNTRIES = {
    "type": "FeatureCollection",
    "features": [
        {
            "type": "Feature",
            "properties": {"NAME": "Norway", "ADMIN": "Kingdom of Norway"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [[4.0, 58.0], [12.0, 58.0], [12.0, 65.0], [4.0, 65.0], [4.0, 58.0]],
                    [[7.0, 61.0], [8.0, 61.0], [8.0, 62.0], [7.0, 61.0]],  # a lake
                ],
            },
        },
        {
            "type": "Feature",
            "properties": {"NAME": "Sweden"},
            "geometry": {
                "type": "MultiPolygon",
                "coordinates": [
                    [
                        [
                            [12.0, 55.0],
                            [24.0, 55.0],
                            [24.0, 69.0],
                            [12.0, 69.0],
                            [12.0, 55.0],
                        ]
                    ],
                    [[[18.0, 57.0], [19.0, 57.0], [19.0, 58.0], [18.0, 57.0]]],
                ],
            },
        },
        {
            "type": "Feature",
            "properties": {"NAME": "Iceland"},
            "geometry": {
                "type": "Polygon",
                "coordinates": [
                    [
                        [-24.0, 63.0],
                        [-13.0, 63.0],
                        [-13.0, 67.0],
                        [-24.0, 67.0],
                        [-24.0, 63.0],
                    ]
                ],
            },
        },
    ],
}


@pytest.fixture
def on_a_map(located_repository):
    return draw(
        located_repository, level="substation", layout="geographic", legend=False
    )


def land(scene):
    return [p for p in scene.of_kind("land") if isinstance(p, Region)]


# ======================================================
# What is drawn
# ======================================================


def test_each_country_on_the_map_is_a_filled_region_without_a_dashed_edge(on_a_map):
    scene = on_a_map.land(COUNTRIES).scene

    names = sorted(r.id for r in land(scene))
    assert names == ["Norway", "Sweden", "Sweden"] or names == ["Norway", "Sweden"]
    assert all(r.outline is False and r.alpha == 1.0 for r in land(scene))


def test_a_country_off_the_map_is_not_drawn(on_a_map):
    scene = on_a_map.land(COUNTRIES).scene

    assert "Iceland" not in {r.id for r in land(scene)}


def test_land_is_clipped_to_the_map_and_stays_on_the_page(on_a_map):
    scene = on_a_map.land(COUNTRIES).scene

    for region in land(scene):
        for x, y in region.points:
            assert 0.0 <= x <= scene.width and 0.0 <= y <= scene.height


def test_coasts_and_borders_are_thin_solid_lines(on_a_map):
    scene = on_a_map.land(COUNTRIES).scene

    coast = [p for p in scene.of_kind("coast") if isinstance(p, Polyline)]
    assert coast and all(line.dashes is None for line in coast)


def test_land_lies_under_everything_else(on_a_map):
    scene = on_a_map.land(COUNTRIES).scene

    under = max(p.z for p in (*land(scene), *scene.of_kind("coast")))
    assert all(p.z > under for p in scene.of_kind("branch"))
    assert all(p.z > under for p in scene.of_kind("node"))


def test_a_station_sits_on_the_land_where_its_coordinates_say(on_a_map):
    """Land goes through the same projection as the grid."""
    scene = on_a_map.land(
        {
            "type": "Polygon",
            "coordinates": [[[10.75, 59.91], [11.0, 59.91], [10.75, 60.2]]],
        }
    ).scene

    (oslo_land,) = land(scene)
    (oslo,) = [m for m in scene.of_kind("node") if m.id == "S1"]
    assert oslo_land.points[0] == pytest.approx(oslo.position, abs=1e-6)


def test_the_sea_fills_the_map_behind_the_land(on_a_map):
    scene = on_a_map.land(COUNTRIES, sea="#dceaf2").scene

    (sea,) = scene.of_kind("sea")
    assert sea.color == "#dceaf2" and sea.z < min(r.z for r in land(scene))


def test_countries_can_have_colours_of_their_own(on_a_map):
    scene = on_a_map.land(COUNTRIES, colors={"Norway": "red"}).scene

    colour = {r.id: r.color for r in land(scene)}
    assert colour["Norway"] == "#ff0000"
    assert colour["Sweden"] != "#ff0000"


def test_countries_can_be_named_by_another_property(on_a_map):
    scene = on_a_map.land(
        COUNTRIES, by="ADMIN", colors={"Kingdom of Norway": "red"}
    ).scene

    assert {r.id: r.color for r in land(scene)}["Kingdom of Norway"] == "#ff0000"


def test_grayscale_land_is_gray(located_repository):
    figure = draw(
        located_repository,
        level="substation",
        layout="geographic",
        style="ieee_1col_gray",
    )

    for region in land(figure.land(COUNTRIES).scene):
        assert region.color[1:3] == region.color[3:5] == region.color[5:7]


def test_land_follows_the_projection_chosen(located_repository):
    plain = draw(located_repository, level="substation", layout="geographic")
    lambert = draw(
        located_repository,
        level="substation",
        layout=layout.geographic(projection="lambert"),
    )

    assert (
        land(plain.land(COUNTRIES).scene)[0].points
        != land(lambert.land(COUNTRIES).scene)[0].points
    )


# ======================================================
# Where it comes from
# ======================================================


def test_a_geojson_file_can_be_given_by_path(on_a_map, tmp_path):
    path = tmp_path / "countries.geojson"
    path.write_text(json.dumps(COUNTRIES), encoding="utf-8")

    assert land(on_a_map.land(path).scene)


def test_natural_earth_is_the_default(on_a_map, tmp_path, monkeypatch):
    from lazycim import _corpora

    cached = tmp_path / "ne.geojson"
    cached.write_text(json.dumps(COUNTRIES), encoding="utf-8")
    monkeypatch.setattr(
        _corpora, "natural_earth_countries", lambda cache_dir=None: cached
    )

    assert "Norway" in {r.id for r in land(on_a_map.land().scene)}


def test_land_needs_a_map(located_repository):
    figure = draw(located_repository, level="substation", layout="stress")

    with pytest.raises(ValueError, match="geographic"):
        figure.land(COUNTRIES)


def test_land_on_a_plane_in_no_known_system_needs_pyproj(make_store, no_pyproj):
    from lazycim import CIMRepository

    from ...fixtures.graphs import mini_grid_graph

    repo = CIMRepository(
        make_store(mini_grid_graph(locations=True, crs="EPSG:25833", planar=True))
    )
    figure = draw(repo, level="substation", layout="geographic")

    with pytest.raises(ValueError, match="pyproj"):
        figure.land(COUNTRIES)


def test_a_colour_nobody_can_draw_is_refused_at_once(on_a_map):
    with pytest.raises(ValueError, match="colour"):
        on_a_map.land(COUNTRIES, fill="landish")


def test_every_renderer_draws_the_land(on_a_map, tmp_path):
    figure = on_a_map.land(COUNTRIES, sea="#dceaf2")

    assert "lc" in figure.to_tikz()
    assert any(t.name == "regions" for t in figure.to_plotly().data)
    figure.save(tmp_path / "map.pdf")
    figure.save(tmp_path / "map.svg")


def test_land_goes_onto_a_map_in_metres_when_its_system_is_known(make_store):
    """UTM positions drawn as they are; land in degrees is put into the same metres."""
    pytest.importorskip("pyproj")
    from lazycim import CIMRepository

    from ...fixtures.graphs import mini_grid_graph

    repo = CIMRepository(
        make_store(mini_grid_graph(locations=True, crs="EPSG:25833", planar=True))
    )
    figure = draw(repo, level="substation", layout="geographic", legend=False)

    assert figure.layout.projection.crs == "EPSG:25833"
    assert land(figure.land(COUNTRIES).scene)
