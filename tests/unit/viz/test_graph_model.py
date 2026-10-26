"""The GridGraph data model, independent of where a graph came from."""

from __future__ import annotations

import pytest

from lazycim.viz.graph import Attachment, GridBranch, GridGraph, GridNode


def _nodes(*ids: str, kv: float | None = None) -> dict[str, GridNode]:
    return {n: GridNode(n, n, "bus", kv) for n in ids}


# ======================================================
# Nodes
# ======================================================


def test_a_node_reports_its_substation_and_voltage_level(small_grid):
    node = small_grid.nodes["A"]

    assert node.substation.id == "s1"
    assert node.voltage_level.id == "vl1"


def test_a_node_without_containers_has_no_substation():
    node = GridNode("x", "X", "node")

    assert node.substation is None
    assert node.voltage_level is None


# ======================================================
# Queries
# ======================================================


def test_the_distinct_voltages_are_listed_highest_first(small_grid):
    assert small_grid.voltages() == [420.0, 132.0]


def test_unknown_voltages_are_left_out_of_the_list():
    graph = GridGraph("node", _nodes("a"), {}, {})

    assert graph.voltages() == []


def test_neighbours_follow_branches_in_both_directions(small_grid):
    assert small_grid.neighbors("C") == {"B", "A", "D"}


def test_neighbours_include_open_switches(small_grid):
    """An open breaker still joins two nodes; the drawing shows its state."""
    assert "F" in small_grid.neighbors("B")


def test_branches_at_a_node(small_grid):
    assert {b.id for b in small_grid.branches_at("C")} == {"BC", "CA", "T1"}


def test_attachments_at_a_node(small_grid):
    assert [a.id for a in small_grid.attachments_at("D")] == ["L1"]
    assert small_grid.attachments_at("B") == []


def test_a_graph_reports_its_size(small_grid):
    assert len(small_grid) == 6


# ======================================================
# Resolving identifiers
# ======================================================


def test_a_node_id_resolves_to_itself(small_grid):
    assert small_grid.resolve("A") == {"A"}


def test_a_branch_id_resolves_to_its_nodes(small_grid):
    assert small_grid.resolve("T1") == {"C", "D"}


def test_an_attachment_id_resolves_to_its_node(small_grid):
    assert small_grid.resolve("G1") == {"A"}


def test_a_container_id_resolves_to_its_members(small_grid):
    assert small_grid.resolve("s3") == {"C", "D"}
    assert small_grid.resolve("vl2") == {"B", "F"}
    assert small_grid.resolve("r1") == {"A", "B", "F"}


def test_an_unknown_id_resolves_to_nothing(small_grid):
    assert small_grid.resolve("nope") == set()


# ======================================================
# Subgraphs
# ======================================================


def test_a_subgraph_keeps_only_the_requested_nodes(small_grid):
    sub = small_grid.subgraph({"A", "B", "C"})

    assert set(sub.nodes) == {"A", "B", "C"}
    assert set(sub.branches) == {"AB", "BC", "CA"}


def test_a_subgraph_keeps_the_attachments_of_kept_nodes(small_grid):
    sub = small_grid.subgraph({"A", "B", "C"})

    assert set(sub.attachments) == {"G1"}


def test_a_subgraph_leaves_the_original_untouched(small_grid):
    small_grid.subgraph({"A"})

    assert len(small_grid) == 6


def test_a_subgraph_ignores_ids_that_are_not_nodes(small_grid):
    assert set(small_grid.subgraph({"A", "ghost"}).nodes) == {"A"}


def test_a_branch_losing_a_winding_keeps_the_rest():
    winding = GridBranch("T", "T", "transformer", "PowerTransformer", ("A", "B", "C"))
    graph = GridGraph("bus", _nodes("A", "B", "C"), {"T": winding}, {})

    sub = graph.subgraph({"A", "B"})

    assert sub.branches["T"].nodes == ("A", "B")


def test_dropped_attachments_can_be_lifted_to_the_kept_neighbour(small_grid):
    """Collapsing the 132 kV feeder moves its loads onto the node behind T1."""
    sub = small_grid.subgraph({"A", "B", "C", "F"}, lift_attachments=True)

    lifted = sub.attachments
    assert set(lifted) == {"G1", "L1", "L2"}
    assert lifted["L1"].node == "C"
    assert lifted["L2"].node == "C"
    assert lifted["L1"].lifted_from == "D"
    assert lifted["L2"].lifted_from == "E"
    assert lifted["G1"].lifted_from is None


def test_attachments_with_no_kept_neighbour_are_dropped():
    load = Attachment("L", "L", "load", "ConformLoad", "B")
    graph = GridGraph("bus", _nodes("A", "B"), {}, {"L": load})

    assert graph.subgraph({"A"}, lift_attachments=True).attachments == {}


# ======================================================
# networkx
# ======================================================


def test_to_networkx_has_one_edge_per_branch(small_grid):
    nx_graph = small_grid.to_networkx()

    assert nx_graph.number_of_nodes() == 6
    assert nx_graph.number_of_edges() == 6
    assert nx_graph.edges["C", "D", "T1"]["kind"] == "transformer"


def test_to_networkx_keeps_parallel_circuits_apart():
    branches = {
        "L1": GridBranch("L1", "L1", "line", "ACLineSegment", ("A", "B")),
        "L2": GridBranch("L2", "L2", "line", "ACLineSegment", ("A", "B")),
    }
    graph = GridGraph("bus", _nodes("A", "B"), branches, {})

    assert graph.to_networkx().number_of_edges() == 2


def test_a_three_winding_transformer_becomes_a_star_around_a_virtual_node():
    winding = GridBranch("T", "T", "transformer", "PowerTransformer", ("A", "B", "C"))
    graph = GridGraph("bus", _nodes("A", "B", "C"), {"T": winding}, {})

    nx_graph = graph.to_networkx()

    assert nx_graph.nodes["T"]["virtual"] is True
    assert {nx_graph.nodes[n]["virtual"] for n in "ABC"} == {False}
    assert set(nx_graph.neighbors("T")) == {"A", "B", "C"}


def test_node_attributes_carry_through_to_networkx(small_grid):
    attributes = small_grid.to_networkx().nodes["D"]

    assert attributes["kv"] == 132
    assert attributes["name"] == "D"


# ======================================================
# Validation
# ======================================================


def test_a_branch_kind_is_validated():
    with pytest.raises(ValueError, match="kind"):
        GridBranch("x", "x", "bogus", "Thing", ("a", "b"))


def test_a_branch_needs_two_nodes():
    with pytest.raises(ValueError, match="at least two nodes"):
        GridBranch("x", "x", "line", "ACLineSegment", ("a",))


def test_an_attachment_kind_is_validated():
    with pytest.raises(ValueError, match="kind"):
        Attachment("x", "x", "bogus", "Thing", "a")


# ======================================================
# Hiding switches
# ======================================================


def test_without_switches_removes_them_and_the_nodes_only_they_reached(small_grid):
    """F hangs off the grid by the open breaker BF alone."""
    result = small_grid.without_switches()

    assert "BF" not in result.branches
    assert "F" not in result.nodes
    assert set(result.nodes) == {"A", "B", "C", "D", "E"}


def test_without_switches_keeps_the_rest_untouched(small_grid):
    result = small_grid.without_switches()

    assert set(result.branches) == {"AB", "BC", "CA", "T1", "DE"}
    assert set(result.attachments) == set(small_grid.attachments)


def test_a_node_that_was_isolated_all_along_is_kept():
    graph = GridGraph("bus", _nodes("a", "b"), {}, {})

    assert set(graph.without_switches().nodes) == {"a", "b"}


def test_the_attachments_of_a_node_left_behind_go_with_it():
    nodes = _nodes("a", "b", "c")
    branches = {
        "ab": GridBranch("ab", "ab", "line", "ACLineSegment", ("a", "b")),
        "bc": GridBranch("bc", "bc", "switch", "Breaker", ("b", "c"), closed=False),
    }
    load = Attachment("l", "l", "load", "ConformLoad", "c")
    graph = GridGraph("bus", nodes, branches, {"l": load})

    assert graph.without_switches().attachments == {}


def test_a_graph_with_no_switches_comes_back_as_it_is(small_grid):
    plain = small_grid.subgraph({"A", "B", "C"})

    assert plain.without_switches() is plain


# ======================================================
# Conversions
# ======================================================


def test_selecting_keeps_the_level_and_the_attributes_networkx_sees(small_grid):
    sub = small_grid.subgraph({"A", "B", "C"})
    assert sub.level == "bus"
    assert small_grid.without_switches().level == "bus"

    nx_graph = small_grid.to_networkx()

    assert nx_graph.nodes["A"]["level"] == "bus"
    edge = nx_graph.edges["B", "F", "BF"]
    assert (edge["kind"], edge["kv"], edge["closed"], edge["name"]) == (
        "switch",
        420,
        False,
        "BF",
    )
    assert nx_graph.nodes["C"]["kv"] == 420 and nx_graph.nodes["C"]["name"] == "C"


def test_a_star_keeps_its_attributes_and_edge_keys():
    winding = GridBranch(
        "T", "Tname", "transformer", "PowerTransformer", ("A", "B", "C"), 420.0
    )
    graph = GridGraph(
        "bus",
        {n: GridNode(n, n, "bus", 100.0) for n in "ABC"},
        {"T": winding},
        {},
    )

    nx_graph = graph.to_networkx()

    junction = nx_graph.nodes["T"]
    assert (junction["name"], junction["kv"], junction["virtual"]) == (
        "Tname",
        420.0,
        True,
    )
    assert junction["level"] is None
    assert {key for _, _, key in nx_graph.edges(keys=True)} == {"T"}
    assert nx_graph.edges["A", "T", "T"]["name"] == "Tname"
    assert nx_graph.edges["A", "T", "T"]["kv"] == 420.0


def test_dropped_attachments_are_lifted_from_the_nearer_kept_node():
    nodes = {n: GridNode(n, n, "bus") for n in "abcd"}
    branches = {
        f"{x}{y}": GridBranch(f"{x}{y}", "", "line", "ACLineSegment", (x, y))
        for x, y in ("ab", "bc", "cd")
    }
    from lazycim.viz.graph import Attachment

    load = Attachment("l", "l", "load", "ConformLoad", "c")
    graph = GridGraph("bus", nodes, branches, {"l": load})

    kept = graph.subgraph({"a", "d"}, lift_attachments=True)

    assert kept.attachments["l"].node == "d"  # c is one hop from d, two from a
