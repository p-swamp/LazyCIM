"""Layouts from CIM diagram layout (the DL profile)."""

from __future__ import annotations

import math

import pytest

from lazycim.viz.graph import GridGraph, GridNode
from lazycim.viz.layout.dl import dl_layout, list_diagrams

# ======================================================
# Listing
# ======================================================


def test_the_diagrams_in_a_model_are_listed_with_their_size(diagram_repository):
    diagrams = list_diagrams(diagram_repository)

    assert {d.name: d.objects for d in diagrams} == {"Overview": 4, "Station 1": 2}


def test_text_on_a_diagram_does_not_move_what_it_labels(make_store):
    """A TextDiagramObject is a DiagramObject subclass: it must not be an anchor."""
    from rdflib import Literal, URIRef

    from lazycim import CIMRepository

    from ...fixtures.graphs import (
        CIM,
        MINI,
        RDF_TYPE,
        RDFS_SUBCLASS_OF,
        mini_grid_graph,
    )

    def repository(with_text: bool) -> CIMRepository:
        graph = mini_grid_graph(diagrams=True)
        graph.add(
            (
                URIRef(f"{CIM}TextDiagramObject"),
                URIRef(RDFS_SUBCLASS_OF),
                URIRef(f"{CIM}DiagramObject"),
            )
        )
        if with_text:
            text, point = URIRef(f"{MINI}TXT-S1"), URIRef(f"{MINI}TXT-S1-1")
            for triple in (
                (text, URIRef(RDF_TYPE), URIRef(f"{CIM}TextDiagramObject")),
                (
                    text,
                    URIRef(f"{CIM}DiagramObject.Diagram"),
                    URIRef(f"{MINI}DG-OVERVIEW"),
                ),
                (
                    text,
                    URIRef(f"{CIM}DiagramObject.IdentifiedObject"),
                    URIRef(f"{MINI}S1"),
                ),
                (point, URIRef(RDF_TYPE), URIRef(f"{CIM}DiagramObjectPoint")),
                (point, URIRef(f"{CIM}DiagramObjectPoint.DiagramObject"), text),
                (point, URIRef(f"{CIM}DiagramObjectPoint.xPosition"), Literal(900.0)),
                (point, URIRef(f"{CIM}DiagramObjectPoint.yPosition"), Literal(900.0)),
                (point, URIRef(f"{CIM}DiagramObjectPoint.sequenceNumber"), Literal(1)),
            ):
                graph.add(triple)
        return CIMRepository(make_store(graph), default_namespace=CIM)

    plain, labelled = repository(False), repository(True)
    graph = GridGraph.from_repository(plain, level="substation")

    assert {d.name: d.objects for d in list_diagrams(labelled)}["Overview"] == 4
    assert (
        dl_layout(labelled, graph, "Overview").positions
        == dl_layout(plain, graph, "Overview").positions
    )


def test_a_point_without_a_sequence_number_is_still_read(make_store):
    """sequenceNumber is optional in CIM; a lone point needs no order."""
    from rdflib import URIRef

    from lazycim import CIMRepository

    from ...fixtures.graphs import CIM, MINI, mini_grid_graph

    full = mini_grid_graph(diagrams=True)
    stripped = mini_grid_graph(diagrams=True)
    stripped.remove(
        (
            URIRef(f"{MINI}DOP-OVERVIEW-S1-1"),
            URIRef(f"{CIM}DiagramObjectPoint.sequenceNumber"),
            None,
        )
    )
    with_order = CIMRepository(make_store(full))
    without = CIMRepository(make_store(stripped))
    graph = GridGraph.from_repository(with_order, level="substation")

    assert (
        dl_layout(without, graph, "Overview")["S1"]
        == dl_layout(with_order, graph, "Overview")["S1"]
    )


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


def test_buses_take_the_position_of_the_substation_the_diagram_draws(
    diagram_repository,
):
    """The overview draws substations; the buses inside them sit at those spots."""
    stations = GridGraph.from_repository(diagram_repository, level="substation")
    buses = GridGraph.from_repository(diagram_repository)

    centres = dl_layout(diagram_repository, stations, "Overview")
    layout = dl_layout(diagram_repository, buses, "Overview")

    assert layout["TN1"] == centres["S1"]  # alone in its substation
    assert layout["TN2"] == centres["S2"]
    assert layout["TN3"] != layout["TN4"]  # S3 holds two buses: spread apart
    nearby = math.dist(layout["TN3"], layout["TN4"])
    assert 0 < nearby < math.dist(layout["TN3"], layout["TN1"]) / 5


def test_the_diagram_that_shows_the_substations_is_chosen_for_buses(diagram_repository):
    buses = GridGraph.from_repository(diagram_repository)

    assert set(dl_layout(diagram_repository, buses).positions) == {
        "TN1",
        "TN2",
        "TN3",
        "TN4",
    }


def test_a_graph_no_diagram_shows_gets_an_empty_layout(diagram_repository):
    nodes = {"x": GridNode("x", "x", "topological_node")}
    graph = GridGraph("topological_node", nodes, {}, {})

    assert len(dl_layout(diagram_repository, graph)) == 0


def test_a_model_without_diagrams_gives_an_empty_layout(mini_repository):
    graph = GridGraph.from_repository(mini_repository)

    assert len(dl_layout(mini_repository, graph)) == 0


# ======================================================
# Busbars
# ======================================================


def test_a_node_drawn_as_a_line_keeps_its_orientation_and_length(diagram_repository):
    graph = GridGraph.from_repository(diagram_repository, level="connectivity_node")

    layout = dl_layout(diagram_repository, graph, "Station 1")

    assert layout.bars == {"CN1a": ("h", 10.0)}


def test_a_node_drawn_as_a_point_has_no_bar(diagram_repository):
    graph = GridGraph.from_repository(diagram_repository, level="substation")

    assert dl_layout(diagram_repository, graph, "Overview").bars == {}
