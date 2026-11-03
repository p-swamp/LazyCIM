"""Automatic layouts: reproducible, complete and legible."""

from __future__ import annotations

import math
from itertools import pairwise

import pytest

from lazycim.viz.graph import GridBranch, GridGraph, GridNode
from lazycim.viz.layout import Layout
from lazycim.viz.layout.auto import METHODS, auto_layout, choose_method, complete_layout


def chain(*ids: str, kv: float | None = None) -> GridGraph:
    nodes = {n: GridNode(n, n, "bus", kv) for n in ids}
    branches = {
        f"{a}{b}": GridBranch(f"{a}{b}", f"{a}{b}", "line", "ACLineSegment", (a, b))
        for a, b in pairwise(ids)
    }
    return GridGraph("bus", nodes, branches, {})


def distance(layout: Layout, a: str, b: str) -> float:
    (ax, ay), (bx, by) = layout[a], layout[b]
    return math.hypot(ax - bx, ay - by)


def star(centre: str, *leaves: str, deeper: dict[str, str] | None = None) -> GridGraph:
    ids = [centre, *leaves, *(deeper or {}).values()]
    nodes = {n: GridNode(n, n, "bus", 20.0) for n in ids}
    pairs = [(centre, leaf) for leaf in leaves] + list((deeper or {}).items())
    branches = {
        f"{a}-{b}": GridBranch(f"{a}-{b}", "", "line", "ACLineSegment", (a, b))
        for a, b in pairs
    }
    return GridGraph("bus", nodes, branches, {})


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
    graph = GridGraph("bus", {}, {}, {})

    assert len(auto_layout(graph, method)) == 0


@pytest.mark.parametrize("method", [m for m in METHODS if m != "auto"])
def test_a_single_node_sits_at_the_origin(method):
    graph = GridGraph("bus", {"a": GridNode("a", "a", "bus")}, {}, {})

    assert auto_layout(graph, method)["a"] == (0.0, 0.0)


def test_an_unknown_method_is_refused(small_grid):
    with pytest.raises(ValueError, match="method"):
        auto_layout(small_grid, "origami")


def test_a_three_winding_transformer_gets_a_position_for_its_junction():
    winding = GridBranch("T", "T", "transformer", "PowerTransformer", ("A", "B", "C"))
    nodes = {n: GridNode(n, n, "bus", 100.0) for n in "ABC"}
    graph = GridGraph("bus", nodes, {"T": winding}, {})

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
        "bus",
        {**left.nodes, **right.nodes},
        {**left.branches, **right.branches},
        {},
    )

    layout = auto_layout(graph, "stress")

    xs_left = [layout[n][0] for n in "abc"]
    xs_right = [layout[n][0] for n in "xyz"]
    assert max(xs_left) < min(xs_right) or max(xs_right) < min(xs_left)


def ring(*ids: str) -> GridGraph:
    graph = chain(*ids)
    closing = GridBranch(
        f"{ids[-1]}{ids[0]}", "", "line", "ACLineSegment", (ids[-1], ids[0])
    )
    return GridGraph("bus", graph.nodes, {**graph.branches, closing.id: closing}, {})


def _shape(layout: Layout, ids: str) -> list[tuple[float, float]]:
    """An island's positions relative to its first node: where it sits aside."""
    x0, y0 = layout[ids[0]]
    return [(round(layout[n][0] - x0, 9), round(layout[n][1] - y0, 9)) for n in ids]


def test_an_island_is_laid_out_the_same_whatever_else_is_in_the_graph():
    """Editing one island must not move the nodes of another."""
    island = ring("a", "b", "c", "d")
    small = ring("p", "q", "r", "s", "t")
    larger = ring("p", "q", "r", "s", "t", "u")

    def together(other: GridGraph) -> GridGraph:
        return GridGraph(
            "bus",
            {**island.nodes, **other.nodes},
            {**island.branches, **other.branches},
            {},
        )

    with_small = auto_layout(together(small), "stress")
    with_larger = auto_layout(together(larger), "stress")

    assert _shape(with_small, "abcd") == _shape(with_larger, "abcd")


def lattice(side: int) -> GridGraph:
    """A square mesh, side x side, with two chords: no tree, no symmetry to luck into."""
    ids = [f"n{r}_{c}" for r in range(side) for c in range(side)]
    nodes = {n: GridNode(n, n, "bus", 420.0) for n in ids}
    pairs = [
        (f"n{r}_{c}", f"n{r}_{c + 1}") for r in range(side) for c in range(side - 1)
    ]
    pairs += [
        (f"n{r}_{c}", f"n{r + 1}_{c}") for r in range(side - 1) for c in range(side)
    ]
    pairs += [
        ("n0_0", f"n{side - 1}_{side - 1}"),
        (f"n0_{side - 1}", f"n{side // 2}_0"),
    ]
    branches = {
        f"{a}-{b}": GridBranch(f"{a}-{b}", "", "line", "ACLineSegment", (a, b))
        for a, b in pairs
    }
    return GridGraph("bus", nodes, branches, {})


def test_the_stress_solver_runs_until_the_drawing_settles():
    """One more majorisation step must find almost nothing left to gain."""
    import numpy as np

    from lazycim.viz.layout import auto

    component = auto._simple(lattice(7))
    order = sorted(component)
    distances = auto._hop_matrix(component, order)
    weights = auto._weights(distances)
    inverse = np.linalg.pinv(auto._laplacian(weights))

    placed = auto._stress(component, 0)
    final = np.array([placed[n] for n in order])
    further, now = auto._stress_step(
        final, distances, weights, lambda rhs: inverse @ rhs
    )
    _, then = auto._stress_step(further, distances, weights, lambda rhs: inverse @ rhs)

    assert now - then < 1e-3 * now


def _full_stress(layout: Layout, graph: GridGraph) -> float:
    """Normalised stress against every pair's hop distance: lower is better."""
    import networkx as nx

    from lazycim.viz.layout import auto

    component = auto._simple(graph)
    total, pairs = 0.0, 0
    for a, lengths in nx.all_pairs_shortest_path_length(component):
        for b, hops in lengths.items():
            if a < b:
                drawn = distance(layout, a, b)
                total += (drawn - hops) ** 2 / hops**2
                pairs += 1
    return total / pairs


def test_a_large_island_is_drawn_almost_as_well_by_the_sparse_model(monkeypatch):
    """Above the dense limit, pivots stand in for all pairs: nearly as good."""
    from lazycim.viz.layout import auto

    graph = lattice(14)
    dense = auto_layout(graph, "stress")
    monkeypatch.setattr(auto, "_DENSE_LIMIT", 50)
    sparse = auto_layout(graph, "stress")

    assert sparse.positions != dense.positions  # the sparse model did run
    assert _full_stress(sparse, graph) < 1.3 * _full_stress(dense, graph)


def test_the_sparse_model_is_reproducible(monkeypatch):
    from lazycim.viz.layout import auto

    monkeypatch.setattr(auto, "_DENSE_LIMIT", 20)
    graph = lattice(8)

    assert auto_layout(graph, "stress", seed=4) == auto_layout(graph, "stress", seed=4)


def test_the_sparse_model_draws_hops_as_distance(monkeypatch):
    """On average, neighbours sit close and nodes five or more hops apart far."""
    import networkx as nx

    from lazycim.viz.layout import auto

    monkeypatch.setattr(auto, "_DENSE_LIMIT", 20)
    graph = lattice(8)
    layout = auto_layout(graph, "stress")

    hops = dict(nx.all_pairs_shortest_path_length(auto._simple(graph)))
    near = [distance(layout, a, b) for a in hops for b, h in hops[a].items() if h == 1]
    far = [distance(layout, a, b) for a in hops for b, h in hops[a].items() if h >= 5]
    assert sum(near) / len(near) < (sum(far) / len(far)) / 3


def test_the_layout_does_not_depend_on_the_signs_linear_algebra_picks(monkeypatch):
    """An eigenvector and its negative are both right; LAPACK builds pick either."""
    import numpy as np

    from lazycim.viz.layout import auto

    graph = ring("a", "b", "c", "d", "e", "f")
    plain = auto_layout(graph, "stress")
    eigh = np.linalg.eigh

    def flipped(matrix):
        values, vectors = eigh(matrix)
        return values, -vectors

    monkeypatch.setattr(auto.np.linalg, "eigh", flipped)

    flipped_positions = auto_layout(graph, "stress").positions
    assert flipped_positions.keys() == plain.positions.keys()
    # Point by point: approx() refuses a mapping whose values are tuples.
    for node, point in plain.positions.items():
        assert flipped_positions[node] == pytest.approx(point)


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
    nodes["b"] = GridNode("b", "b", "bus", None)
    graph = GridGraph("bus", nodes, graph.branches, {})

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
        "bus",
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
        "bus",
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
        "A": GridNode("A", "A", "bus", 420),
        "B": GridNode("B", "B", "bus", 132),
        "C": GridNode("C", "C", "bus", 22),
    }
    graph = GridGraph("bus", nodes, {"T": winding}, {})

    layout = auto_layout(graph, "layered")

    ys = [layout[n][1] for n in "ABC"]
    assert min(ys) <= layout["T"][1] <= max(ys)


def test_completing_keeps_the_bars_of_nodes_in_the_graph(small_grid):
    given = Layout(
        {"A": (0, 0)}, bars={"A": ("vertical", 12.0), "ghost": ("horizontal", 3.0)}
    )

    done = complete_layout(small_grid, given)

    assert done.bars == {"A": ("vertical", 12.0)}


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
    nodes = {n: GridNode(n, n, "bus", 100.0) for n in "abcd"}
    star = GridGraph(
        "bus",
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
    graph = GridGraph("bus", {"a": GridNode("a", "a", "bus")}, {}, {})

    assert auto_layout(graph, "grid")["a"] == (0.0, 0.0)


# ======================================================
# Exact geometry (found loose by mutation testing)
# ======================================================


def test_two_joined_nodes_sit_half_a_unit_either_side_of_the_origin():
    layout = auto_layout(chain("a", "b"), "stress")

    assert layout.positions == {"a": (-0.5, 0.0), "b": (0.5, 0.0)}


def test_the_leaves_of_a_star_share_the_circle_equally():
    layout = auto_layout(star("hub", "a", "b", "c", "d"), "radial", root="hub")

    corner = math.sqrt(0.5)
    assert layout["a"] == pytest.approx((corner, corner))
    assert layout["b"] == pytest.approx((-corner, corner))
    assert layout["c"] == pytest.approx((-corner, -corner))
    assert layout["d"] == pytest.approx((corner, -corner))


def test_a_subtree_with_more_leaves_gets_a_wider_sector():
    graph = star("hub", "a", "b", deeper={"a": "a1"})
    nodes = dict(graph.nodes)
    nodes["a2"] = GridNode("a2", "a2", "bus", 20.0)
    branches = dict(graph.branches)
    branches["a-a2"] = GridBranch("a-a2", "", "line", "ACLineSegment", ("a", "a2"))
    graph = GridGraph("bus", nodes, branches, {})

    layout = auto_layout(graph, "radial", root="hub")

    # a holds two of the three leaves: 240 degrees, centred on 120; b gets the rest.
    def at(radius, degrees):
        angle = math.radians(degrees)
        return (radius * math.cos(angle), radius * math.sin(angle))

    assert layout["a"] == pytest.approx(at(1, 120))
    assert layout["b"] == pytest.approx(at(1, 300))
    assert layout["a1"] == pytest.approx(at(2, 60))
    assert layout["a2"] == pytest.approx((-2.0, 0.0), abs=1e-9)


def test_the_default_root_is_the_node_at_the_higher_voltage():
    nodes = {
        "a": GridNode("a", "a", "bus", 100.0),
        "b": GridNode("b", "b", "bus", 400.0),
        "c": GridNode("c", "c", "bus", None),
        "d": GridNode("d", "d", "bus", None),
    }
    branches = {
        "ab": GridBranch("ab", "", "line", "ACLineSegment", ("a", "b")),
        "bc": GridBranch("bc", "", "line", "ACLineSegment", ("b", "c")),
        "bd": GridBranch("bd", "", "line", "ACLineSegment", ("b", "d")),
    }
    graph = GridGraph("bus", nodes, branches, {})

    assert auto_layout(graph, "radial")["b"] == (0.0, 0.0)


def test_a_node_of_unknown_voltage_is_the_lowest_choice_for_the_root():
    nodes = {
        "a": GridNode("a", "a", "bus", None),
        "b": GridNode("b", "b", "bus", 1.0),
    }
    graph = GridGraph(
        "bus",
        nodes,
        {"ab": GridBranch("ab", "", "line", "ACLineSegment", ("a", "b"))},
        {},
    )

    assert auto_layout(graph, "radial")["b"] == (0.0, 0.0)


def test_layered_rows_spread_over_the_width_of_the_busiest_row():
    nodes = {
        **{n: GridNode(n, n, "bus", 420.0) for n in ("t1", "t2", "t3")},
        **{n: GridNode(n, n, "bus", 132.0) for n in ("b1", "b2")},
    }
    pairs = [("t1", "t2"), ("t2", "t3"), ("t1", "b1"), ("t3", "b2")]
    branches = {
        f"{a}{b}": GridBranch(f"{a}{b}", "", "line", "ACLineSegment", (a, b))
        for a, b in pairs
    }
    graph = GridGraph("bus", nodes, branches, {})

    layout = auto_layout(graph, "layered")

    assert sorted(layout[n][0] for n in ("t1", "t2", "t3")) == [0.0, 1.0, 2.0]
    assert sorted(layout[n][0] for n in ("b1", "b2")) == [0.0, 2.0]
    assert {layout[n][1] for n in ("t1", "t2", "t3")} == {1.5}
    assert {layout[n][1] for n in ("b1", "b2")} == {0.0}


def test_a_lone_node_in_a_layered_row_sits_in_the_middle():
    nodes = {
        **{n: GridNode(n, n, "bus", 420.0) for n in ("t1", "t2", "t3")},
        "b": GridNode("b", "b", "bus", 132.0),
    }
    pairs = [("t1", "t2"), ("t2", "t3"), ("t2", "b")]
    branches = {
        f"{a}{c}": GridBranch(f"{a}{c}", "", "line", "ACLineSegment", (a, c))
        for a, c in pairs
    }

    layout = auto_layout(GridGraph("bus", nodes, branches, {}), "layered")

    assert layout["b"][0] == 1.0


def test_a_node_of_unknown_voltage_joins_the_first_of_its_neighbours_rows():
    nodes = {
        "a": GridNode("a", "a", "bus", 420.0),
        "b": GridNode("b", "b", "bus", None),
        "c": GridNode("c", "c", "bus", 132.0),
    }
    branches = {
        "ab": GridBranch("ab", "", "line", "ACLineSegment", ("a", "b")),
        "bc": GridBranch("bc", "", "line", "ACLineSegment", ("b", "c")),
    }

    layout = auto_layout(GridGraph("bus", nodes, branches, {}), "layered")

    assert layout["b"][1] == layout["a"][1] != layout["c"][1]


def test_islands_are_set_side_by_side_with_a_gap_and_a_common_middle():
    left = chain("a", "b", "c")
    right = chain("x", "y")
    graph = GridGraph(
        "bus",
        {**left.nodes, **right.nodes},
        {**left.branches, **right.branches},
        {},
    )

    layout = auto_layout(graph, "stress")

    def middle(ids):
        ys = [layout[n][1] for n in ids]
        return (min(ys) + max(ys)) / 2

    right_edge = max(layout[n][0] for n in "abc")
    assert min(layout[n][0] for n in "xy") == pytest.approx(right_edge + 1.5)
    assert middle("xy") == pytest.approx(middle("abc"))


def test_an_island_nothing_is_placed_in_is_scaled_to_the_given_layouts_unit():
    left = chain("a", "b")
    right = chain("x", "y", "z")
    graph = GridGraph(
        "bus",
        {**left.nodes, **right.nodes},
        {**left.branches, **right.branches},
        {},
    )
    given = Layout({"a": (0, 0), "b": (4, 0)})  # branches are 4 long

    done = complete_layout(graph, given)

    assert min(done[n][0] for n in "xyz") == pytest.approx(4.0 + 1.5 * 4.0)
    assert abs(done["z"][0] - done["x"][0]) == pytest.approx(
        8.0, rel=0.05
    )  # two hops of 4


def test_auto_means_whatever_choose_method_says(small_grid):
    tree = star("hub", "a", "b", "c", "d")

    assert auto_layout(tree).positions == auto_layout(tree, "radial").positions
    assert (
        auto_layout(small_grid).positions == auto_layout(small_grid, "stress").positions
    )


def test_completing_nothing_uses_the_method_and_the_seed():
    tree = star("hub", "a", "b", "c", "d")

    done = complete_layout(tree, Layout(), method="radial", seed=3)

    assert done.positions == auto_layout(tree, "radial", seed=3).positions


def test_completing_keeps_the_waypoints_of_branches_in_the_graph(small_grid):
    given = Layout({"A": (0, 0)}, waypoints={"AB": [(1.0, 1.0)], "ghost": [(2.0, 2.0)]})

    done = complete_layout(small_grid, given)

    assert done.waypoints == {"AB": [(1.0, 1.0)]}
    empty = Layout(waypoints={"AB": [(1.0, 1.0)]})
    assert complete_layout(small_grid, empty).waypoints == {"AB": [(1.0, 1.0)]}
