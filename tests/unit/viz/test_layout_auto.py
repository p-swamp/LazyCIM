"""Automatic layouts: reproducible, complete and legible."""

from __future__ import annotations

import math
from itertools import pairwise

import pytest

from lazycim.viz.graph import GridBranch, GridGraph, GridNode
from lazycim.viz.layout import Layout
from lazycim.viz.layout.auto import METHODS, auto_layout, choose_method, complete_layout


def chain(*ids: str, kv: float | None = None) -> GridGraph:
    nodes = {n: GridNode(n, n, "topological_node", kv) for n in ids}
    branches = {
        f"{a}{b}": GridBranch(f"{a}{b}", f"{a}{b}", "line", "ACLineSegment", (a, b))
        for a, b in pairwise(ids)
    }
    return GridGraph("topological_node", nodes, branches, {})


def distance(layout: Layout, a: str, b: str) -> float:
    (ax, ay), (bx, by) = layout[a], layout[b]
    return math.hypot(ax - bx, ay - by)


def star(centre: str, *leaves: str, deeper: dict[str, str] | None = None) -> GridGraph:
    ids = [centre, *leaves, *(deeper or {}).values()]
    nodes = {n: GridNode(n, n, "topological_node", 20.0) for n in ids}
    pairs = [(centre, leaf) for leaf in leaves] + list((deeper or {}).items())
    branches = {
        f"{a}-{b}": GridBranch(f"{a}-{b}", "", "line", "ACLineSegment", (a, b))
        for a, b in pairs
    }
    return GridGraph("topological_node", nodes, branches, {})


# ======================================================
# Every method
# ======================================================


@pytest.mark.parametrize("method", [m for m in METHODS if m != "auto"])
def test_every_node_gets_a_position(small_grid, method):
    layout = auto_layout(small_grid, method)

    assert set(layout.positions) == set(small_grid.nodes)


@pytest.mark.parametrize("method", [m for m in METHODS if m != "auto"])
def test_the_same_seed_gives_the_same_layout(small_grid, method):
    first = auto_layout(small_grid, method, seed=7)
    second = auto_layout(small_grid, method, seed=7)

    assert first.positions == second.positions


@pytest.mark.parametrize("method", [m for m in METHODS if m != "auto"])
def test_no_two_nodes_share_a_position(small_grid, method):
    layout = auto_layout(small_grid, method)
    ids = sorted(layout.positions)

    closest = min(
        distance(layout, a, b) for i, a in enumerate(ids) for b in ids[i + 1 :]
    )
    assert closest > 0.2


@pytest.mark.parametrize("method", [m for m in METHODS if m != "auto"])
def test_an_empty_graph_gives_an_empty_layout(method):
    graph = GridGraph("topological_node", {}, {}, {})

    assert len(auto_layout(graph, method)) == 0


@pytest.mark.parametrize("method", [m for m in METHODS if m != "auto"])
def test_a_single_node_sits_at_the_origin(method):
    graph = GridGraph(
        "topological_node", {"a": GridNode("a", "a", "topological_node")}, {}, {}
    )

    assert auto_layout(graph, method)["a"] == (0.0, 0.0)


def test_an_unknown_method_is_refused(small_grid):
    with pytest.raises(ValueError, match="method"):
        auto_layout(small_grid, "origami")


def test_the_layout_is_abstract(small_grid):
    assert auto_layout(small_grid).coordinate_system == "abstract"


def test_a_three_winding_transformer_gets_a_position_for_its_junction():
    winding = GridBranch("T", "T", "transformer", "PowerTransformer", ("A", "B", "C"))
    nodes = {n: GridNode(n, n, "topological_node", 100.0) for n in "ABC"}
    graph = GridGraph("topological_node", nodes, {"T": winding}, {})

    assert set(auto_layout(graph, "stress").positions) == {"A", "B", "C", "T"}


# ======================================================
# Stress (Kamada-Kawai)
# ======================================================


def test_kamada_kawai_is_another_name_for_stress(small_grid):
    assert (
        auto_layout(small_grid, "kamada_kawai").positions
        == auto_layout(small_grid, "stress").positions
    )


def test_graph_distance_is_reflected_in_drawn_distance():
    layout = auto_layout(chain("a", "b", "c", "d", "e"), "stress")

    assert distance(layout, "a", "b") == pytest.approx(1.0, abs=0.15)
    assert distance(layout, "a", "e") == pytest.approx(4.0, abs=0.4)


def test_separate_islands_do_not_overlap():
    left = chain("a", "b", "c")
    right = chain("x", "y", "z")
    graph = GridGraph(
        "topological_node",
        {**left.nodes, **right.nodes},
        {**left.branches, **right.branches},
        {},
    )

    layout = auto_layout(graph, "stress")

    xs_left = [layout[n][0] for n in "abc"]
    xs_right = [layout[n][0] for n in "xyz"]
    assert max(xs_left) < min(xs_right) or max(xs_right) < min(xs_left)


# ======================================================
# Radial
# ======================================================


def test_radial_puts_the_root_at_the_centre():
    layout = auto_layout(star("hub", "a", "b", "c"), "radial", root="hub")

    assert layout["hub"] == (0.0, 0.0)


def test_radial_rings_follow_the_number_of_hops():
    graph = star("hub", "a", "b", deeper={"a": "a2"})
    layout = auto_layout(graph, "radial", root="hub")

    assert distance(layout, "hub", "a") == pytest.approx(distance(layout, "hub", "b"))
    assert distance(layout, "hub", "a2") == pytest.approx(
        2 * distance(layout, "hub", "a")
    )


def test_a_branch_stays_in_its_own_sector():
    """Children of one node are close to it and to each other, not scattered."""
    graph = star("hub", "a", "b", "c", "d", deeper={"a": "a2", "b": "b2"})
    layout = auto_layout(graph, "radial", root="hub")

    assert distance(layout, "a", "a2") < distance(layout, "a", "b2")


def test_the_default_root_is_the_busiest_node_at_the_highest_voltage():
    graph = star("hub", "a", "b", "c")

    layout = auto_layout(graph, "radial")

    assert layout["hub"] == (0.0, 0.0)


def test_a_root_can_be_a_container(small_grid):
    layout = auto_layout(small_grid, "radial", root="s3")

    assert layout["C"] == (0.0, 0.0)


def test_an_unknown_root_is_refused(small_grid):
    with pytest.raises(ValueError, match="root"):
        auto_layout(small_grid, "radial", root="nowhere")


# ======================================================
# Layered
# ======================================================


def test_higher_voltages_sit_above_lower_ones(small_grid):
    layout = auto_layout(small_grid, "layered")

    assert layout["A"][1] > layout["D"][1]
    assert layout["A"][1] == layout["B"][1] == layout["C"][1]
    assert layout["D"][1] == layout["E"][1]


def test_nodes_in_one_layer_do_not_collide(small_grid):
    layout = auto_layout(small_grid, "layered")
    xs = [layout[n][0] for n in "ABCF"]

    assert len(set(xs)) == 4


def test_a_node_of_unknown_voltage_joins_its_neighbours_layer():
    graph = chain("a", "b", "c", kv=100.0)
    nodes = dict(graph.nodes)
    nodes["b"] = GridNode("b", "b", "topological_node", None)
    graph = GridGraph("topological_node", nodes, graph.branches, {})

    layout = auto_layout(graph, "layered")

    assert layout["b"][1] == layout["a"][1]


# ======================================================
# Choosing
# ======================================================


def test_a_tree_is_laid_out_radially():
    assert choose_method(star("hub", "a", "b", "c")) == "radial"


def test_a_mesh_is_laid_out_by_stress(small_grid):
    assert choose_method(small_grid) == "stress"


def test_a_tiny_tree_is_not_worth_a_radial_layout():
    assert choose_method(chain("a", "b", "c")) == "stress"


def test_auto_uses_the_method_it_would_choose(small_grid):
    assert (
        auto_layout(small_grid, "auto").positions
        == auto_layout(small_grid, choose_method(small_grid)).positions
    )


# ======================================================
# Completing a layout
# ======================================================


def test_completing_keeps_the_positions_it_was_given(small_grid):
    given = Layout({"A": (0, 0), "B": (5, 0), "C": (2, 4)})

    done = complete_layout(small_grid, given)

    assert done["A"] == (0.0, 0.0)
    assert done["B"] == (5.0, 0.0)
    assert done["C"] == (2.0, 4.0)


def test_completing_places_every_missing_node(small_grid):
    done = complete_layout(small_grid, Layout({"A": (0, 0), "B": (5, 0)}))

    assert set(done.positions) == set(small_grid.nodes)


def test_a_missing_node_lands_near_the_nodes_it_is_joined_to(small_grid):
    given = Layout({"A": (0, 0), "B": (4, 0), "C": (2, 3.5), "D": (2, 8), "E": (4, 9)})

    done = complete_layout(small_grid, given)

    # One branch away from B, at about the length the given branches have (~4),
    # and nearer to B than to anything else.
    assert distance(done, "F", "B") == pytest.approx(4.0, abs=1.0)
    assert all(distance(done, "F", "B") < distance(done, "F", n) for n in "ACDE")


def test_completing_is_reproducible(small_grid):
    given = Layout({"A": (0, 0)})

    assert (
        complete_layout(small_grid, given, seed=3).positions
        == complete_layout(small_grid, given, seed=3).positions
    )


def test_a_complete_layout_comes_back_unchanged(small_grid):
    full = auto_layout(small_grid, "stress")

    assert complete_layout(small_grid, full).positions == full.positions


def test_completing_does_not_modify_its_argument(small_grid):
    given = Layout({"A": (0, 0)})

    complete_layout(small_grid, given)

    assert set(given.positions) == {"A"}


def test_completing_nothing_falls_back_to_a_full_layout(small_grid):
    done = complete_layout(small_grid, Layout())

    assert set(done.positions) == set(small_grid.nodes)


def test_positions_for_nodes_not_in_the_graph_are_dropped(small_grid):
    done = complete_layout(small_grid, Layout({"ghost": (1, 1), "A": (0, 0)}))

    assert "ghost" not in done


# ======================================================
# Corners
# ======================================================


def test_an_island_with_nothing_placed_goes_beside_the_placed_part():
    left = chain("a", "b", "c")
    right = chain("x", "y", "z")
    graph = GridGraph(
        "topological_node",
        {**left.nodes, **right.nodes},
        {**left.branches, **right.branches},
        {},
    )
    given = Layout({"a": (0, 0), "b": (2, 0), "c": (4, 0)})

    done = complete_layout(graph, given)

    assert set(done.positions) == set("abcxyz")
    assert min(done[n][0] for n in "xyz") > max(done[n][0] for n in "abc")
    assert done["a"] == (0.0, 0.0)


def test_a_radial_root_in_one_island_leaves_the_others_to_choose():
    left = star("hub", "a", "b", "c")
    other = star("core", "p", "q", "r")
    graph = GridGraph(
        "topological_node",
        {**left.nodes, **other.nodes},
        {**left.branches, **other.branches},
        {},
    )

    layout = auto_layout(graph, "radial", root="hub")

    assert layout["hub"] == (0.0, 0.0)
    assert set(layout.positions) == set(graph.nodes)


def test_a_three_winding_junction_sits_among_its_windings_when_layered():
    winding = GridBranch("T", "T", "transformer", "PowerTransformer", ("A", "B", "C"))
    nodes = {
        "A": GridNode("A", "A", "topological_node", 420),
        "B": GridNode("B", "B", "topological_node", 132),
        "C": GridNode("C", "C", "topological_node", 22),
    }
    graph = GridGraph("topological_node", nodes, {"T": winding}, {})

    layout = auto_layout(graph, "layered")

    ys = [layout[n][1] for n in "ABC"]
    assert min(ys) <= layout["T"][1] <= max(ys)


def test_completing_keeps_the_bars_of_nodes_in_the_graph(small_grid):
    given = Layout({"A": (0, 0)}, bars={"A": ("v", 12.0), "ghost": ("h", 3.0)})

    done = complete_layout(small_grid, given)

    assert done.bars == {"A": ("v", 12.0)}


def test_completing_nothing_keeps_the_bars_too(small_grid):
    done = complete_layout(small_grid, Layout(bars={}), seed=1)

    assert done.bars == {}


# ======================================================
# Grid
# ======================================================


def test_the_grid_method_is_offered():
    assert "grid" in METHODS


def test_every_node_sits_on_a_whole_grid_cell(small_grid):
    layout = auto_layout(small_grid, "grid")

    assert set(layout.positions) == set(small_grid.nodes)
    for x, y in layout.positions.values():
        assert x == int(x) and y == int(y)


def test_no_two_nodes_share_a_cell(small_grid):
    layout = auto_layout(small_grid, "grid")

    cells = list(layout.positions.values())
    assert len(cells) == len(set(cells))


def test_the_grid_layout_is_reproducible(small_grid):
    first = auto_layout(small_grid, "grid", seed=2)
    second = auto_layout(small_grid, "grid", seed=2)

    assert first.positions == second.positions


def test_joined_nodes_stay_close_on_the_grid(small_grid):
    layout = auto_layout(small_grid, "grid")

    for branch in small_grid.branches.values():
        a, b = branch.nodes
        assert (
            max(abs(layout[a][0] - layout[b][0]), abs(layout[a][1] - layout[b][1])) <= 4
        )


def test_nodes_that_land_on_the_same_cell_are_moved_to_a_free_one():
    nodes = {n: GridNode(n, n, "topological_node", 100.0) for n in "abcd"}
    star = GridGraph(
        "topological_node",
        nodes,
        {
            f"a{n}": GridBranch(f"a{n}", "", "line", "ACLineSegment", ("a", n))
            for n in "bcd"
        },
        {},
    )

    layout = auto_layout(star, "grid")

    assert len(set(layout.positions.values())) == 4


def test_a_single_node_sits_at_the_origin_on_the_grid():
    graph = GridGraph(
        "topological_node", {"a": GridNode("a", "a", "topological_node")}, {}, {}
    )

    assert auto_layout(graph, "grid")["a"] == (0.0, 0.0)
