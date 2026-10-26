"""The single-line diagram scene: bars, orthogonal links, equipment on them."""

from __future__ import annotations

import itertools
import math

import pytest

from lazycim.viz import overlay
from lazycim.viz.graph import (
    Attachment,
    GridBranch,
    GridGraph,
    GridNode,
)
from lazycim.viz.layout import Layout
from lazycim.viz.scene import Marker, Polyline, SymbolRef, Text
from lazycim.viz.sld.builder import build_sld_scene
from lazycim.viz.style import PRESETS, resolve_style

#: A row of three 420 kV buses, with the 132 kV feeder D-E hanging from the middle.
POSITIONS = {
    "A": (0.0, 3.0),
    "C": (4.0, 3.0),
    "B": (8.0, 3.0),
    "F": (12.0, 3.0),
    "D": (4.0, 1.5),
    "E": (4.0, 0.0),
}


@pytest.fixture
def layout():
    return Layout(POSITIONS)


def build(graph, layout, **options):
    options.setdefault("style", "ieee_2col")
    return build_sld_scene(graph, layout, **options)


def by_id(scene, kind, primitive_type=None):
    found = scene.of_kind(kind)
    if primitive_type is not None:
        found = [p for p in found if isinstance(p, primitive_type)]
    return {p.id: p for p in found}


def on_bar(bar, point, tolerance=1e-6):
    (x0, y0), (x1, y1) = bar.points
    return (
        min(x0, x1) - tolerance <= point[0] <= max(x0, x1) + tolerance
        and min(y0, y1) - tolerance <= point[1] <= max(y0, y1) + tolerance
    )


def is_orthogonal(points):
    return all(a[0] == b[0] or a[1] == b[1] for a, b in itertools.pairwise(points))


def small(graph_nodes, branches=(), attachments=()):
    nodes = {n: GridNode(n, n.upper(), "bus", kv) for n, kv in graph_nodes.items()}
    return GridGraph(
        "bus",
        nodes,
        {b.id: b for b in branches},
        {a.id: a for a in attachments},
    )


def line(key, a, b, kv=420.0, kind="line"):
    return GridBranch(key, key, kind, "ACLineSegment", (a, b), kv)


# ======================================================
# Bars
# ======================================================


def test_every_node_is_a_thick_horizontal_bar(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    bars = by_id(scene, "bar", Polyline)

    assert set(bars) == {"A", "B", "C", "D", "E"}
    for bar in bars.values():
        (x0, y0), (x1, y1) = bar.points
        assert y0 == y1 and x1 > x0
    assert bars["A"].width > resolve_style("ieee_2col").line_width


def test_a_bar_takes_its_voltage_colour(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    bars = by_id(scene, "bar", Polyline)
    style = resolve_style("ieee_2col")

    assert bars["A"].color == style.voltage_style(420).color
    assert bars["D"].color == style.voltage_style(132).color


def test_a_busier_bar_is_longer():
    graph = small(
        {"hub": 420.0, "a": 420.0, "b": 420.0, "c": 420.0, "d": 420.0},
        [line(f"h{n}", "hub", n) for n in "abc"] + [line("hd", "hub", "d")],
    )
    layout = Layout(
        {"hub": (6, 0), "a": (0, 4), "b": (4, 4), "c": (8, 4), "d": (12, 4)}
    )

    scene = build(graph, layout)
    bars = by_id(scene, "bar", Polyline)

    def length(bar):
        return abs(bar.points[1][0] - bar.points[0][0])

    assert length(bars["hub"]) > 2 * length(bars["a"]) - 1e-9  # four ports vs one
    assert length(bars["hub"]) > length(bars["a"])


def test_a_length_from_the_layout_is_used_at_the_drawing_scale(small_grid):
    graph = small_grid.subgraph(set(POSITIONS) - {"F"})
    plain = build(graph, Layout(POSITIONS))
    given = build(graph, Layout(POSITIONS, bars={"A": ("horizontal", 1.5)}))
    scale = given.meta["scale"]

    bar = by_id(given, "bar", Polyline)["A"]
    assert abs(bar.points[1][0] - bar.points[0][0]) == pytest.approx(1.5 * scale)
    assert by_id(plain, "bar", Polyline)["A"].points != bar.points


def test_a_vertical_bar_is_drawn_vertical(small_grid):
    graph = small_grid.subgraph(set(POSITIONS) - {"F"})
    scene = build(graph, Layout(POSITIONS, bars={"A": ("vertical", 1.0)}))

    (x0, y0), (x1, y1) = by_id(scene, "bar", Polyline)["A"].points
    assert x0 == x1 and y1 > y0


def test_bars_are_not_drawn_as_node_markers(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)

    assert scene.of_kind("node") == []


# ======================================================
# Links
# ======================================================


def test_every_link_is_orthogonal_and_runs_from_bar_to_bar(small_grid, layout):
    graph = small_grid.subgraph(set(POSITIONS) - {"F"})
    scene = build(graph, layout)
    bars = by_id(scene, "bar", Polyline)

    links = [p for p in scene.of_kind("branch") if isinstance(p, Polyline)]
    assert {link.id for link in links} == set(graph.branches)
    for link in links:
        assert is_orthogonal(link.points)
    for branch in graph.branches.values():
        if branch.kind == "transformer":
            continue
        (path,) = [lk for lk in links if lk.id == branch.id]
        assert on_bar(bars[branch.nodes[0]], path.points[0])
        assert on_bar(bars[branch.nodes[-1]], path.points[-1])


def test_a_link_leaves_its_bar_at_right_angles_or_from_its_end(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    bars = by_id(scene, "bar", Polyline)

    for link in (p for p in scene.of_kind("branch") if isinstance(p, Polyline)):
        start, second = link.points[0], link.points[1]
        bar = next((b for b in bars.values() if on_bar(b, start)), None)
        if bar is None:  # the second half of a transformer link starts mid-way
            continue
        ends = {bar.points[0], bar.points[1]}
        leaves_vertically = start[0] == second[0]
        leaves_from_an_end = start in ends and start[1] == second[1]
        assert leaves_vertically or leaves_from_an_end


def test_bars_in_line_are_joined_end_to_end_by_a_straight_line(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    bars = by_id(scene, "bar", Polyline)

    (link,) = [
        p for p in scene.of_kind("branch") if p.id == "CA" and isinstance(p, Polyline)
    ]
    assert len(link.points) == 2
    assert link.points[0][1] == link.points[1][1] == bars["A"].points[0][1]


def test_no_two_ports_on_a_bar_coincide(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    paths: dict[str, list[tuple[float, float]]] = {}
    for primitive in scene.of_kind("branch"):
        if isinstance(primitive, Polyline):
            paths.setdefault(primitive.id, []).extend(primitive.points)

    ends = [point for points in paths.values() for point in (points[0], points[-1])]

    assert len(ends) == len(set(ends))


def test_parallel_circuits_get_separate_ports():
    graph = small(
        {"a": 420.0, "b": 420.0}, [line("l1", "a", "b"), line("l2", "a", "b")]
    )

    scene = build(graph, Layout({"a": (0, 0), "b": (6, 0)}))
    links = by_id(scene, "branch", Polyline)

    assert links["l1"].points != links["l2"].points
    assert links["l1"].points[0] != links["l2"].points[0]


def test_layout_waypoints_are_kept():
    graph = small({"a": 420.0, "b": 420.0}, [line("l", "a", "b")])
    layout = Layout({"a": (0, 0), "b": (6, 0)}, waypoints={"l": [(3.0, 2.0)]})

    scene = build(graph, layout)

    (link,) = [p for p in scene.of_kind("branch") if isinstance(p, Polyline)]
    assert is_orthogonal(link.points)
    assert max(y for _, y in link.points) > scene.of_kind("bar")[0].points[0][1]


def test_a_link_takes_the_colour_and_weight_of_its_voltage(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    links = by_id(scene, "branch", Polyline)
    style = resolve_style("ieee_2col")

    assert links["AB"].color == style.voltage_style(420).color
    assert links["DE"].width < links["AB"].width


# ======================================================
# Inline equipment
# ======================================================


def test_a_transformer_sits_on_its_link_with_each_half_in_its_own_colour(
    small_grid, layout
):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    symbol = by_id(scene, "branch_symbol", SymbolRef)["T1"]
    halves = [
        p for p in scene.of_kind("branch") if p.id == "T1" and isinstance(p, Polyline)
    ]
    style = resolve_style("ieee_2col")

    assert symbol.symbol == "transformer"
    assert {h.color for h in halves} == {
        style.voltage_style(420).color,
        style.voltage_style(132).color,
    }
    assert halves[0].points[-1] == pytest.approx(halves[1].points[0])
    assert any(math.dist(symbol.position, p) < 1e-6 for h in halves for p in h.points)


def test_the_transformer_faces_along_its_link(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    symbol = by_id(scene, "branch_symbol", SymbolRef)["T1"]

    assert symbol.rotation % 180 == pytest.approx(90.0)  # C above D: a vertical link


def test_a_series_compensator_is_drawn_on_its_link():
    graph = small(
        {"a": 420.0, "b": 420.0}, [line("c", "a", "b", kind="series_compensator")]
    )

    scene = build(graph, Layout({"a": (0, 0), "b": (6, 0)}))

    assert by_id(scene, "branch_symbol", SymbolRef)["c"].symbol == "series_compensator"


def test_three_windings_meet_at_a_junction_by_orthogonal_legs():
    winding = GridBranch(
        "T", "T", "transformer", "PowerTransformer", ("a", "b", "c"), 420.0
    )
    graph = small({"a": 420.0, "b": 132.0, "c": 22.0}, [winding])
    layout = Layout({"a": (0, 4), "b": (-3, 0), "c": (3, 0), "T": (0, 2)})

    scene = build(graph, layout)

    legs = [
        p for p in scene.of_kind("branch") if p.id == "T" and isinstance(p, Polyline)
    ]
    assert len(legs) == 3
    assert all(is_orthogonal(leg.points) for leg in legs)
    assert by_id(scene, "branch_symbol", SymbolRef)["T"].symbol == "transformer"


# ======================================================
# Attachments
# ======================================================


def test_a_generator_hangs_from_its_bar_on_a_perpendicular_stub(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    bars = by_id(scene, "bar", Polyline)
    symbol = next(s for s in scene.of_kind("attachment") if s.symbol == "generator_ac")
    stub = next(p for p in scene.of_kind("stub") if p.id == symbol.id)

    assert on_bar(bars["A"], stub.points[0])
    assert stub.points[0][0] == stub.points[1][0]  # perpendicular to a horizontal bar
    assert math.dist(symbol.position, stub.points[1]) <= symbol.size


def test_a_load_is_drawn_as_an_arrow_leaving_its_bar(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)

    loads = [s for s in scene.of_kind("attachment") if s.symbol == "load"]
    assert {s.id for s in loads} == {"L1", "L2"}


def test_attachments_do_not_sit_on_the_links_side_of_a_busy_bar(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    bar = by_id(scene, "bar", Polyline)["A"]
    generator = next(
        s for s in scene.of_kind("attachment") if s.symbol == "generator_ac"
    )
    link_sides = {
        math.copysign(1, link.points[1][1] - link.points[0][1])
        for link in scene.of_kind("branch")
        if isinstance(link, Polyline)
        and on_bar(bar, link.points[0])
        and link.id in ("AB", "CA")
    }

    assert math.copysign(1, generator.position[1] - bar.points[0][1]) not in link_sides


def test_several_attachments_of_a_kind_are_one_symbol_with_a_count():
    attachments = [
        Attachment(f"g{i}", f"G{i}", "generator", "SynchronousMachine", "a")
        for i in range(3)
    ]
    graph = small({"a": 420.0}, attachments=attachments)

    scene = build(graph, Layout({"a": (0, 0)}))

    assert len(scene.of_kind("attachment")) == 1
    assert [t.text for t in scene.of_kind("count")] == ["×3"]  # noqa: RUF001


def test_attachments_can_be_left_out(small_grid, layout):
    scene = build(
        small_grid.subgraph(set(POSITIONS) - {"F"}), layout, attachments=False
    )

    assert scene.of_kind("attachment", "stub", "count") == []


# ======================================================
# Labels, legend, page
# ======================================================


def test_each_bar_is_labelled_beside_its_end_without_touching_it(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)
    bars = by_id(scene, "bar", Polyline)

    labels = {t.id: t for t in scene.of_kind("label") if isinstance(t, Text)}
    assert set(labels) == {"A", "B", "C", "D", "E"}
    for node_id, label in labels.items():
        x0, y0, x1, y1 = label.bbox()
        (bx0, by0), (bx1, by1) = bars[node_id].points
        assert not (x0 < bx1 and bx0 < x1 and y0 < max(by0, by1) and min(by0, by1) < y1)


def test_labels_can_be_switched_off(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout, labels="none")

    assert scene.of_kind("label") == []


def test_the_legend_names_the_new_symbols(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)

    texts = [t.text for t in scene.of_kind("legend") if isinstance(t, Text)]
    assert {"Transformer", "Generator", "Load"} <= set(texts)


def test_everything_stays_on_the_page(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout, title="SLD")

    for primitive in scene.primitives:
        if isinstance(primitive, Polyline):
            for x, y in primitive.points:
                assert -0.5 <= x <= scene.width + 0.5
                assert -0.5 <= y <= scene.height + 0.5
        elif isinstance(primitive, Text):
            x0, y0, x1, y1 = primitive.bbox()
            assert x0 >= -0.5 and y0 >= -0.5
            assert x1 <= scene.width + 0.5 and y1 <= scene.height + 0.5


def test_a_link_does_not_pass_through_a_bar_it_does_not_join():
    """Three bars stacked: A-C must go round B, or it reads as joined to it."""
    graph = small(
        {"a": 420.0, "b": 420.0, "c": 420.0},
        [line("ab", "a", "b"), line("bc", "b", "c"), line("ac", "a", "c")],
    )
    scene = build(graph, Layout({"a": (0, 0), "b": (0, 1), "c": (0, 2)}))

    bar = by_id(scene, "bar", Polyline)["b"]
    (bx0, by), (bx1, _) = sorted(bar.points)
    half = bar.width / 2
    route = by_id(scene, "branch", Polyline)["ac"].points

    for (ax, ay), (cx, cy) in itertools.pairwise(route):
        if ax == cx:  # a vertical run must not cross bar b
            assert not (
                bx0 <= ax <= bx1 and min(ay, cy) < by + half and by - half < max(ay, cy)
            )
        else:  # nor may a horizontal one run along it
            assert not (abs(ay - by) < half and min(ax, cx) < bx1 and bx0 < max(ax, cx))


@pytest.mark.parametrize(
    "bar", [("horizontal", 30.0), ("vertical", 12.0)], ids=["horizontal", "vertical"]
)
def test_a_bar_longer_than_the_layout_still_fits_on_the_page(small_grid, bar):
    """The page is sized to the bars' ends, not only to where the nodes sit."""
    graph = small_grid.subgraph(set(POSITIONS) - {"F"})
    scene = build(graph, Layout(POSITIONS, bars={"A": bar}))

    for x, y in by_id(scene, "bar", Polyline)["A"].points:
        assert 0.0 <= x <= scene.width
        assert 0.0 <= y <= scene.height


def test_a_topology_drawing_is_not_sized_by_bars_it_does_not_draw(small_grid):
    from lazycim.viz.topology import build_topology_scene

    graph = small_grid.subgraph(set(POSITIONS) - {"F"})
    plain = build_topology_scene(graph, Layout(POSITIONS), style=resolve_style(None))
    with_bars = build_topology_scene(
        graph,
        Layout(POSITIONS, bars={"A": ("horizontal", 30.0)}),
        style=resolve_style(None),
    )

    assert with_bars.meta["scale"] == plain.meta["scale"]


def test_the_scene_is_reproducible(small_grid, layout):
    graph = small_grid.subgraph(set(POSITIONS) - {"F"})

    assert build(graph, layout).primitives == build(graph, layout).primitives


def test_bars_that_overlap_are_reported():
    graph = small({"a": 420.0, "b": 420.0}, [line("l", "a", "b")])

    scene = build(graph, Layout({"a": (0, 0), "b": (0.01, 0)}))

    assert scene.meta["bar_overlaps"] >= 1


def test_a_clean_layout_reports_no_overlaps(small_grid, layout):
    scene = build(small_grid.subgraph(set(POSITIONS) - {"F"}), layout)

    assert scene.meta["bar_overlaps"] == 0


# ======================================================
# Overlays
# ======================================================


def test_a_value_colours_a_bar(small_grid, layout):
    values = overlay.values({"A": 0.0, "B": 10.0}, label="Angle")

    scene = build(
        small_grid.subgraph(set(POSITIONS) - {"F"}), layout, overlays=[values]
    )
    bars = by_id(scene, "bar", Polyline)

    assert bars["A"].color == values.color(0.0)
    assert bars["B"].color == values.color(10.0)


def test_a_highlighted_bar_gets_a_halo_along_it(small_grid, layout):
    scene = build(
        small_grid.subgraph(set(POSITIONS) - {"F"}),
        layout,
        overlays=[overlay.highlight("A")],
    )
    halo = by_id(scene, "highlight", Polyline)["A"]
    bar = by_id(scene, "bar", Polyline)["A"]

    assert halo.points == bar.points
    assert halo.width > bar.width
    assert halo.z < bar.z


def test_flow_arrows_sit_on_the_links(small_grid, layout):
    from lazycim.viz.overlay import FlowArrows

    scene = build(
        small_grid.subgraph(set(POSITIONS) - {"F"}),
        layout,
        overlays=[FlowArrows({"T1": 10.0})],
    )
    arrow = by_id(scene, "flow_arrow", SymbolRef)["T1"]
    link = [
        p for p in scene.of_kind("branch") if p.id == "T1" and isinstance(p, Polyline)
    ]

    assert any(
        min(a[0], b[0]) - 1e-6 <= arrow.position[0] <= max(a[0], b[0]) + 1e-6
        and min(a[1], b[1]) - 1e-6 <= arrow.position[1] <= max(a[1], b[1]) + 1e-6
        for h in link
        for a, b in itertools.pairwise(h.points)
    )


# ======================================================
# What it refuses
# ======================================================


def test_a_connectivity_node_graph_is_refused():
    node = GridNode("x", "X", "node", 420.0)
    graph = GridGraph("node", {"x": node}, {}, {})

    with pytest.raises(ValueError, match="bus level"):
        build(graph, Layout({"x": (0, 0)}))


def test_a_layout_with_missing_nodes_is_refused(small_grid):
    with pytest.raises(ValueError, match="no position"):
        build(small_grid, Layout({"A": (0, 0)}))


def test_unused_imports_stay_used():
    assert Marker and PRESETS


# ======================================================
# Callouts and braces
# ======================================================


def test_a_brace_under_a_group_of_bars_spans_their_ends(small_grid, layout):
    scene = build(
        small_grid.subgraph(set(POSITIONS) - {"F"}),
        layout,
        overlays=[overlay.brace("A", "C", label="Area 1")],
    )
    bars = by_id(scene, "bar", Polyline)

    (brace,) = [p for p in scene.of_kind("brace") if isinstance(p, Polyline)]
    xs = [x for x, _ in brace.points]
    assert min(xs) <= min(x for n in "AC" for x, _ in bars[n].points)
    assert max(xs) >= max(x for n in "AC" for x, _ in bars[n].points)
    assert max(y for _, y in brace.points) < bars["A"].points[0][1]


def test_a_callout_beside_a_bar_points_at_a_link(small_grid, layout):
    scene = build(
        small_grid.subgraph(set(POSITIONS) - {"F"}),
        layout,
        overlays=[overlay.callout("TCSC", near="B", to="AB")],
    )

    assert [t.text for t in scene.of_kind("callout")] == ["TCSC"]
    assert len(scene.of_kind("callout_link")) == 1


def test_the_count_of_several_attachments_sits_straight_beyond_the_symbol():
    """Centred on the stub's line, so neighbours' counts do not run into each other."""
    attachments = [
        Attachment(f"g{i}", f"G{i}", "generator", "SynchronousMachine", "a")
        for i in range(3)
    ]
    graph = small({"a": 420.0}, attachments=attachments)

    scene = build(graph, Layout({"a": (0, 0)}))

    (count,) = scene.of_kind("count")
    (symbol,) = scene.of_kind("attachment")
    assert count.position[0] == pytest.approx(symbol.position[0])
    assert (
        count.position[1] < symbol.position[1]
    )  # a stub hangs down; the count is below
