"""The public entry points: draw_topology and CIMQuery.draw."""

from __future__ import annotations

import pytest

from lazycim import F, L
from lazycim.demo import load_toy
from lazycim.viz import draw_topology, layout, select
from lazycim.viz.figure import Figure
from lazycim.viz.graph import GridBranch, GridGraph, GridNode
from lazycim.viz.layout import Layout
from lazycim.viz.layout.auto import auto_layout
from lazycim.viz.scene import Marker, Polyline

# ======================================================
# draw_topology
# ======================================================


def test_a_repository_is_drawn_end_to_end(mini_repository):
    figure = draw_topology(mini_repository)

    assert isinstance(figure, Figure)
    assert len(figure.scene.of_kind("node")) == 4
    assert figure.graph.level == "bus"


def test_a_ready_graph_can_be_drawn_without_a_repository(small_grid):
    figure = draw_topology(small_grid)

    assert len(figure.scene.of_kind("node")) == 5  # F hangs off an open breaker


def test_the_level_is_passed_to_the_extraction(mini_repository):
    figure = draw_topology(mini_repository, level="substation")

    assert {m.id for m in figure.scene.of_type(Marker) if m.kind == "node"} == {
        "S1",
        "S2",
        "S3",
    }


def test_a_selection_restricts_the_drawing(small_grid):
    figure = draw_topology(small_grid, select=select.containers("r2"))

    assert {m.id for m in figure.scene.of_type(Marker) if m.kind == "node"} == {
        "C",
        "D",
        "E",
    }


def test_a_voltage_selection_lifts_the_equipment_it_removes(small_grid):
    figure = draw_topology(small_grid, select=select.voltage(min_kv=300))

    assert len(figure.scene.of_kind("attachment")) >= 2


def test_a_query_can_be_given_as_the_selection(mini_repository):
    lines = mini_repository.query(L.ACLineSegments).where(F.name == "Line 12")

    figure = draw_topology(mini_repository, select=lines)

    assert {m.id for m in figure.scene.of_type(Marker) if m.kind == "node"} == {
        "TN1",
        "TN2",
    }


def test_objects_and_a_selection_combine(small_grid):
    figure = draw_topology(
        small_grid, select=select.from_objects("A", "D") & select.voltage(min_kv=300)
    )

    assert {m.id for m in figure.scene.of_type(Marker) if m.kind == "node"} == {
        "A",
        "C",
    }


def test_an_empty_selection_is_an_error(small_grid):
    with pytest.raises(ValueError, match="selection is empty"):
        draw_topology(small_grid, select=select.containers("nowhere"))


def test_the_layout_name_and_seed_are_used(small_grid):
    first = draw_topology(small_grid, layout="stress", seed=1).layout
    second = draw_topology(small_grid, layout="stress", seed=1).layout
    layered = draw_topology(small_grid, layout="layered").layout

    assert first.positions == second.positions
    assert layered.positions != first.positions


def test_a_saved_layout_is_reused_and_the_rest_filled_in(small_grid, tmp_path):
    saved = Layout({"A": (0, 0), "B": (4, 0), "C": (2, 3)})
    sidecar = tmp_path / "grid.layout.json"
    saved.save(sidecar)

    figure = draw_topology(small_grid, layout=sidecar)

    assert figure.layout["A"] == (0.0, 0.0)
    assert figure.layout["C"] == (2.0, 3.0)
    assert set(figure.layout.positions) == set(figure.graph.nodes)


def test_a_layout_object_can_be_given_directly(small_grid):
    figure = draw_topology(small_grid, layout=Layout({"A": (0, 0)}))

    assert figure.layout["A"] == (0.0, 0.0)


def test_the_layout_used_can_be_saved_and_tweaked(small_grid, tmp_path):
    figure = draw_topology(small_grid)
    figure.layout.update({"A": (10, 10)}).save(tmp_path / "mine.json")

    again = draw_topology(small_grid, layout=tmp_path / "mine.json")

    assert again.layout["A"] == (10.0, 10.0)


def test_style_title_labels_and_overlays_are_applied(small_grid):
    figure = draw_topology(
        small_grid,
        style="ieee_2col_gray",
        title="Hello",
        labels="none",
    ).highlight("AB")

    assert figure.scene.width == pytest.approx(181.9 / 25.4 * 72)
    assert figure.scene.style.grayscale is True
    assert [t.text for t in figure.scene.of_kind("title")] == ["Hello"]
    assert figure.scene.of_kind("label") == []
    assert any(isinstance(p, Polyline) for p in figure.scene.of_kind("highlight"))


def test_the_extracted_graph_is_kept_for_inspection(mini_repository):
    figure = draw_topology(mini_repository)

    assert isinstance(figure.graph, GridGraph)
    assert "L12" in figure.graph.branches


def test_the_toy_model_is_drawable():
    figure = draw_topology(load_toy())

    assert len(figure.scene.of_kind("node")) == 4
    assert len(figure.scene.of_type(Polyline)) >= 3


def test_something_that_is_not_a_grid_is_refused():
    with pytest.raises(TypeError, match="repository"):
        draw_topology("grid.xml")


# ======================================================
# CIMQuery.draw
# ======================================================


def test_a_query_draws_the_grid_around_its_results(mini_repository):
    lines = mini_repository.query(L.ACLineSegments).where(F.name == "Line 12")

    figure = lines.draw()

    assert {m.id for m in figure.scene.of_type(Marker) if m.kind == "node"} == {
        "TN1",
        "TN2",
    }


def test_the_shortcut_forwards_its_options(mini_repository):
    figure = mini_repository.query(L.ACLineSegments).draw(
        title="Lines", style="ieee_2col"
    )

    assert [t.text for t in figure.scene.of_kind("title")] == ["Lines"]
    assert figure.scene.style.name == "ieee_2col"


def test_the_shortcut_names_the_kind_of_drawing(mini_repository):
    with pytest.raises(ValueError, match="topology"):
        mini_repository.query(L.ACLineSegments).draw("hologram")


# ======================================================
# Switches
# ======================================================


def test_switches_are_hidden_by_default_at_the_topological_level(small_grid):
    figure = draw_topology(small_grid)

    assert "BF" not in figure.graph.branches
    assert "F" not in figure.graph.nodes


def test_switches_can_be_shown(small_grid):
    figure = draw_topology(small_grid, switches=True)

    assert "BF" in figure.graph.branches


def test_switches_are_shown_by_default_at_the_connectivity_level(mini_repository):
    figure = draw_topology(mini_repository, level="node")

    assert "BRK1" in figure.graph.branches


def test_switches_can_be_hidden_at_the_connectivity_level(mini_repository):
    figure = draw_topology(mini_repository, level="node", switches=False)

    assert "BRK1" not in figure.graph.branches
    assert "DIS2" not in figure.graph.branches


def test_open_switches_do_not_pull_on_the_layout(small_grid):
    hidden = draw_topology(small_grid, seed=1)
    shown = draw_topology(small_grid, seed=1, switches=True)

    assert set(hidden.layout.positions) < set(shown.layout.positions)


# ======================================================
# Geographic layout
# ======================================================


def test_a_geographic_layout_uses_the_coordinates_in_the_model(located_repository):
    figure = draw_topology(located_repository, layout="geographic", level="substation")

    assert figure.layout["S1"][0] > figure.layout["S2"][0]


def test_a_bent_line_is_drawn_with_its_bend(located_repository):
    figure = draw_topology(located_repository, layout="geographic")

    line = next(
        p
        for p in figure.scene.of_kind("branch")
        if p.id == "L12" and isinstance(p, Polyline)
    )
    assert len(line.points) == 3


def test_a_geographic_layout_keeps_the_true_proportions(located_repository):
    figure = draw_topology(located_repository, layout="geographic", level="substation")
    nodes = {m.id: m for m in figure.scene.of_type(Marker) if m.kind == "node"}

    dx = nodes["S1"].position[0] - nodes["S2"].position[0]
    dy = nodes["S3"].position[1] - nodes["S1"].position[1]
    assert dx / dy == pytest.approx(5.43 * 0.4775 / 3.52, rel=0.02)


def test_the_projection_can_be_chosen(located_repository):
    plain = draw_topology(located_repository, layout="geographic", level="substation")
    mercator = draw_topology(
        located_repository,
        layout=layout.geographic(projection="mercator"),
        level="substation",
    )

    assert plain.layout.positions != mercator.layout.positions


def test_nodes_without_coordinates_are_placed_among_those_with(located_repository):
    graph = located_repository.db.graph
    for triple in [t for t in graph if "S3" in str(t[0]) and "LOC" in str(t[0])]:
        graph.remove(triple)
    for triple in [t for t in graph if "PT-S3" in str(t[0])]:
        graph.remove(triple)

    figure = draw_topology(located_repository, layout="geographic", level="substation")

    assert set(figure.layout.positions) == {"S1", "S2", "S3"}


def test_a_model_with_no_coordinates_falls_back_to_an_automatic_layout(mini_repository):
    figure = draw_topology(mini_repository, layout="geographic")

    assert len(figure.layout) == len(figure.graph.nodes)


def test_a_geographic_layout_needs_the_repository(small_grid):
    with pytest.raises(ValueError, match="repository"):
        draw_topology(small_grid, layout="geographic")


# ======================================================
# Diagram layout
# ======================================================


def test_a_diagram_layout_follows_the_models_own_drawing(diagram_repository):
    figure = draw_topology(
        diagram_repository,
        layout=layout.diagram("Overview"),
        level="substation",
    )

    assert figure.layout["S3"][1] > figure.layout["S2"][1]


def test_the_diagram_is_chosen_automatically(diagram_repository):
    figure = draw_topology(diagram_repository, layout="diagram", level="node")

    assert figure.layout["CN1b"] == (20.0, -10.0)
    assert set(figure.layout.positions) == set(figure.graph.nodes)  # rest filled in


def test_a_bend_in_the_diagram_is_drawn(diagram_repository):
    figure = draw_topology(
        diagram_repository,
        layout=layout.diagram("Overview"),
        level="substation",
    )

    line = next(
        p
        for p in figure.scene.of_kind("branch")
        if p.id == "L12" and isinstance(p, Polyline)
    )
    assert len(line.points) == 3


def test_a_model_without_diagrams_falls_back_to_an_automatic_layout(mini_repository):
    figure = draw_topology(mini_repository, layout="diagram")

    assert set(figure.layout.positions) == set(figure.graph.nodes)


def test_a_diagram_layout_needs_the_repository(small_grid):
    with pytest.raises(ValueError, match="repository"):
        draw_topology(small_grid, layout="diagram")


def test_an_unknown_diagram_is_an_error(diagram_repository):
    with pytest.raises(ValueError, match="Overview"):
        draw_topology(diagram_repository, layout=layout.diagram("Nope"))


def test_grayscale_is_chosen_with_the_style(small_grid):
    with pytest.raises(TypeError, match="grayscale"):
        draw_topology(small_grid, grayscale=True)


# ======================================================
# What the options reach
# ======================================================


def test_the_seed_reaches_the_automatic_layout(small_grid):
    graph = small_grid.without_switches()

    drawn = draw_topology(small_grid, seed=5).layout

    assert drawn.positions == auto_layout(graph, "auto", seed=5).positions


def test_the_root_reaches_a_radial_layout(small_grid):
    figure = draw_topology(small_grid, layout=layout.radial(root="s3"))

    assert figure.layout["C"] == (0.0, 0.0)


def test_an_island_a_given_layout_misses_is_placed_beside_it():
    islands = GridGraph(
        "bus",
        {n: GridNode(n, n, "bus", 100.0) for n in "abxy"},
        {
            "ab": GridBranch("ab", "ab", "line", "ACLineSegment", ("a", "b")),
            "xy": GridBranch("xy", "xy", "line", "ACLineSegment", ("x", "y")),
        },
        {},
    )
    given = Layout({"a": (0, 0), "b": (2, 0)})

    placed = draw_topology(islands, layout=given).layout

    assert placed["a"] == (0.0, 0.0)
    assert min(placed["x"][0], placed["y"][0]) > 2.0


def test_the_legend_switch_reaches_the_scene(small_grid):
    assert draw_topology(small_grid, legend=False).scene.of_kind("legend") == []
    assert draw_topology(small_grid).scene.of_kind("legend")


def test_the_attachments_switch_reaches_the_scene(small_grid):
    assert (
        draw_topology(small_grid, attachments=False).scene.of_kind("attachment") == []
    )
    assert draw_topology(small_grid).scene.of_kind("attachment")


def test_the_error_for_the_wrong_kind_of_source_names_what_was_given():
    with pytest.raises(TypeError, match="str"):
        draw_topology("grid.xml")
