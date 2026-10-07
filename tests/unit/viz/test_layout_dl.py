"""Layouts from CIM diagram layout (the DL profile)."""

from __future__ import annotations

import pytest

from lazycim.viz.graph import GridGraph
from lazycim.viz.layout.dl import dl_layout, list_diagrams

# ======================================================
# Listing
# ======================================================


def test_the_diagrams_in_a_model_are_listed_with_their_size(diagram_repository):
    diagrams = list_diagrams(diagram_repository)

    assert {d.name: d.objects for d in diagrams} == {"Overview": 4, "Station 1": 2}


def test_a_model_without_diagrams_lists_none(mini_repository):
    assert list_diagrams(mini_repository) == []


# ======================================================
# Positions
# ======================================================


def test_nodes_sit_where_the_diagram_puts_them(diagram_repository):
    graph = GridGraph.from_repository(diagram_repository, level="substation")

    layout = dl_layout(diagram_repository, graph, "Overview")

    assert layout.coordinate_system == "diagram"
    assert set(layout.positions) == {"S1", "S2", "S3"}
    assert layout["S1"][0] > layout["S2"][0]


def test_a_downward_y_axis_is_turned_up(diagram_repository):
    """The diagram has y growing downward; the layout has it growing upward."""
    graph = GridGraph.from_repository(diagram_repository, level="substation")

    layout = dl_layout(diagram_repository, graph, "Overview")

    # In the file S3 has the smallest y (top) and S2 the largest (bottom).
    assert layout["S3"][1] > layout["S1"][1] > layout["S2"][1]


def test_a_diagram_can_be_named_by_mrid(diagram_repository):
    graph = GridGraph.from_repository(diagram_repository, level="substation")

    by_name = dl_layout(diagram_repository, graph, "Overview")
    by_id = dl_layout(diagram_repository, graph, "DG-OVERVIEW")

    assert by_name.positions == by_id.positions


def test_an_unknown_diagram_lists_the_known_ones(diagram_repository):
    graph = GridGraph.from_repository(diagram_repository, level="substation")

    with pytest.raises(ValueError, match="Overview"):
        dl_layout(diagram_repository, graph, "Nonexistent")


def test_a_node_drawn_as_a_busbar_sits_at_its_middle(diagram_repository):
    graph = GridGraph.from_repository(diagram_repository, level="connectivity_node")

    layout = dl_layout(diagram_repository, graph, "Station 1")

    assert layout["CN1a"] == (5.0, 0.0)
    assert layout["CN1b"] == (20.0, -10.0)


def test_nodes_the_diagram_does_not_show_are_left_out(diagram_repository):
    graph = GridGraph.from_repository(diagram_repository, level="connectivity_node")

    layout = dl_layout(diagram_repository, graph, "Station 1")

    assert set(layout.positions) == {"CN1a", "CN1b"}


def test_a_line_keeps_the_bends_the_diagram_gives_it(diagram_repository):
    for level in ("substation", "topological_node"):
        graph = GridGraph.from_repository(diagram_repository, level=level)

        layout = dl_layout(diagram_repository, graph, "Overview")

        assert layout.waypoints == {"L12": [(50.0, -90.0)]}


# ======================================================
# Choosing a diagram
# ======================================================


def test_the_diagram_that_shows_most_of_the_graph_is_chosen(diagram_repository):
    stations = GridGraph.from_repository(diagram_repository, level="substation")
    nodes = GridGraph.from_repository(diagram_repository, level="connectivity_node")

    assert set(dl_layout(diagram_repository, stations).positions) == {"S1", "S2", "S3"}
    assert set(dl_layout(diagram_repository, nodes).positions) == {"CN1a", "CN1b"}


def test_a_graph_no_diagram_shows_gets_an_empty_layout(diagram_repository):
    graph = GridGraph.from_repository(diagram_repository, level="topological_node")

    assert len(dl_layout(diagram_repository, graph)) == 0


def test_a_model_without_diagrams_gives_an_empty_layout(mini_repository):
    graph = GridGraph.from_repository(mini_repository)

    assert len(dl_layout(mini_repository, graph)) == 0
