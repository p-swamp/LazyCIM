"""Overlays read from a solved case: state variables, flows, loading."""

from __future__ import annotations

import math

import pytest

from lazycim.viz import draw_topology
from lazycim.viz.graph import GridGraph
from lazycim.viz.overlay import FlowArrows, ValueOverlay
from lazycim.viz.results import (
    RESULTS,
    branch_flows,
    flow_arrows,
    loading,
    read_flows,
    read_values,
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
    graph = GridGraph.from_repository(solved_repository, level="node")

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


@pytest.fixture
def only_far_ends(monkeypatch):
    """Keep the flow results of each branch's second terminal only."""
    from lazycim.viz import results

    read = results._terminal_flows

    def far_ends(repo):
        return {t: pq for t, pq in read(repo).items() if t.endswith(".T2")}

    monkeypatch.setattr(results, "_terminal_flows", far_ends)


def test_a_flow_read_at_the_far_terminal_is_turned_round(
    solved_repository, graph, only_far_ends
):
    """p at the last terminal is power into the branch there, so it flows last to first."""
    flows = branch_flows(solved_repository, graph)

    assert flows["L12"] == (99.0, 28.0)
    assert flows["L23"] == (-50.5, -9.0)


def test_flow_arrows_point_the_same_way_whichever_end_was_read(
    solved_repository, graph, only_far_ends
):
    arrows = flow_arrows(solved_repository, graph)

    assert arrows.flows["L12"] > 0
    assert arrows.flows["L23"] < 0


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


def test_loading_takes_the_more_loaded_end(solved_repository, graph, monkeypatch):
    from lazycim.viz import results

    monkeypatch.setattr(
        results,
        "_terminal_flows",
        lambda repo: {"L12.T1": (100.0, 30.0), "L12.T2": (-200.0, -60.0)},
    )

    current = math.hypot(200.0, 60.0) * 1000 / (math.sqrt(3) * 400.0)
    assert loading(solved_repository, graph).data == {
        "L12": pytest.approx(current / 300.0)
    }


def test_a_transformer_end_is_measured_against_its_own_voltage_and_limit(
    solved_repository, graph, monkeypatch
):
    """The 132 kV current must not be divided by a limit set on the 400 kV side."""
    from lazycim.viz import results

    monkeypatch.setattr(
        results, "_terminal_flows", lambda repo: {"T3.T2": (-50.0, -10.0)}
    )
    monkeypatch.setattr(
        results, "_ratings", lambda repo: {"T3.T1": 100.0, "L12.T1": 300.0}
    )

    with pytest.raises(ValueError, match="rating"):
        loading(solved_repository, graph)

    monkeypatch.setattr(results, "_ratings", lambda repo: {"T3.T2": 250.0})

    current = math.hypot(50.0, 10.0) * 1000 / (math.sqrt(3) * 132.0)
    assert loading(solved_repository, graph).data == {
        "T3": pytest.approx(current / 250.0)
    }


def test_a_line_end_without_a_limit_borrows_the_other_ends(
    solved_repository, graph, only_far_ends
):
    """Both ends of a line are at one voltage, so one rating serves both."""
    current = math.hypot(99.0, 28.0) * 1000 / (math.sqrt(3) * 400.0)
    assert loading(solved_repository, graph).data == {
        "L12": pytest.approx(current / 300.0)
    }


def test_loading_leaves_out_branches_without_a_rating(solved_repository, graph):
    assert "L23" not in loading(solved_repository, graph).data


def test_loading_without_any_rating_is_an_error(mini_repository):
    graph = GridGraph.from_repository(mini_repository)

    with pytest.raises(ValueError, match="rating"):
        loading(mini_repository, graph)


# ======================================================
# Names
# ======================================================


def test_the_results_are_named_plainly():
    assert tuple(RESULTS) == ("voltage", "angle", "loading")


@pytest.mark.parametrize("name", ["voltage", "angle", "loading"])
def test_a_result_is_read_by_name(solved_repository, graph, name):
    assert isinstance(read_values(solved_repository, graph, name), ValueOverlay)


def test_an_unknown_name_lists_the_results(solved_repository, graph):
    with pytest.raises(ValueError, match=r"'sv\.voltage'.*voltage.*angle.*loading"):
        read_values(solved_repository, graph, "sv.voltage")


def test_a_result_needs_the_repository(graph):
    with pytest.raises(ValueError, match="repository"):
        read_values(None, graph, "voltage")


def test_flows_are_read_as_arrows(solved_repository, graph):
    assert isinstance(read_flows(solved_repository, graph), FlowArrows)


def test_flows_need_the_repository(graph):
    with pytest.raises(ValueError, match="repository"):
        read_flows(None, graph)


# ======================================================
# Drawn
# ======================================================


def test_named_overlays_are_drawn(solved_repository):
    figure = (
        draw_topology(solved_repository).values("voltage").values("loading").flows()
    )

    assert len(figure.scene.of_type(Colorbar)) == 2
    arrows = [p for p in figure.scene.of_kind("flow_arrow") if isinstance(p, SymbolRef)]
    assert {a.id for a in arrows} == {"L12", "L23"}


def test_an_arrow_points_along_the_line_the_way_power_flows(solved_repository):
    figure = draw_topology(solved_repository).flows()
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
