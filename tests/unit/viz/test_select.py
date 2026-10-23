"""Choosing which part of a grid to draw."""

from __future__ import annotations

import pytest

from lazycim import F, L
from lazycim.demo import load_toy
from lazycim.viz import select
from lazycim.viz.graph import Container, GridBranch, GridGraph, GridNode

# ======================================================
# Containers
# ======================================================


def test_a_substation_selects_the_nodes_inside_it(small_grid):
    assert select.containers("s3").nodes(small_grid) == {"C", "D"}


def test_several_containers_are_joined(small_grid):
    assert select.containers("s1", "s4").nodes(small_grid) == {"A", "E"}


def test_a_region_selects_everything_below_it(small_grid):
    assert select.containers("r2").nodes(small_grid) == {"C", "D", "E"}


def test_a_voltage_level_selects_its_nodes(small_grid):
    assert select.containers("vl2").nodes(small_grid) == {"B", "F"}


def test_an_unknown_container_selects_nothing(small_grid):
    assert select.containers("nowhere").nodes(small_grid) == set()


def test_containers_accept_repository_objects():
    repo = load_toy()
    north = repo.query(L.Substations).where(F.name == "NORTH").first()
    inside = GridNode(
        "n1",
        "n1",
        "bus",
        containers=(Container("Substation", "SUB-NORTH", "NORTH"),),
    )
    graph = GridGraph("bus", {"n1": inside}, {}, {})

    assert select.containers(north).nodes(graph) == {"n1"}


def test_containers_accept_a_query_and_take_every_result():
    repo = load_toy()
    nodes = {
        key: GridNode(
            key,
            key,
            "bus",
            containers=(Container("Substation", f"SUB-{key}", key),),
        )
        for key in ("NORTH", "SOUTH", "EAST")
    }
    graph = GridGraph("bus", nodes, {}, {})

    assert select.containers(repo.query(L.Substations)).nodes(graph) == {
        "NORTH",
        "SOUTH",
    }


def test_a_list_of_objects_is_accepted(small_grid):
    assert select.containers(["s1", "s4"]).nodes(small_grid) == {"A", "E"}


def test_an_object_without_an_mrid_is_identified_by_its_uri(small_grid):
    thing = type("Obj", (), {"mRID": None, "uri": "s4"})()

    assert select.containers(thing).nodes(small_grid) == {"E"}


# ======================================================
# Neighbourhoods
# ======================================================


def test_zero_hops_is_the_object_itself(small_grid):
    assert select.around("A", hops=0).nodes(small_grid) == {"A"}


def test_one_hop_adds_the_direct_neighbours(small_grid):
    assert select.around("A", hops=1).nodes(small_grid) == {"A", "B", "C"}


def test_hops_cross_transformers(small_grid):
    assert select.around("A", hops=2).nodes(small_grid) == {"A", "B", "C", "D", "F"}


def test_the_default_is_one_hop(small_grid):
    assert select.around("E").nodes(small_grid) == {"D", "E"}


def test_around_a_branch_starts_from_both_its_ends(small_grid):
    assert select.around("T1", hops=0).nodes(small_grid) == {"C", "D"}


def test_around_a_substation_starts_from_all_its_nodes(small_grid):
    assert select.around("s3", hops=1).nodes(small_grid) == {"A", "B", "C", "D", "E"}


def test_negative_hops_are_refused():
    with pytest.raises(ValueError, match="hops"):
        select.around("A", hops=-1)


# ======================================================
# Voltage
# ======================================================


def test_a_minimum_voltage_keeps_the_higher_nodes(small_grid):
    assert select.voltage(min_kv=300).nodes(small_grid) == {"A", "B", "C", "F"}


def test_a_maximum_voltage_keeps_the_lower_nodes(small_grid):
    assert select.voltage(max_kv=200).nodes(small_grid) == {"D", "E"}


def test_a_voltage_range_upside_down_is_refused():
    with pytest.raises(ValueError, match="min_kv"):
        select.voltage(min_kv=500, max_kv=100)


def test_nodes_of_unknown_voltage_are_not_selected():
    graph = GridGraph("bus", {"x": GridNode("x", "x", "bus")}, {}, {})

    assert select.voltage(min_kv=1).nodes(graph) == set()


def test_collapsing_the_lower_voltages_lifts_their_equipment(small_grid):
    result = select.voltage(min_kv=300).apply(small_grid)

    assert {a.id: a.node for a in result.attachments.values()} == {
        "G1": "A",
        "L1": "C",
        "L2": "C",
    }


def test_not_collapsing_drops_the_equipment_of_removed_nodes(small_grid):
    result = select.voltage(min_kv=300, lift_attachments=False).apply(small_grid)

    assert set(result.attachments) == {"G1"}


# ======================================================
# From objects
# ======================================================


def test_objects_select_the_nodes_they_touch(small_grid):
    assert select.from_objects("A", "D").nodes(small_grid) >= {"A", "D"}


def test_the_objects_are_joined_by_the_shortest_connection(small_grid):
    """A and D are not adjacent; C is the only way between them."""
    assert select.from_objects("A", "D").nodes(small_grid) == {"A", "C", "D"}


def test_objects_already_connected_add_nothing(small_grid):
    assert select.from_objects("A", "B", "C").nodes(small_grid) == {"A", "B", "C"}


def test_three_scattered_objects_end_up_in_one_piece(small_grid):
    nodes = select.from_objects("F", "E", "A").nodes(small_grid)

    assert {"F", "E", "A"} <= nodes
    assert small_grid.subgraph(nodes).neighbors("F")  # F is connected, not stranded


def test_an_object_in_another_island_is_kept_but_not_joined():
    nodes = {n: GridNode(n, n, "bus") for n in "ABCD"}
    branches = {
        "AB": GridBranch("AB", "AB", "line", "ACLineSegment", ("A", "B")),
        "CD": GridBranch("CD", "CD", "line", "ACLineSegment", ("C", "D")),
    }
    graph = GridGraph("bus", nodes, branches, {})

    assert select.from_objects("A", "C").nodes(graph) == {"A", "C"}


def test_from_query_joins_what_a_query_matches():
    repo = load_toy()
    nodes = {n: GridNode(n, n, "bus") for n in ("LINE-1", "LINE-3", "mid")}
    graph = GridGraph(
        "bus",
        nodes,
        {
            "x": GridBranch("x", "x", "line", "ACLineSegment", ("LINE-1", "mid")),
            "y": GridBranch("y", "y", "line", "ACLineSegment", ("mid", "LINE-3")),
        },
        {},
    )
    lines = repo.query(L.ACLineSegments).where(F.name != "NORTH-SOUTH-2")

    assert select.from_query(lines).nodes(graph) == {"LINE-1", "mid", "LINE-3"}


# ======================================================
# Combining
# ======================================================


def test_selections_intersect_with_and(small_grid):
    both = select.containers("r2") & select.voltage(min_kv=300)

    assert both.nodes(small_grid) == {"C"}


def test_selections_join_with_or(small_grid):
    either = select.containers("s1") | select.containers("s4")

    assert either.nodes(small_grid) == {"A", "E"}


def test_selections_subtract_with_minus(small_grid):
    rest = select.containers("r2") - select.containers("s3")

    assert rest.nodes(small_grid) == {"E"}


def test_a_combination_lifts_if_either_side_does(small_grid):
    combined = select.voltage(min_kv=300) & select.containers("r1", "r2")

    assert combined.lift_attachments is True
    assert (select.containers("r1") | select.containers("r2")).lift_attachments is False


def test_applying_a_selection_returns_the_subgraph(small_grid):
    result = select.containers("r1").apply(small_grid)

    assert set(result.nodes) == {"A", "B", "F"}
    assert set(result.branches) == {"AB", "BF"}


def test_combining_with_something_else_is_refused(small_grid):
    with pytest.raises(TypeError):
        select.containers("s1") & {"A"}


def test_something_that_cannot_be_identified_is_refused():
    with pytest.raises(TypeError, match="Cannot tell which object"):
        select.containers(object())


def test_an_island_selects_its_buses():
    from lazycim.viz.graph import Container

    island = (Container("TopologicalIsland", "ISL", "Main"),)
    nodes = {
        "a": GridNode("a", "a", "bus", containers=island),
        "b": GridNode("b", "b", "bus"),
    }
    graph = GridGraph("bus", nodes, {}, {})

    assert select.containers("ISL").nodes(graph) == {"a"}


def test_the_old_name_for_lifting_is_gone():
    with pytest.raises(TypeError, match="collapse_lower"):
        select.voltage(min_kv=300, collapse_lower=False)


# ======================================================
# Edges
# ======================================================


def test_a_voltage_range_includes_its_ends(small_grid):
    assert select.voltage(min_kv=420.0).nodes(small_grid) >= {"A", "B", "C"}
    assert select.voltage(max_kv=132.0).nodes(small_grid) == {"D", "E"}
    assert select.voltage(min_kv=132.0, max_kv=132.0).nodes(small_grid) == {"D", "E"}


def test_an_object_with_only_an_mrid_is_identified_by_it(small_grid):
    thing = type("Thing", (), {"mRID": "s4"})()

    assert select.containers(thing).nodes(small_grid) == {"E"}


def test_a_connection_can_pass_through_several_nodes():
    nodes = {n: GridNode(n, n, "bus") for n in "abcd"}
    chain = {
        f"{x}{y}": GridBranch(f"{x}{y}", "", "line", "ACLineSegment", (x, y))
        for x, y in ("ab", "bc", "cd")
    }
    graph = GridGraph("bus", nodes, chain, {})

    assert select.from_objects("a", "d").nodes(graph) == {"a", "b", "c", "d"}


def test_three_pieces_two_joinable_and_one_stranded():
    nodes = {n: GridNode(n, n, "bus") for n in "abcxyz"}
    branches = {
        "ab": GridBranch("ab", "", "line", "ACLineSegment", ("a", "b")),
        "bc": GridBranch("bc", "", "line", "ACLineSegment", ("b", "c")),
        "xy": GridBranch("xy", "", "line", "ACLineSegment", ("x", "y")),
    }
    graph = GridGraph("bus", nodes, branches, {})

    assert select.from_objects("a", "c", "z").nodes(graph) == {"a", "b", "c", "z"}


def test_a_cycle_does_not_send_the_search_round_in_circles():
    nodes = {n: GridNode(n, n, "bus") for n in "abcd"}
    ring = {
        f"{x}{y}": GridBranch(f"{x}{y}", "", "line", "ACLineSegment", (x, y))
        for x, y in ("ab", "bc", "cd", "da")
    }
    graph = GridGraph("bus", nodes, ring, {})

    assert select.from_objects("a", "c").nodes(graph) in (
        {"a", "b", "c"},
        {"a", "c", "d"},
    )
