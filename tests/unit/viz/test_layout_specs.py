"""One layout= argument: a method name, a spec, a Layout or a sidecar path."""

from __future__ import annotations

import pytest

from lazycim.viz import draw, layout
from lazycim.viz.layout import Layout

# ======================================================
# Names
# ======================================================


@pytest.mark.parametrize("name", ["auto", "stress", "radial", "layered"])
def test_every_automatic_method_is_named_by_a_string(small_grid, name):
    figure = draw(small_grid, layout=name)

    assert set(figure.layout.positions) >= set(figure.graph.nodes)


def test_an_unknown_name_lists_the_known_ones(small_grid):
    with pytest.raises(ValueError, match=r"stress.*geographic.*diagram"):
        draw(small_grid, layout="spring")


def test_the_old_alias_for_stress_is_gone(small_grid):
    with pytest.raises(ValueError, match="kamada_kawai"):
        draw(small_grid, layout="kamada_kawai")


def test_the_seed_makes_an_automatic_layout_reproducible(small_grid):
    first = draw(small_grid, layout="stress", seed=3).layout.positions
    again = draw(small_grid, layout="stress", seed=3).layout.positions

    assert first == again


def test_a_name_and_its_spec_give_the_same_layout(located_repository):
    by_name = draw(located_repository, layout="geographic").layout.positions
    by_spec = draw(located_repository, layout=layout.geographic()).layout.positions

    assert by_name == by_spec


# ======================================================
# Specs
# ======================================================


def test_a_geographic_spec_takes_a_projection(located_repository):
    plain = draw(located_repository, layout=layout.geographic()).layout
    mercator = draw(
        located_repository, layout=layout.geographic(projection="mercator")
    ).layout

    assert plain.positions != mercator.positions


def test_an_unknown_projection_is_refused_when_the_spec_is_made():
    with pytest.raises(ValueError, match="mercator"):
        layout.geographic(projection="sinusoidal")


def test_a_diagram_spec_names_the_diagram(diagram_repository):
    by_name = draw(
        diagram_repository, level="substation", layout=layout.diagram("Overview")
    ).layout
    by_id = draw(
        diagram_repository, level="substation", layout=layout.diagram("DG-OVERVIEW")
    ).layout

    assert by_name.positions == by_id.positions


def test_a_radial_spec_takes_its_root(small_grid):
    figure = draw(small_grid, layout=layout.radial(root="E"))

    assert figure.layout["E"] == (0.0, 0.0)


def test_a_spec_that_reads_the_model_needs_the_repository(small_grid):
    with pytest.raises(ValueError, match="repository"):
        draw(small_grid, layout=layout.geographic())


def test_the_diagrams_of_a_model_are_listed(diagram_repository):
    names = {d.name for d in layout.diagrams(diagram_repository)}

    assert names == {"Overview", "Station 1"}


# ======================================================
# Given positions
# ======================================================


def test_a_layout_object_is_kept_and_the_rest_filled_in(small_grid):
    figure = draw(small_grid, layout=Layout({"A": (5.0, 5.0)}))

    assert figure.layout["A"] == (5.0, 5.0)
    assert set(figure.layout.positions) >= set(figure.graph.nodes)


def test_a_sidecar_path_is_read(small_grid, tmp_path):
    path = tmp_path / "grid.layout.json"
    Layout({"A": (7.0, 7.0)}).save(path)

    assert draw(small_grid, layout=path).layout["A"] == (7.0, 7.0)
    assert draw(small_grid, layout=str(path)).layout["A"] == (7.0, 7.0)


def test_something_that_is_no_layout_is_refused(small_grid):
    with pytest.raises(TypeError, match="layout"):
        draw(small_grid, layout=42)


# ======================================================
# The single-line diagram snaps automatic layouts to a grid
# ======================================================


def test_an_sld_snaps_its_automatic_layout_to_whole_cells(small_grid):
    positions = draw(small_grid, kind="sld").layout.positions

    assert all(x == round(x) and y == round(y) for x, y in positions.values())


def test_a_topology_does_not_snap(small_grid):
    positions = draw(small_grid, layout="stress").layout.positions

    assert any(x != round(x) for x, _ in positions.values())


def test_an_sld_keeps_given_positions_unsnapped(small_grid):
    figure = draw(small_grid, kind="sld", layout=Layout({"A": (0.3, 0.7)}))

    assert figure.layout["A"] == (0.3, 0.7)


# ======================================================
# The seed reaches every layout (found by mutation testing)
# ======================================================


def test_a_partial_layout_is_completed_the_same_way_for_the_same_seed(small_grid):
    given = Layout({"A": (0.0, 0.0)})

    first = draw(small_grid, layout=given, seed=4).layout.positions
    again = draw(small_grid, layout=given, seed=4).layout.positions

    assert first == again


def test_a_model_layout_is_completed_the_same_way_for_the_same_seed(located_repository):
    graph = draw(located_repository, level="node", layout="geographic", seed=2)
    again = draw(located_repository, level="node", layout="geographic", seed=2)

    assert graph.layout.positions == again.layout.positions


def test_the_fallback_of_a_model_layout_is_reproducible(mini_repository):
    first = draw(mini_repository, layout="geographic", seed=5).layout.positions
    again = draw(mini_repository, layout="geographic", seed=5).layout.positions

    assert first == again


def test_a_radial_root_may_be_an_object(small_grid):
    class Named:
        mRID = "E"

    assert draw(small_grid, layout=layout.radial(root=Named())).layout["E"] == (
        0.0,
        0.0,
    )
