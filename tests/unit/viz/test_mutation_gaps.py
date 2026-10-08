"""Behaviour the first mutation run found nothing pinning.

Each test here exists because changing the code it covers left the suite green.
Messages and tuning constants are left alone; what is here is logic.
"""

from __future__ import annotations

import math

import pytest

from lazycim.viz import draw_topology, overlay, select
from lazycim.viz.declutter import (
    LabelRequest,
    _crosses,
    _overlap,
    _padded,
    place_labels,
)
from lazycim.viz.figure import Figure
from lazycim.viz.graph import GridBranch, GridGraph, GridNode
from lazycim.viz.layout import Layout
from lazycim.viz.layout.auto import auto_layout
from lazycim.viz.scene import Text
from lazycim.viz.topology import _along, _hull, _unit, build_topology_scene

BOX = (10.0, 10.0, 20.0, 20.0)

# ======================================================
# Segments against boxes
# ======================================================


@pytest.mark.parametrize(
    ("segment", "hits"),
    [
        (((0.0, 15.0), (30.0, 15.0)), True),  # straight through, left to right
        (((30.0, 15.0), (0.0, 15.0)), True),  # and back
        (((15.0, 0.0), (15.0, 30.0)), True),  # straight up through
        (((15.0, 30.0), (15.0, 0.0)), True),
        (((0.0, 0.0), (30.0, 30.0)), True),  # diagonal
        (((12.0, 12.0), (18.0, 18.0)), True),  # wholly inside
        (((0.0, 15.0), (5.0, 15.0)), False),  # stops short
        (((25.0, 15.0), (40.0, 15.0)), False),  # starts beyond
        (((0.0, 5.0), (30.0, 5.0)), False),  # runs below
        (((0.0, 25.0), (30.0, 25.0)), False),  # runs above
        (((5.0, 0.0), (5.0, 30.0)), False),  # runs left
        (((25.0, 0.0), (25.0, 30.0)), False),  # runs right
        (((0.0, 0.0), (30.0, 5.0)), False),  # diagonal that misses
        (((0.0, 40.0), (40.0, 0.0)), True),  # diagonal through the middle
    ],
)
def test_a_segment_is_known_to_cross_a_box_or_miss_it(segment, hits):
    assert _crosses(BOX, segment) is hits


def test_overlap_is_the_area_two_boxes_share():
    assert _overlap((0, 0, 10, 10), (5, 5, 15, 15)) == 25.0
    assert _overlap((0, 0, 10, 10), (10, 0, 20, 10)) == 0.0  # touching is not overlap
    assert _overlap((0, 0, 10, 10), (0, 20, 10, 30)) == 0.0  # same columns, apart
    assert _overlap((0, 0, 10, 10), (20, 0, 30, 10)) == 0.0  # same rows, apart
    assert _overlap((0, 0, 10, 10), (2, 3, 4, 8)) == 10.0  # one inside the other


def test_overlap_needs_both_directions_to_overlap():
    assert _overlap((0, 0, 10, 10), (5, 20, 15, 30)) == 0.0
    assert _overlap((0, 0, 10, 10), (20, 5, 30, 15)) == 0.0


def test_padding_grows_a_box_on_every_side():
    x0, y0, x1, y1 = _padded((10.0, 20.0, 30.0, 40.0))

    assert x0 < 10.0 and y0 < 20.0 and x1 > 30.0 and y1 > 40.0
    grown = [10.0 - x0, x1 - 30.0, 20.0 - y0, y1 - 40.0]
    assert grown == pytest.approx([grown[0]] * 4)


# ======================================================
# Placing labels
# ======================================================

BOUNDS = (0.0, 0.0, 200.0, 120.0)


def test_a_diagonal_spot_is_the_same_distance_out_as_a_straight_one():
    request = LabelRequest("a", "AB", (100.0, 60.0), 3.0, 10.0, directions=((1, 1),))

    (text,) = place_labels([request], [], [], BOUNDS).texts

    distance = 3.0 + 1.5  # clearance, plus one gap on the nearest ring
    width, height = 12.0, 12.0
    assert text.position == pytest.approx(
        (
            100.0 + distance / math.sqrt(2) + width / 2,
            60.0 + distance / math.sqrt(2) + height / 2,
        )
    )


def test_a_note_is_placed_before_a_more_important_label():
    note = LabelRequest(
        "note", "N", (100.0, 60.0), 3.0, 7.0, kind="annotation", priority=0.0
    )
    label = LabelRequest("label", "L", (100.0, 60.0), 3.0, 7.0, priority=99.0)

    result = place_labels([label, note], [], [], BOUNDS)

    assert [t.id for t in result.texts] == ["note", "label"]


def test_labels_of_equal_importance_are_placed_in_id_order():
    requests = [
        LabelRequest(key, "X", (40.0 * i + 20, 60.0), 3.0, 7.0)
        for i, key in enumerate("cab")
    ]

    result = place_labels(requests, [], [], BOUNDS)

    assert [t.id for t in result.texts] == ["a", "b", "c"]


def test_a_dropped_label_is_reported_by_its_id():
    wall = [(0.0, 0.0, 200.0, 120.0)]
    request = LabelRequest("lost", "X", (100.0, 60.0), 3.0, 7.0)

    result = place_labels([request], wall, [], BOUNDS)

    assert result.dropped == ["lost"]
    assert result.texts == []


def test_a_plain_label_with_no_room_is_not_given_the_notes_second_chance():
    wall = [(75.0, 35.0, 125.0, 85.0)]
    plain = LabelRequest("plain", "N-1", (100.0, 60.0), 3.0, 7.0)
    note = LabelRequest("note", "N-1", (100.0, 60.0), 3.0, 7.0, kind="annotation")

    assert place_labels([plain], wall, [], BOUNDS).dropped == ["plain"]
    assert place_labels([note], wall, [], BOUNDS).dropped == []


def test_a_label_that_only_touches_a_marker_is_still_free():
    """Boxes overlapping by nothing at all leave room."""
    request = LabelRequest("a", "X", (100.0, 60.0), 3.0, 7.0)
    result = place_labels([request], [], [], BOUNDS)
    (text,) = result.texts
    _, y0, x1, y1 = text.bbox()
    snug = [(x1 + 0.8, y0, x1 + 30.0, y1)]  # begins exactly at the padded edge

    again = place_labels([request], snug, [], BOUNDS)

    assert again.texts[0].position == text.position


def test_a_label_nearer_to_the_edge_than_its_padding_is_out_of_bounds():
    request = LabelRequest("a", "X", (100.0, 60.0), 3.0, 7.0, directions=((1, 0),))
    (text,) = place_labels([request], [], [], BOUNDS).texts
    tight = (0.0, 0.0, text.bbox()[2] + 0.5, 120.0)  # less than the padding of room

    result = place_labels([request], [], [], tight)

    assert result.texts == [] or result.texts[0].position != text.position


def test_the_leader_of_a_pushed_out_label_runs_from_the_node_to_the_label():
    wall = [(80.0, 52.0, 140.0, 68.0)]  # forces the label a ring or two out
    request = LabelRequest("a", "STATION", (100.0, 60.0), 4.0, 7.0, kind="annotation")

    result = place_labels([request], wall, [], BOUNDS)

    (leader,) = result.leaders
    (text,) = result.texts
    start, end = leader.points
    assert math.dist(start, (100.0, 60.0)) == pytest.approx(
        4.0
    )  # leaves the clearance circle
    x0, y0, x1, y1 = text.bbox()
    assert x0 - 1e-9 <= end[0] <= x1 + 1e-9 and y0 - 1e-9 <= end[1] <= y1 + 1e-9
    assert (leader.id, leader.kind, leader.z, leader.width) == ("a", "leader", 2.0, 0.4)
    assert leader.color == "#666666"
    # the leader heads toward the label: from the node, the label is in that direction
    heading = math.atan2(end[1] - 60.0, end[0] - 100.0)
    assert math.atan2(start[1] - 60.0, start[0] - 100.0) == pytest.approx(heading)


def test_the_text_of_a_label_is_carried_with_its_style():
    request = LabelRequest(
        "a", "ASKER", (100.0, 60.0), 3.0, 8.0, color="#112233", bold=True, boxed=True
    )

    (text,) = place_labels([request], [], [], BOUNDS).texts

    assert isinstance(text, Text)
    assert (text.bold, text.boxed, text.color, text.size) == (
        True,
        True,
        "#112233",
        8.0,
    )


# ======================================================
# draw_topology hands its arguments on
# ======================================================


def test_the_seed_reaches_the_automatic_layout(small_grid):
    graph = small_grid.without_switches()

    drawn = draw_topology(small_grid, seed=5).layout

    assert drawn.positions == auto_layout(graph, "auto", seed=5).positions


def test_the_root_reaches_a_radial_layout(small_grid):
    figure = draw_topology(small_grid, layout_method="radial", root="s3")

    assert figure.layout["C"] == (0.0, 0.0)


def test_the_layout_method_reaches_a_given_layout_for_its_missing_islands(small_grid):
    islands = GridGraph(
        "topological_node",
        {n: GridNode(n, n, "topological_node", 100.0) for n in "abxy"},
        {
            "ab": GridBranch("ab", "ab", "line", "ACLineSegment", ("a", "b")),
            "xy": GridBranch("xy", "xy", "line", "ACLineSegment", ("x", "y")),
        },
        {},
    )
    given = Layout({"a": (0, 0), "b": (2, 0)})

    radial = draw_topology(islands, layout=given, layout_method="layered").layout

    assert radial["a"] == (0.0, 0.0)
    assert min(radial["x"][0], radial["y"][0]) > 2.0


def test_the_legend_switch_reaches_the_scene(small_grid):
    assert draw_topology(small_grid, legend=False).scene.of_kind("legend") == []
    assert draw_topology(small_grid).scene.of_kind("legend")


def test_the_attachments_switch_reaches_the_scene(small_grid):
    assert (
        draw_topology(small_grid, attachments=False).scene.of_kind("attachment") == []
    )
    assert draw_topology(small_grid).scene.of_kind("attachment")


def test_the_error_for_the_wrong_kind_of_source_names_what_was_given():
    with pytest.raises(TypeError, match="str"):
        draw_topology("grid.xml")


# ======================================================
# Overlay values
# ======================================================


def test_a_value_range_may_be_a_single_point():
    result = overlay.values({"A": 1.0}, vmin=2.0, vmax=2.0)

    assert result.limits() == (1.5, 2.5)


def test_values_after_a_missing_one_are_kept():
    assert overlay.values({"A": None, "B": 2.0, "C": 3.0}).data == {"B": 2.0, "C": 3.0}
    assert overlay.values({"A": "nan", "B": 2.0}).data == {"B": 2.0}


def test_the_default_label_is_empty():
    assert overlay.values({"A": 1.0}).label == ""


def test_a_constant_range_is_widened_by_half_a_unit_each_way():
    assert overlay.values({"A": 5.0}).limits() == (4.5, 5.5)


def test_the_lightest_gray_is_d9():
    result = overlay.values({"A": 0.0, "B": 1.0})

    assert result.color(0.0, grayscale=True) == "#d9d9d9"
    assert result.color(1.0, grayscale=True) == "#0d0d0d"


# ======================================================
# Selection edges
# ======================================================


def test_a_voltage_range_includes_its_ends(small_grid):
    assert select.voltage(min_kv=420.0).nodes(small_grid) >= {"A", "B", "C"}
    assert select.voltage(max_kv=132.0).nodes(small_grid) == {"D", "E"}
    assert select.voltage(min_kv=132.0, max_kv=132.0).nodes(small_grid) == {"D", "E"}


def test_an_object_with_only_an_mrid_is_identified_by_it(small_grid):
    thing = type("Thing", (), {"mRID": "s4"})()

    assert select.containers(thing).nodes(small_grid) == {"E"}


def test_a_connection_can_pass_through_several_nodes():
    nodes = {n: GridNode(n, n, "topological_node") for n in "abcd"}
    chain = {
        f"{x}{y}": GridBranch(f"{x}{y}", "", "line", "ACLineSegment", (x, y))
        for x, y in ("ab", "bc", "cd")
    }
    graph = GridGraph("topological_node", nodes, chain, {})

    assert select.from_objects("a", "d").nodes(graph) == {"a", "b", "c", "d"}


def test_three_pieces_two_joinable_and_one_stranded():
    nodes = {n: GridNode(n, n, "topological_node") for n in "abcxyz"}
    branches = {
        "ab": GridBranch("ab", "", "line", "ACLineSegment", ("a", "b")),
        "bc": GridBranch("bc", "", "line", "ACLineSegment", ("b", "c")),
        "xy": GridBranch("xy", "", "line", "ACLineSegment", ("x", "y")),
    }
    graph = GridGraph("topological_node", nodes, branches, {})

    assert select.from_objects("a", "c", "z").nodes(graph) == {"a", "b", "c", "z"}


def test_a_cycle_does_not_send_the_search_round_in_circles():
    nodes = {n: GridNode(n, n, "topological_node") for n in "abcd"}
    ring = {
        f"{x}{y}": GridBranch(f"{x}{y}", "", "line", "ACLineSegment", (x, y))
        for x, y in ("ab", "bc", "cd", "da")
    }
    graph = GridGraph("topological_node", nodes, ring, {})

    assert select.from_objects("a", "c").nodes(graph) in (
        {"a", "b", "c"},
        {"a", "c", "d"},
    )


# ======================================================
# The graph and its conversions
# ======================================================


def test_selecting_keeps_the_level_and_the_attributes_networkx_sees(small_grid):
    sub = small_grid.subgraph({"A", "B", "C"})
    assert sub.level == "topological_node"
    assert small_grid.without_switches().level == "topological_node"

    nx_graph = small_grid.to_networkx()

    assert nx_graph.nodes["A"]["level"] == "topological_node"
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
        "topological_node",
        {n: GridNode(n, n, "topological_node", 100.0) for n in "ABC"},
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
    nodes = {n: GridNode(n, n, "topological_node") for n in "abcd"}
    branches = {
        f"{x}{y}": GridBranch(f"{x}{y}", "", "line", "ACLineSegment", (x, y))
        for x, y in ("ab", "bc", "cd")
    }
    from lazycim.viz.graph import Attachment

    load = Attachment("l", "l", "load", "ConformLoad", "c")
    graph = GridGraph("topological_node", nodes, branches, {"l": load})

    kept = graph.subgraph({"a", "d"}, lift_attachments=True)

    assert kept.attachments["l"].node == "d"  # c is one hop from d, two from a


# ======================================================
# Figure and scene details
# ======================================================


def test_a_saved_png_is_opaque_unless_asked_otherwise(small_grid, tmp_path):
    import matplotlib.image as mpimg

    figure = draw_topology(small_grid)

    opaque = mpimg.imread(figure.save(tmp_path / "opaque.png"))
    clear = mpimg.imread(figure.save(tmp_path / "clear.png", transparent=True))

    assert opaque[0, 0, 3] == 1.0
    assert clear[0, 0, 3] == 0.0


def test_the_notebook_picture_is_150_dots_per_inch(small_grid):
    figure: Figure = draw_topology(small_grid)

    data = figure._repr_png_()

    width = int.from_bytes(data[16:20], "big")
    assert width == pytest.approx(figure.scene.width / 72 * 150, abs=2)


def test_bold_text_is_wider_in_its_box():
    plain = Text((50.0, 20.0), "ABCD", 8.0)
    bold = Text((50.0, 20.0), "ABCD", 8.0, bold=True)

    assert bold.bbox()[2] - bold.bbox()[0] > plain.bbox()[2] - plain.bbox()[0]


def test_a_right_aligned_text_ends_at_its_position():
    box = Text((50.0, 20.0), "ABCD", 8.0, ha="right").bbox()

    assert box[2] == 50.0
    assert box[0] < 50.0


def test_a_scene_builds_for_the_same_arguments_the_same_way(small_grid):
    positions = Layout({n: (float(i), 0.0) for i, n in enumerate("ABCDEF")})

    assert (
        build_topology_scene(small_grid, positions).primitives
        == build_topology_scene(small_grid, positions).primitives
    )


# ======================================================
# The layout sidecar
# ======================================================


def test_the_sidecar_text_is_sorted_two_space_indented_and_ends_in_a_newline(tmp_path):
    layout = Layout({"b": (1, 2), "a": (0, 0)}, waypoints={"e": [(3, 4)]})

    text = layout.save(tmp_path / "x.json") or (tmp_path / "x.json").read_text(
        encoding="utf-8"
    )

    assert text.startswith('{\n  "bars": {},')
    assert '\n  "format": "lazycim-layout",' in text
    assert text.index('"a"') < text.index('"b"')
    assert text.endswith("}\n")


def test_a_copy_keeps_the_coordinate_system_and_does_not_share_waypoints():
    layout = Layout(
        {"a": (0, 0)}, waypoints={"e": [(1, 1)]}, coordinate_system="geographic"
    )

    clone = layout.copy()
    clone.waypoints["e"].append((9.0, 9.0))

    assert clone.coordinate_system == "geographic"
    assert layout.waypoints["e"] == [(1.0, 1.0)]


# ======================================================
# Geometry helpers of the topology builder
# ======================================================


def test_the_middle_of_a_polyline_is_halfway_along_its_length():
    point, angle, index = _along([(0.0, 0.0), (2.0, 0.0), (2.0, 8.0)])

    assert (point, angle, index) == ((2.0, 3.0), 90.0, 1)


def test_the_middle_of_a_two_point_line_and_its_direction():
    point, angle, index = _along([(0.0, 0.0), (10.0, 10.0)])

    assert point == pytest.approx((5.0, 5.0))
    assert angle == pytest.approx(45.0)
    assert index == 0


def test_a_fraction_other_than_half_is_honoured():
    point, _, _ = _along([(0.0, 0.0), (10.0, 0.0)], 0.25)

    assert point == (2.5, 0.0)


def test_a_zero_length_polyline_has_its_point_as_its_middle():
    point, _, index = _along([(3.0, 4.0), (3.0, 4.0)])

    assert point == (3.0, 4.0) and index == 0


def test_the_direction_between_two_points_is_a_unit_vector():
    assert _unit((0.0, 0.0), (3.0, 4.0)) == pytest.approx((0.6, 0.8))
    assert _unit((1.0, 1.0), (1.0, -1.0)) == pytest.approx((0.0, -1.0))
    assert _unit((2.0, 2.0), (2.0, 2.0)) == (0.0, 0.0)


def test_the_hull_of_a_square_with_a_point_inside_is_the_square():
    points = [(0, 0), (4, 0), (4, 4), (0, 4), (2, 2), (1, 3)]

    assert sorted(_hull(points)) == [(0, 0), (0, 4), (4, 0), (4, 4)]


def test_the_hull_runs_counter_clockwise_and_leaves_out_collinear_points():
    hull = _hull([(0, 0), (2, 0), (4, 0), (4, 4), (0, 4)])

    assert hull == [(0, 0), (4, 0), (4, 4), (0, 4)]


def test_the_hull_of_fewer_than_three_points_is_those_points():
    assert _hull([(1, 1)]) == [(1, 1)]
    assert _hull([(2, 2), (1, 1)]) == [(1, 1), (2, 2)]
    assert _hull([(1, 1), (1, 1)]) == [(1, 1)]


def test_the_hull_of_a_triangle_is_all_three_corners():
    assert sorted(_hull([(0, 0), (6, 0), (3, 5)])) == [(0, 0), (3, 5), (6, 0)]
