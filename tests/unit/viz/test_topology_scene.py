"""Building a Scene from a graph and a layout."""

from __future__ import annotations

import math

import pytest

from lazycim.viz import overlay
from lazycim.viz.layout import Layout
from lazycim.viz.scene import Colorbar, Marker, Polyline, Region, SymbolRef, Text
from lazycim.viz.style import OKABE_ITO, PRESETS, resolve_style
from lazycim.viz.topology import build_topology_scene

POSITIONS = {
    "A": (0.0, 3.0),
    "B": (4.0, 3.0),
    "C": (2.0, 3.0),
    "D": (2.0, 1.5),
    "E": (2.0, 0.0),
    "F": (6.0, 3.0),
}


@pytest.fixture
def layout():
    return Layout(POSITIONS)


def build(graph, layout, **options):
    options.setdefault("style", "ieee_1col")
    return build_topology_scene(graph, layout, **options)


def by_id(scene, kind, primitive_type=None):
    found = scene.of_kind(kind)
    if primitive_type is not None:
        found = [p for p in found if isinstance(p, primitive_type)]
    return {p.id: p for p in found}


# ======================================================
# The page
# ======================================================


def test_the_page_is_as_wide_as_the_preset(small_grid, layout):
    scene = build(small_grid, layout)

    assert scene.width == pytest.approx(PRESETS["ieee_1col"].width_in * 72)


def test_the_page_height_follows_the_shape_of_the_drawing_within_limits(
    small_grid, layout
):
    scene = build(small_grid, layout)

    assert 0.45 * scene.width <= scene.height <= 1.1 * scene.width


def test_a_fixed_height_is_respected(small_grid, layout):
    scene = build(small_grid, layout, style=PRESETS["ieee_1col"].with_(height_in=2.0))

    assert scene.height == pytest.approx(144.0)


def test_everything_sits_inside_the_page(small_grid, layout):
    scene = build(small_grid, layout, title="Test grid")

    for marker in scene.of_type(Marker):
        assert 0 <= marker.position[0] <= scene.width
        assert 0 <= marker.position[1] <= scene.height
    for text in scene.of_type(Text):
        x0, y0, x1, y1 = text.bbox()
        assert x0 >= -0.5 and y0 >= -0.5
        assert x1 <= scene.width + 0.5 and y1 <= scene.height + 0.5


def test_the_layout_keeps_its_proportions(small_grid, layout):
    scene = build(small_grid, layout)
    nodes = by_id(scene, "node", Marker)

    drawn_dx = nodes["B"].position[0] - nodes["A"].position[0]
    drawn_dy = nodes["A"].position[1] - nodes["E"].position[1]
    assert drawn_dx / drawn_dy == pytest.approx(4.0 / 3.0)


def test_a_layout_with_missing_nodes_is_refused(small_grid):
    with pytest.raises(ValueError, match=r"no position.*\bD\b"):
        build(small_grid, Layout({"A": (0, 0)}))


def test_a_single_node_can_be_drawn():
    from lazycim.viz.graph import GridGraph, GridNode

    graph = GridGraph(
        "topological_node", {"x": GridNode("x", "X", "topological_node", 420)}, {}, {}
    )

    scene = build(graph, Layout({"x": (5, 5)}))

    assert len(scene.of_kind("node")) == 1


def test_building_twice_gives_the_same_scene(small_grid, layout):
    assert build(small_grid, layout).primitives == build(small_grid, layout).primitives


# ======================================================
# Nodes
# ======================================================


def test_every_node_is_a_marker_coloured_by_its_voltage(small_grid, layout):
    scene = build(small_grid, layout)
    nodes = by_id(scene, "node", Marker)
    palette = resolve_style("ieee_1col")

    assert set(nodes) == set(small_grid.nodes)
    assert nodes["A"].face == palette.voltage_style(420).color
    assert nodes["D"].face == palette.voltage_style(132).color
    assert nodes["A"].size == palette.node_size


def test_grayscale_nodes_differ_by_shape(small_grid, layout):
    scene = build(small_grid, layout, grayscale=True)
    nodes = by_id(scene, "node", Marker)

    assert nodes["A"].shape != nodes["D"].shape
    assert nodes["A"].face[1:3] == nodes["A"].face[3:5] == nodes["A"].face[5:7]


# ======================================================
# Branches
# ======================================================


def test_a_line_is_a_polyline_between_its_nodes_in_its_voltage_colour(
    small_grid, layout
):
    scene = build(small_grid, layout)
    line = by_id(scene, "branch", Polyline)["AB"]
    nodes = by_id(scene, "node", Marker)
    style = resolve_style("ieee_1col")

    assert line.points[0] == pytest.approx(nodes["A"].position)
    assert line.points[-1] == pytest.approx(nodes["B"].position)
    assert line.color == style.voltage_style(420).color
    assert line.width == pytest.approx(
        style.line_width * style.voltage_style(420).width_scale
    )
    assert line.dashes is None


def test_higher_voltage_lines_are_heavier(small_grid, layout):
    scene = build(small_grid, layout)
    lines = by_id(scene, "branch", Polyline)

    assert lines["AB"].width > lines["DE"].width


def test_grayscale_lines_use_dash_patterns(small_grid, layout):
    scene = build(small_grid, layout, grayscale=True)
    lines = by_id(scene, "branch", Polyline)

    assert lines["AB"].dashes is None
    assert lines["DE"].dashes is not None
    assert lines["AB"].color[1:3] == lines["AB"].color[3:5] == lines["AB"].color[5:7]


def test_a_transformer_changes_colour_at_its_middle(small_grid, layout):
    scene = build(small_grid, layout)
    halves = [
        p for p in scene.of_kind("branch") if isinstance(p, Polyline) and p.id == "T1"
    ]
    style = resolve_style("ieee_1col")

    assert len(halves) == 2
    assert {h.color for h in halves} == {
        style.voltage_style(420).color,
        style.voltage_style(132).color,
    }
    assert halves[0].points[-1] == pytest.approx(halves[1].points[0])


def test_a_transformer_carries_its_symbol_at_the_middle(small_grid, layout):
    scene = build(small_grid, layout)
    symbol = by_id(scene, "branch_symbol", SymbolRef)["T1"]
    nodes = by_id(scene, "node", Marker)

    assert symbol.symbol == "transformer"
    middle = (
        (nodes["C"].position[0] + nodes["D"].position[0]) / 2,
        (nodes["C"].position[1] + nodes["D"].position[1]) / 2,
    )
    assert symbol.position == pytest.approx(middle)


def test_an_open_switch_has_the_open_symbol_and_a_closed_one_the_closed(
    small_grid, layout
):
    scene = build(small_grid, layout)

    assert by_id(scene, "branch_symbol", SymbolRef)["BF"].symbol == "switch_open"


def test_a_closed_switch_is_drawn_closed():
    from lazycim.viz.graph import GridBranch, GridGraph, GridNode

    nodes = {n: GridNode(n, n, "topological_node", 100.0) for n in "ab"}
    switch = GridBranch("s", "s", "switch", "Breaker", ("a", "b"), 100.0, closed=True)
    graph = GridGraph("topological_node", nodes, {"s": switch}, {})

    scene = build(graph, Layout({"a": (0, 0), "b": (5, 0)}))

    assert by_id(scene, "branch_symbol", SymbolRef)["s"].symbol == "switch_closed"


def test_a_switch_of_unknown_state_is_drawn_closed():
    from lazycim.viz.graph import GridBranch, GridGraph, GridNode

    nodes = {n: GridNode(n, n, "topological_node", 100.0) for n in "ab"}
    switch = GridBranch("s", "s", "switch", "Breaker", ("a", "b"), 100.0)
    graph = GridGraph("topological_node", nodes, {"s": switch}, {})

    scene = build(graph, Layout({"a": (0, 0), "b": (5, 0)}))

    assert by_id(scene, "branch_symbol", SymbolRef)["s"].symbol == "switch_closed"


def test_a_line_carries_no_symbol(small_grid, layout):
    assert "AB" not in by_id(build(small_grid, layout), "branch_symbol")


def test_an_out_of_service_branch_is_faded():
    from lazycim.viz.graph import GridBranch, GridGraph, GridNode

    nodes = {n: GridNode(n, n, "topological_node", 100.0) for n in "ab"}
    line = GridBranch(
        "l", "l", "line", "ACLineSegment", ("a", "b"), 100.0, in_service=False
    )
    graph = GridGraph("topological_node", nodes, {"l": line}, {})

    scene = build(graph, Layout({"a": (0, 0), "b": (5, 0)}))

    assert by_id(scene, "branch", Polyline)["l"].alpha < 1.0


def test_parallel_circuits_are_drawn_side_by_side():
    from lazycim.viz.graph import GridBranch, GridGraph, GridNode

    nodes = {n: GridNode(n, n, "topological_node", 100.0) for n in "ab"}
    branches = {
        k: GridBranch(k, k, "line", "ACLineSegment", ("a", "b"), 100.0)
        for k in ("l1", "l2")
    }
    graph = GridGraph("topological_node", nodes, branches, {})

    scene = build(graph, Layout({"a": (0, 0), "b": (5, 0)}))
    lines = by_id(scene, "branch", Polyline)

    assert lines["l1"].points[0][1] != pytest.approx(lines["l2"].points[0][1])


def test_waypoints_bend_a_branch():
    from lazycim.viz.graph import GridBranch, GridGraph, GridNode

    nodes = {n: GridNode(n, n, "topological_node", 100.0) for n in "ab"}
    line = GridBranch("l", "l", "line", "ACLineSegment", ("a", "b"), 100.0)
    graph = GridGraph("topological_node", nodes, {"l": line}, {})
    layout = Layout({"a": (0, 0), "b": (4, 0)}, waypoints={"l": [(2, 3)]})

    scene = build(graph, layout)

    assert len(by_id(scene, "branch", Polyline)["l"].points) == 3


def test_a_three_winding_transformer_meets_at_a_junction():
    from lazycim.viz.graph import GridBranch, GridGraph, GridNode

    nodes = {
        "a": GridNode("a", "a", "topological_node", 420),
        "b": GridNode("b", "b", "topological_node", 132),
        "c": GridNode("c", "c", "topological_node", 22),
    }
    winding = GridBranch(
        "T", "T", "transformer", "PowerTransformer", ("a", "b", "c"), 420
    )
    graph = GridGraph("topological_node", nodes, {"T": winding}, {})
    layout = Layout({"a": (0, 0), "b": (4, 0), "c": (2, 3), "T": (2, 1)})

    scene = build(graph, layout)

    legs = [p for p in scene.of_kind("branch") if p.id == "T"]
    assert len(legs) == 3
    assert by_id(scene, "branch_symbol", SymbolRef)["T"].symbol == "transformer"


# ======================================================
# Attachments
# ======================================================


def test_each_kind_of_attachment_gets_a_symbol_beside_its_node(small_grid, layout):
    scene = build(small_grid, layout)
    symbols = by_id(scene, "attachment", SymbolRef)
    nodes = by_id(scene, "node", Marker)

    assert {s.symbol for s in symbols.values()} == {"load", "generator"}
    generator = next(s for s in symbols.values() if s.symbol == "generator")
    assert math.dist(generator.position, nodes["A"].position) > nodes["A"].size / 2


def test_an_attachment_is_tied_to_its_node_by_a_stub(small_grid, layout):
    scene = build(small_grid, layout)

    assert len(scene.of_kind("stub")) == len(by_id(scene, "attachment"))


def test_several_attachments_of_a_kind_become_one_symbol_with_a_count():
    from lazycim.viz.graph import Attachment, GridGraph, GridNode

    nodes = {"a": GridNode("a", "A", "topological_node", 100.0)}
    attachments = {
        f"g{i}": Attachment(f"g{i}", f"G{i}", "generator", "SynchronousMachine", "a")
        for i in range(3)
    }
    graph = GridGraph("topological_node", nodes, {}, attachments)

    scene = build(graph, Layout({"a": (0, 0)}))

    assert len(scene.of_kind("attachment")) == 1
    assert [t.text for t in scene.of_kind("count")] == ["×3"]  # noqa: RUF001


def test_attachments_keep_clear_of_the_lines_at_their_node(small_grid, layout):
    scene = build(small_grid, layout)
    nodes = by_id(scene, "node", Marker)
    symbol = next(s for s in scene.of_kind("attachment") if s.symbol == "generator")

    direction = math.atan2(
        symbol.position[1] - nodes["A"].position[1],
        symbol.position[0] - nodes["A"].position[0],
    )
    for branch in small_grid.branches_at("A"):
        other = next(n for n in branch.nodes if n != "A")
        toward = math.atan2(
            nodes[other].position[1] - nodes["A"].position[1],
            nodes[other].position[0] - nodes["A"].position[0],
        )
        gap = abs((direction - toward + math.pi) % (2 * math.pi) - math.pi)
        assert gap > math.radians(30)


# ======================================================
# Labels
# ======================================================


def test_stations_are_labelled_once_by_name(small_grid, layout):
    scene = build(small_grid, layout)

    labels = [t.text for t in scene.of_kind("label")]
    assert sorted(labels) == ["S1", "S2", "S3", "S4"]


def test_a_station_label_sits_by_its_highest_voltage_node(small_grid, layout):
    scene = build(small_grid, layout)
    nodes = by_id(scene, "node", Marker)
    label = next(t for t in scene.of_kind("label") if t.text == "S3")

    assert math.dist(label.position, nodes["C"].position) < math.dist(
        label.position, nodes["D"].position
    )


def test_nodes_mode_labels_every_node(small_grid, layout):
    scene = build(small_grid, layout, labels="nodes")

    assert sorted(t.text for t in scene.of_kind("label")) == [
        "A",
        "B",
        "C",
        "D",
        "E",
        "F",
    ]


def test_labels_can_be_switched_off(small_grid, layout):
    assert build(small_grid, layout, labels="none").of_kind("label") == []


def test_an_unknown_label_mode_lists_the_known_ones(small_grid, layout):
    with pytest.raises(ValueError, match=r"stations.*nodes.*none"):
        build(small_grid, layout, labels="some")


@pytest.mark.parametrize("old", ["auto", "all"])
def test_the_old_label_modes_are_gone(small_grid, layout, old):
    with pytest.raises(ValueError, match="labels"):
        build(small_grid, layout, labels=old)


def test_stations_is_the_default_label_mode(small_grid, layout):
    assert [t.text for t in build(small_grid, layout).of_kind("label")] == [
        t.text for t in build(small_grid, layout, labels="stations").of_kind("label")
    ]


def test_an_unknown_overlap_policy_lists_the_known_ones(small_grid, layout):
    with pytest.raises(ValueError, match=r"drop.*keep"):
        build(small_grid, layout, overlap="hide")


def test_no_two_labels_overlap(small_grid, layout):
    scene = build(small_grid, layout, labels="nodes")
    boxes = [t.bbox() for t in scene.of_kind("label")]

    for i, a in enumerate(boxes):
        for b in boxes[i + 1 :]:
            assert not (a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3])


def test_labels_do_not_cover_markers(small_grid, layout):
    scene = build(small_grid, layout, labels="nodes")

    for label in scene.of_kind("label"):
        x0, y0, x1, y1 = label.bbox()
        for marker in scene.of_type(Marker):
            if marker.kind != "node":
                continue
            mx, my = marker.position
            assert not (x0 < mx < x1 and y0 < my < y1)


def test_the_label_text_size_follows_the_style(small_grid, layout):
    scene = build(small_grid, layout)

    assert {t.size for t in scene.of_kind("label")} == {PRESETS["ieee_1col"].font_size}


def test_labels_that_did_not_fit_are_reported():
    from lazycim.viz.graph import GridGraph, GridNode

    nodes = {
        f"n{i}": GridNode(
            f"n{i}", "A VERY LONG STATION NAME", "topological_node", 100.0
        )
        for i in range(30)
    }
    graph = GridGraph("topological_node", nodes, {}, {})
    positions = {f"n{i}": (i % 6 * 0.1, i // 6 * 0.1) for i in range(30)}

    scene = build(graph, Layout(positions))

    assert scene.meta["dropped_labels"]
    assert len(scene.of_kind("label")) + len(scene.meta["dropped_labels"]) == 30


def test_keeping_overlapping_labels_drops_none():
    from lazycim.viz.graph import GridGraph, GridNode

    nodes = {
        f"n{i}": GridNode(f"n{i}", f"NODE {i}", "topological_node", 100.0)
        for i in range(30)
    }
    graph = GridGraph("topological_node", nodes, {}, {})
    positions = {f"n{i}": (i % 6 * 0.1, i // 6 * 0.1) for i in range(30)}

    scene = build(graph, Layout(positions), overlap="keep")

    assert len(scene.of_kind("label")) == 30
    assert scene.meta["dropped_labels"] == []


def test_the_title_is_drawn_on_top(small_grid, layout):
    scene = build(small_grid, layout, title="Test grid")

    (title,) = scene.of_kind("title")
    assert title.text == "Test grid"
    assert title.position[1] > scene.height / 2


# ======================================================
# Legend
# ======================================================


def test_the_legend_lists_the_voltages_present(small_grid, layout):
    scene = build(small_grid, layout)

    texts = [t.text for t in scene.of_kind("legend") if isinstance(t, Text)]
    assert "420 kV" in texts and "132 kV" in texts


def test_the_legend_lists_the_kinds_of_equipment_present(small_grid, layout):
    scene = build(small_grid, layout)

    texts = [t.text for t in scene.of_kind("legend") if isinstance(t, Text)]
    assert {"Transformer", "Open switch", "Load", "Generator"} <= set(texts)
    assert "Shunt" not in texts


def test_the_legend_can_be_left_out(small_grid, layout):
    assert build(small_grid, layout, legend=False).of_kind("legend") == []


def test_the_legend_stays_inside_the_page(small_grid, layout):
    scene = build(small_grid, layout)

    for item in scene.of_kind("legend"):
        if isinstance(item, Text):
            x0, y0, x1, _ = item.bbox()
            assert x0 >= 0 and y0 >= 0 and x1 <= scene.width


def test_voltages_sharing_a_band_share_a_legend_entry():
    from lazycim.viz.graph import GridGraph, GridNode

    nodes = {
        "a": GridNode("a", "a", "topological_node", 300),
        "b": GridNode("b", "b", "topological_node", 330),
    }
    graph = GridGraph("topological_node", nodes, {}, {})

    scene = build(graph, Layout({"a": (0, 0), "b": (1, 0)}))

    texts = [t.text for t in scene.of_kind("legend") if isinstance(t, Text)]
    assert "330/300 kV" in texts


# ======================================================
# Overlays
# ======================================================


def test_a_value_overlay_colours_nodes_by_value(small_grid, layout):
    values = overlay.values({"A": 0.0, "B": 10.0}, label="Voltage angle")

    scene = build(small_grid, layout, overlays=[values])
    nodes = by_id(scene, "node", Marker)

    assert nodes["A"].face == values.color(0.0)
    assert nodes["B"].face == values.color(10.0)
    assert nodes["C"].face == resolve_style("ieee_1col").voltage_style(420).color


def test_a_value_overlay_colours_branches_by_value(small_grid, layout):
    values = overlay.values({"AB": 0.2, "BC": 0.9}, label="Loading")

    scene = build(small_grid, layout, overlays=[values])
    lines = by_id(scene, "branch", Polyline)

    assert lines["AB"].color == values.color(0.2)
    assert lines["BC"].color == values.color(0.9)


def test_a_value_overlay_adds_a_colour_bar(small_grid, layout):
    values = overlay.values({"AB": 0.2, "BC": 0.9}, label="Loading")

    scene = build(small_grid, layout, overlays=[values])

    (bar,) = scene.of_type(Colorbar)
    assert (bar.vmin, bar.vmax, bar.label) == (0.2, 0.9, "Loading")
    assert bar.position[0] >= 0 and bar.position[0] + bar.width <= scene.width


def test_a_value_overlay_in_grayscale_uses_shades(small_grid, layout):
    values = overlay.values({"AB": 0.2, "BC": 0.9})

    scene = build(small_grid, layout, overlays=[values], grayscale=True)

    colour = by_id(scene, "branch", Polyline)["AB"].color
    assert colour[1:3] == colour[3:5] == colour[5:7]
    assert scene.of_type(Colorbar)[0].grayscale is True


def test_a_node_only_overlay_leaves_branches_alone(small_grid, layout):
    values = overlay.values({"A": 1.0, "AB": 5.0}, target="node")

    scene = build(small_grid, layout, overlays=[values])

    assert (
        by_id(scene, "branch", Polyline)["AB"].color
        == resolve_style("ieee_1col").voltage_style(420).color
    )


def test_values_for_ids_the_drawing_lacks_are_ignored(small_grid, layout):
    values = overlay.values({"A": 1.0, "elsewhere": 2.0})

    scene = build(small_grid, layout, overlays=[values])

    assert len(scene.of_kind("node")) == 6


def test_highlighting_a_branch_puts_a_halo_under_it(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.highlight("AB")])
    halo = by_id(scene, "highlight", Polyline)["AB"]
    line = by_id(scene, "branch", Polyline)["AB"]

    assert halo.z < line.z
    assert halo.width > line.width
    assert halo.points == line.points


def test_highlighting_a_node_puts_a_halo_behind_it(small_grid, layout):
    scene = build(
        small_grid, layout, overlays=[overlay.highlight("C", color="#ff00ff")]
    )
    halo = by_id(scene, "highlight", Marker)["C"]
    node = by_id(scene, "node", Marker)["C"]

    assert halo.position == node.position
    assert halo.size > node.size
    assert halo.face == "#ff00ff"
    assert halo.z < node.z


def test_highlighting_an_attachment_highlights_its_node(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.highlight("G1")])

    assert "A" in by_id(scene, "highlight", Marker)


def test_an_annotation_is_a_boxed_note_by_its_element(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.annotate("D", "N-1")])

    (note,) = scene.of_kind("annotation")
    assert note.text == "N-1"
    assert note.boxed is True


def test_an_annotation_on_a_branch_sits_by_its_middle(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.annotate("AB", "overload")])
    nodes = by_id(scene, "node", Marker)

    (note,) = scene.of_kind("annotation")
    middle = (
        (nodes["A"].position[0] + nodes["B"].position[0]) / 2,
        (nodes["A"].position[1] + nodes["B"].position[1]) / 2,
    )
    assert math.dist(note.position, middle) < 40


def test_a_region_outlines_its_nodes_and_names_them(small_grid, layout):
    scene = build(
        small_grid, layout, overlays=[overlay.region("D", "E", label="Feeder")]
    )
    nodes = by_id(scene, "node", Marker)

    (region,) = scene.of_type(Region)
    (label,) = scene.of_kind("region_label")
    assert label.text == "Feeder"
    xs = [p[0] for p in region.points]
    ys = [p[1] for p in region.points]
    for node_id in "DE":
        x, y = nodes[node_id].position
        assert min(xs) < x < max(xs) and min(ys) < y < max(ys)


def test_a_fault_mark_sits_on_its_element(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.mark("BC", "fault")])
    nodes = by_id(scene, "node", Marker)

    (symbol,) = scene.of_kind("mark")
    assert symbol.symbol == "fault"
    middle = (
        (nodes["B"].position[0] + nodes["C"].position[0]) / 2,
        (nodes["B"].position[1] + nodes["C"].position[1]) / 2,
    )
    assert symbol.position == pytest.approx(middle)


def test_a_fault_is_vermillion_in_colour_and_black_in_grayscale(small_grid, layout):
    coloured = build(small_grid, layout, overlays=[overlay.mark("BC", "fault")])
    gray = build(
        small_grid, layout, overlays=[overlay.mark("BC", "fault")], grayscale=True
    )

    assert coloured.of_kind("mark")[0].color == OKABE_ITO["vermillion"]
    assert gray.of_kind("mark")[0].color == "#000000"


def test_an_outage_mark_uses_the_outage_symbol(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.mark("D", "outage")])

    assert scene.of_kind("mark")[0].symbol == "outage"


def test_an_unrecognised_overlay_is_refused(small_grid, layout):
    with pytest.raises(TypeError, match="overlay"):
        build(small_grid, layout, overlays=["red"])


# ======================================================
# Attachments on and off
# ======================================================


def crowded_graph(n: int):
    from lazycim.viz.graph import Attachment, GridGraph, GridNode

    nodes = {
        f"n{i}": GridNode(f"n{i}", f"N{i}", "topological_node", 100.0) for i in range(n)
    }
    attachments = {
        f"g{i}": Attachment(
            f"g{i}", f"G{i}", "generator", "SynchronousMachine", f"n{i}"
        )
        for i in range(n)
    }
    positions = {f"n{i}": (i % 8, i // 8) for i in range(n)}
    return GridGraph("topological_node", nodes, {}, attachments), Layout(positions)


def test_attachments_can_be_left_out(small_grid, layout):
    scene = build(small_grid, layout, attachments=False)

    assert scene.of_kind("attachment", "stub", "count") == []
    texts = [t.text for t in scene.of_kind("legend") if isinstance(t, Text)]
    assert "Load" not in texts and "Generator" not in texts


def test_a_small_grid_shows_its_attachments_by_default(small_grid, layout):
    assert build(small_grid, layout).of_kind("attachment")


def test_a_crowded_narrow_figure_hides_attachments_by_default():
    graph, layout = crowded_graph(40)

    assert build(graph, layout).of_kind("attachment") == []


def test_the_same_grid_in_a_wide_figure_shows_them():
    graph, layout = crowded_graph(40)

    assert build(graph, layout, style="ieee_2col").of_kind("attachment")


def test_hiding_by_default_can_be_overridden():
    graph, layout = crowded_graph(40)

    assert build(graph, layout, attachments=True).of_kind("attachment")


# ======================================================
# Corners
# ======================================================


def three_winding():
    from lazycim.viz.graph import Attachment, GridBranch, GridGraph, GridNode

    nodes = {
        "a": GridNode("a", "a", "topological_node", 420),
        "b": GridNode("b", "b", "topological_node", 132),
        "c": GridNode("c", "c", "topological_node", 22),
    }
    winding = GridBranch(
        "T", "T", "transformer", "PowerTransformer", ("a", "b", "c"), 420
    )
    load = Attachment("L", "L", "load", "ConformLoad", "c")
    return GridGraph("topological_node", nodes, {"T": winding}, {"L": load})


def test_a_junction_without_a_position_goes_to_the_middle_of_its_windings():
    scene = build(three_winding(), Layout({"a": (0, 0), "b": (6, 0), "c": (3, 6)}))
    junction = by_id(scene, "branch_symbol", SymbolRef)["T"].position
    nodes = by_id(scene, "node", Marker)

    assert junction[0] == pytest.approx(sum(n.position[0] for n in nodes.values()) / 3)
    assert junction[1] == pytest.approx(sum(n.position[1] for n in nodes.values()) / 3)


def test_an_attachment_on_a_winding_node_keeps_clear_of_the_junction_leg():
    layout = Layout({"a": (0, 0), "b": (6, 0), "c": (3, 6), "T": (3, 2)})

    scene = build(three_winding(), layout)

    assert len(scene.of_kind("attachment")) == 1


def test_annotating_a_three_winding_transformer_finds_its_junction():
    layout = Layout({"a": (0, 0), "b": (6, 0), "c": (3, 6), "T": (3, 2)})

    scene = build(three_winding(), layout, overlays=[overlay.annotate("T", "tap 3")])

    assert [t.text for t in scene.of_kind("annotation")] == ["tap 3"]


def test_highlighting_a_three_winding_transformer_covers_all_its_legs():
    layout = Layout({"a": (0, 0), "b": (6, 0), "c": (3, 6), "T": (3, 2)})

    scene = build(three_winding(), layout, overlays=[overlay.highlight("T")])

    assert len([p for p in scene.of_kind("highlight") if isinstance(p, Polyline)]) == 3


def test_overlays_for_things_that_are_not_drawn_are_ignored(small_grid, layout):
    scene = build(
        small_grid,
        layout,
        overlays=[
            overlay.highlight("elsewhere"),
            overlay.annotate("elsewhere", "?"),
            overlay.mark("elsewhere", "fault"),
            overlay.region("elsewhere", label="Nowhere"),
        ],
    )

    assert scene.of_kind("highlight", "annotation", "mark", "region_label") == []
    assert scene.of_type(Region) == []


def test_a_region_around_a_single_node_is_still_an_outline(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.region("E", label="One")])

    (region,) = scene.of_type(Region)
    assert len(region.points) >= 4


def test_a_region_can_be_given_by_a_branch(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.region("DE", label="Feeder")])

    assert len(scene.of_type(Region)) == 1


def test_a_region_label_that_would_leave_the_page_goes_below_the_region(
    small_grid, layout
):
    scene = build(
        small_grid, layout, overlays=[overlay.region("A", "B", "C", label="Top")]
    )
    (label,) = scene.of_kind("region_label")
    (region,) = scene.of_type(Region)

    assert label.bbox()[3] <= scene.height
    if label.va == "top":
        assert label.position[1] < min(y for _, y in region.points)


def test_a_branch_too_short_for_a_symbol_has_none():
    from lazycim.viz.graph import GridBranch, GridGraph, GridNode

    nodes = {n: GridNode(n, n, "topological_node", 100.0) for n in "ab"}
    switch = GridBranch("s", "s", "switch", "Breaker", ("a", "b"), 100.0, closed=True)
    graph = GridGraph("topological_node", nodes, {"s": switch}, {})
    layout = Layout({"a": (0, 0), "b": (0.001, 0)})

    scene = build(graph, layout)

    assert by_id(scene, "branch_symbol") == {}


def test_the_legend_names_a_series_compensator():
    from lazycim.viz.graph import GridBranch, GridGraph, GridNode

    nodes = {n: GridNode(n, n, "topological_node", 420.0) for n in "ab"}
    branch = GridBranch(
        "c", "c", "series_compensator", "SeriesCompensator", ("a", "b"), 420.0
    )
    graph = GridGraph("topological_node", nodes, {"c": branch}, {})

    scene = build(graph, Layout({"a": (0, 0), "b": (5, 0)}))

    texts = [t.text for t in scene.of_kind("legend") if isinstance(t, Text)]
    assert "Series compensator" in texts
    assert by_id(scene, "branch_symbol", SymbolRef)["c"].symbol == "series_compensator"


# ======================================================
# Bent lines and arrows
# ======================================================


def test_a_symbol_on_a_bent_line_sits_halfway_along_its_length():
    """Segments of 1 and 9 units: the middle is 5 units along, on the long one."""
    from lazycim.viz.graph import GridBranch, GridGraph, GridNode

    nodes = {n: GridNode(n, n, "topological_node", 100.0) for n in "ab"}
    switch = GridBranch("s", "s", "switch", "Breaker", ("a", "b"), 100.0, closed=True)
    graph = GridGraph("topological_node", nodes, {"s": switch}, {})
    layout = Layout({"a": (0, 0), "b": (10, 0)}, waypoints={"s": [(1, 0)]})

    scene = build(graph, layout)
    marks = by_id(scene, "node", Marker)
    symbol = by_id(scene, "branch_symbol", SymbolRef)["s"]

    middle = (marks["a"].position[0] + marks["b"].position[0]) / 2
    assert symbol.position[0] == pytest.approx(middle)


def test_a_flow_arrow_sits_on_its_branch_pointing_the_way_the_power_goes(
    small_grid, layout
):
    from lazycim.viz.overlay import FlowArrows

    scene = build(small_grid, layout, overlays=[FlowArrows({"AB": 5.0, "BC": -3.0})])
    arrows = by_id(scene, "flow_arrow", SymbolRef)
    nodes = by_id(scene, "node", Marker)

    assert set(arrows) == {"AB", "BC"}
    assert arrows["AB"].symbol == "arrow"
    # A is left of B, so power from A to B points right (0 degrees); B to C is
    # leftward (C is left of B), and BC's negative flow means C to B: rightward.
    assert arrows["AB"].rotation % 360 == pytest.approx(0.0)
    assert arrows["BC"].rotation % 360 == pytest.approx(0.0)
    assert nodes["A"].position[0] < arrows["AB"].position[0] < nodes["B"].position[0]


def test_a_flow_of_zero_gets_no_arrow(small_grid, layout):
    from lazycim.viz.overlay import FlowArrows

    scene = build(small_grid, layout, overlays=[FlowArrows({"AB": 0.0})])

    assert scene.of_kind("flow_arrow") == []


def test_flow_on_a_transformer_keeps_clear_of_its_symbol(small_grid, layout):
    from lazycim.viz.overlay import FlowArrows

    scene = build(small_grid, layout, overlays=[FlowArrows({"T1": 5.0})])
    arrow = by_id(scene, "flow_arrow", SymbolRef)["T1"]
    symbol = by_id(scene, "branch_symbol", SymbolRef)["T1"]

    assert math.dist(arrow.position, symbol.position) > 1.0


def test_the_legend_names_the_arrows(small_grid, layout):
    from lazycim.viz.overlay import FlowArrows

    scene = build(small_grid, layout, overlays=[FlowArrows({"AB": 5.0})])

    texts = [t.text for t in scene.of_kind("legend") if isinstance(t, Text)]
    assert "Power flow" in texts


def test_the_values_shown_are_kept_in_the_scene_for_hovering(small_grid, layout):
    first = overlay.values({"A": 1.5, "AB": 0.4}, label="Quantity")
    second = overlay.values({"A": 7.0}, label="Other")

    scene = build(small_grid, layout, overlays=[first, second])

    assert scene.meta["values"] == {
        "A": {"Quantity": 1.5, "Other": 7.0},
        "AB": {"Quantity": 0.4},
    }


def test_a_scene_without_value_overlays_has_no_values(small_grid, layout):
    assert build(small_grid, layout).meta["values"] == {}


def test_an_outline_wraps_every_node_without_any_external_data(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.outline(label="Grid")])

    (region,) = scene.of_type(Region)
    xs = [p[0] for p in region.points]
    ys = [p[1] for p in region.points]
    for marker in scene.of_type(Marker):
        if marker.kind != "node":
            continue
        x, y = marker.position
        assert min(xs) < x < max(xs) and min(ys) < y < max(ys)
    assert [t.text for t in scene.of_kind("region_label")] == ["Grid"]


def test_an_outline_is_quieter_than_a_region(small_grid, layout):
    outlined = build(small_grid, layout, overlays=[overlay.outline()])
    grouped = build(small_grid, layout, overlays=[overlay.region("D", "E")])

    assert outlined.of_type(Region)[0].alpha < grouped.of_type(Region)[0].alpha


def test_a_wider_margin_gives_a_bigger_outline(small_grid, layout):
    def width(margin):
        (region,) = build(
            small_grid, layout, overlays=[overlay.outline(margin=margin)]
        ).of_type(Region)
        xs = [p[0] for p in region.points]
        return max(xs) - min(xs)

    assert width(30.0) > width(10.0) + 30.0


# ======================================================
# Callouts and braces
# ======================================================


def test_a_callout_is_a_boxed_note_beside_what_it_names(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.callout("PSS off", near="D")])
    nodes = by_id(scene, "node", Marker)

    (note,) = scene.of_kind("callout")
    assert (note.text, note.boxed) == ("PSS off", True)
    assert math.dist(note.position, nodes["D"].position) < 60
    assert scene.of_kind("callout_link") == []


def test_a_callout_can_point_at_another_element_with_a_dotted_arrow(small_grid, layout):
    scene = build(
        small_grid, layout, overlays=[overlay.callout("P-POD", near="D", to="AB")]
    )
    nodes = by_id(scene, "node", Marker)

    (link,) = scene.of_kind("callout_link")
    (head,) = scene.of_kind("callout_arrow")
    assert link.dashes is not None
    middle = (
        (nodes["A"].position[0] + nodes["B"].position[0]) / 2,
        (nodes["A"].position[1] + nodes["B"].position[1]) / 2,
    )
    assert math.dist(link.points[-1], middle) < 1e-6
    assert head.symbol == "arrow"
    assert math.dist(head.position, link.points[-1]) < head.size


def test_the_dotted_link_starts_on_the_edge_of_the_box(small_grid, layout):
    scene = build(
        small_grid, layout, overlays=[overlay.callout("P-POD", near="D", to="AB")]
    )

    (note,) = scene.of_kind("callout")
    (link,) = scene.of_kind("callout_link")
    x0, y0, x1, y1 = note.bbox()
    sx, sy = link.points[0]
    assert x0 - 1e-6 <= sx <= x1 + 1e-6 and y0 - 1e-6 <= sy <= y1 + 1e-6


def test_a_callout_without_an_arrowhead_has_none(small_grid, layout):
    scene = build(
        small_grid,
        layout,
        overlays=[overlay.callout("P-POD", near="D", to="AB", arrow=False)],
    )

    assert scene.of_kind("callout_link")
    assert scene.of_kind("callout_arrow") == []


def test_a_callout_about_something_not_drawn_is_dropped(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.callout("X", near="nowhere")])

    assert scene.of_kind("callout") == []


def test_a_callout_that_points_at_nothing_drawn_still_shows_its_box(small_grid, layout):
    scene = build(
        small_grid, layout, overlays=[overlay.callout("X", near="D", to="nowhere")]
    )

    assert len(scene.of_kind("callout")) == 1
    assert scene.of_kind("callout_link") == []


def test_a_brace_spans_a_group_below_it_and_is_named(small_grid, layout):
    scene = build(
        small_grid, layout, overlays=[overlay.brace("D", "E", label="Feeder")]
    )
    nodes = by_id(scene, "node", Marker)

    (brace,) = [p for p in scene.of_kind("brace") if isinstance(p, Polyline)]
    (label,) = scene.of_kind("brace_label")
    xs = [x for x, _ in brace.points]
    low = min(nodes["D"].position[1], nodes["E"].position[1])
    assert min(xs) <= min(nodes[n].position[0] for n in "DE")
    assert max(xs) >= max(nodes[n].position[0] for n in "DE")
    assert max(y for _, y in brace.points) < low
    assert label.text == "Feeder"
    assert label.position[1] < min(y for _, y in brace.points) + 1e-6


def test_a_brace_above_a_group_sits_over_it(small_grid, layout):
    scene = build(
        small_grid,
        layout,
        overlays=[overlay.brace("A", "B", label="Top", side="above")],
    )
    nodes = by_id(scene, "node", Marker)

    (brace,) = [p for p in scene.of_kind("brace") if isinstance(p, Polyline)]
    assert min(y for _, y in brace.points) > nodes["A"].position[1]


def test_a_brace_of_things_not_drawn_is_dropped(small_grid, layout):
    scene = build(small_grid, layout, overlays=[overlay.brace("nowhere")])

    assert scene.of_kind("brace", "brace_label") == []


@pytest.mark.parametrize(
    ("side", "axis", "sign"),
    [("above", 1, 1), ("below", 1, -1), ("left", 0, -1), ("right", 0, 1)],
)
def test_a_callout_sits_on_the_side_asked_for(small_grid, layout, side, axis, sign):
    scene = build(
        small_grid, layout, overlays=[overlay.callout("X", near="D", side=side)]
    )
    nodes = by_id(scene, "node", Marker)

    (note,) = scene.of_kind("callout")
    assert sign * (note.position[axis] - nodes["D"].position[axis]) > 0
