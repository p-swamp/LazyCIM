"""Overlays read from a solved case: state variables, flows, loading."""

from __future__ import annotations

import math

import pytest

from lazycim.viz import draw_topology, overlay
from lazycim.viz.graph import GridGraph
from lazycim.viz.overlay import FlowArrows, ValueOverlay
from lazycim.viz.results import (
    BUILTINS,
    branch_flows,
    flow_arrows,
    loading,
    resolve_overlays,
    sv_angle,
    sv_voltage,
)
from lazycim.viz.scene import Colorbar, SymbolRef


@pytest.fixture
def graph(solved_repository):
    return GridGraph.from_repository(solved_repository)


# ======================================================
# State variables
# ======================================================


def test_node_voltages_come_from_sv_voltage(solved_repository, graph):
    result = sv_voltage(solved_repository, graph)

    assert isinstance(result, ValueOverlay)
    assert result.data == {"TN1": 404.0, "TN2": 398.5, "TN3": 401.2, "TN4": 131.0}
    assert result.label == "Voltage (kV)"
    assert result.target == "node"


def test_node_angles_come_from_sv_voltage_too(solved_repository, graph):
    result = sv_angle(solved_repository, graph)

    assert result.data["TN3"] == -4.0
    assert result.label == "Voltage angle (deg)"


def test_connectivity_nodes_take_the_value_of_their_topological_node(solved_repository):
    graph = GridGraph.from_repository(solved_repository, level="connectivity_node")

    result = sv_voltage(solved_repository, graph)

    assert result.data["CN1a"] == result.data["CN1b"] == 404.0
    assert result.data["CN4"] == 131.0


def test_a_substation_graph_has_no_state_variables_of_its_own(solved_repository):
    graph = GridGraph.from_repository(solved_repository, level="substation")

    with pytest.raises(ValueError, match="substation"):
        sv_voltage(solved_repository, graph)


def test_a_case_without_results_is_an_error(mini_repository):
    graph = GridGraph.from_repository(mini_repository)

    with pytest.raises(ValueError, match="SvVoltage"):
        sv_voltage(mini_repository, graph)


# ======================================================
# Flows
# ======================================================


def test_flow_is_read_at_the_first_terminal(solved_repository, graph):
    flows = branch_flows(solved_repository, graph)

    assert flows["L12"] == (100.0, 30.0)
    assert flows["L23"] == (-50.0, -10.0)


def test_branches_without_results_have_no_flow(solved_repository, graph):
    flows = branch_flows(solved_repository, graph)

    assert "L13" not in flows and "T3" not in flows


def test_flow_arrows_point_the_way_the_power_goes(solved_repository, graph):
    arrows = flow_arrows(solved_repository, graph)

    assert isinstance(arrows, FlowArrows)
    assert arrows.flows["L12"] > 0  # from its first node towards its second
    assert arrows.flows["L23"] < 0  # backwards


# ======================================================
# Loading
# ======================================================


def test_loading_is_current_over_the_lowest_rating(solved_repository, graph):
    result = loading(solved_repository, graph)

    current = math.hypot(100.0, 30.0) * 1000 / (math.sqrt(3) * 400.0)
    assert result.data == {"L12": pytest.approx(current / 300.0)}
    assert result.label == "Loading (p.u.)"
    assert result.target == "branch"


def test_loading_leaves_out_branches_without_a_rating(solved_repository, graph):
    assert "L23" not in loading(solved_repository, graph).data


def test_loading_without_any_rating_is_an_error(mini_repository):
    graph = GridGraph.from_repository(mini_repository)

    with pytest.raises(ValueError, match="rating"):
        loading(mini_repository, graph)


# ======================================================
# Names
# ======================================================


def test_the_built_in_names_are_listed():
    assert BUILTINS == ("sv.voltage", "sv.angle", "loading", "flow_arrows")


def test_names_resolve_to_overlays_and_objects_pass_through(solved_repository, graph):
    highlight = overlay.highlight("L12")

    resolved = resolve_overlays(solved_repository, graph, ["sv.voltage", highlight])

    assert isinstance(resolved[0], ValueOverlay)
    assert resolved[1] is highlight


def test_an_unknown_name_lists_the_built_ins(solved_repository, graph):
    with pytest.raises(ValueError, match=r"sv\.voltage.*flow_arrows"):
        resolve_overlays(solved_repository, graph, ["sv.current"])


def test_names_need_the_repository(graph):
    with pytest.raises(ValueError, match="repository"):
        resolve_overlays(None, graph, ["sv.voltage"])


def test_without_names_no_repository_is_needed(graph):
    highlight = overlay.highlight("L12")

    assert resolve_overlays(None, graph, [highlight]) == [highlight]


# ======================================================
# Drawn
# ======================================================


def test_named_overlays_are_drawn(solved_repository):
    figure = draw_topology(
        solved_repository, overlays=["sv.voltage", "loading", "flow_arrows"]
    )

    assert len(figure.scene.of_type(Colorbar)) == 2
    arrows = [p for p in figure.scene.of_kind("flow_arrow") if isinstance(p, SymbolRef)]
    assert {a.id for a in arrows} == {"L12", "L23"}


def test_an_arrow_points_along_the_line_the_way_power_flows(solved_repository):
    figure = draw_topology(solved_repository, overlays=["flow_arrows"])
    nodes = {m.id: m.position for m in figure.scene.of_kind("node")}
    arrows = {a.id: a for a in figure.scene.of_kind("flow_arrow")}

    for branch_id, forward in (("L12", True), ("L23", False)):
        first, last = (
            figure.graph.branches[branch_id].nodes[0],
            figure.graph.branches[branch_id].nodes[-1],
        )
        start, end = (
            (nodes[first], nodes[last]) if forward else (nodes[last], nodes[first])
        )
        expected = math.degrees(math.atan2(end[1] - start[1], end[0] - start[0]))
        difference = (arrows[branch_id].rotation - expected + 180) % 360 - 180
        assert abs(difference) < 1e-6
