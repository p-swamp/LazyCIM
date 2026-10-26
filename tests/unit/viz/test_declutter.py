"""Placing labels without overlaps: the declutter module."""

from __future__ import annotations

import math

import pytest

from lazycim.viz.declutter import (
    LabelRequest,
    _crosses,
    _overlap,
    _padded,
    place_labels,
)
from lazycim.viz.scene import Text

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
