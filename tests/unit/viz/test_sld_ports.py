"""Where links and attachments leave a busbar."""

from __future__ import annotations

from itertools import pairwise

import pytest

from lazycim.viz.sld.ports import SIDE_VECTORS, plan_bar

PITCH = 10.0
MINIMUM = 24.0


def horizontal(links=(), attachments=(), **options):
    options.setdefault("length", None)
    return plan_bar(
        "bus",
        (50.0, 50.0),
        "h",
        links=list(links),
        attachments=list(attachments),
        pitch=PITCH,
        min_length=MINIMUM,
        **options,
    )


# ======================================================
# Sides
# ======================================================


def test_a_link_to_something_above_leaves_from_the_top():
    plan = horizontal([("a", (10.0, 100.0))])

    assert plan.ports["a"].side == "top"
    assert plan.ports["a"].point[1] == 50.0


def test_a_link_to_something_below_leaves_from_the_bottom():
    plan = horizontal([("a", (10.0, 0.0))])

    assert plan.ports["a"].side == "bottom"


def test_a_link_to_a_bar_in_line_on_the_right_leaves_from_the_right_end():
    plan = horizontal([("a", (90.0, 50.0))])

    port = plan.ports["a"]
    assert port.side == "right"
    assert port.point == (50.0 + plan.length / 2, 50.0)


def test_a_link_to_a_bar_in_line_on_the_left_leaves_from_the_left_end():
    plan = horizontal([("a", (10.0, 50.0))])

    assert plan.ports["a"].side == "left"
    assert plan.ports["a"].point == (50.0 - plan.length / 2, 50.0)


def test_only_the_nearest_bar_in_line_gets_the_end():
    plan = horizontal([("near", (70.0, 50.0)), ("far", (90.0, 50.0))])

    assert plan.ports["near"].side == "right"
    assert plan.ports["far"].side == "top"  # the rest go over the top


def test_end_links_do_not_lengthen_the_bar():
    plan = horizontal([("a", (90.0, 50.0)), ("b", (10.0, 50.0))])

    assert plan.length == MINIMUM


def test_a_link_to_a_bar_directly_below_a_vertical_bar_leaves_its_lower_end():
    plan = plan_bar(
        "bus",
        (50.0, 50.0),
        "v",
        links=[("down", (50.0, 0.0))],
        attachments=[],
        pitch=PITCH,
        min_length=MINIMUM,
        length=None,
    )

    assert plan.ports["down"].side == "bottom"
    assert plan.ports["down"].point == (50.0, 50.0 - plan.length / 2)


def test_a_link_to_a_bar_directly_above_a_vertical_bar_leaves_its_upper_end():
    plan = plan_bar(
        "bus",
        (50.0, 50.0),
        "v",
        links=[("up", (50.0, 100.0))],
        attachments=[],
        pitch=PITCH,
        min_length=MINIMUM,
        length=None,
    )

    assert plan.ports["up"].side == "top"


def test_a_link_to_a_bar_directly_above_a_horizontal_bar_still_leaves_the_top_side():
    plan = horizontal([("up", (50.0, 100.0))])

    assert plan.ports["up"].side == "top"
    assert plan.ports["up"].point[1] == 50.0
    assert plan.ports["up"].point[0] == 50.0


def test_a_vertical_bar_uses_its_left_and_right():
    plan = plan_bar(
        "bus",
        (50.0, 50.0),
        "v",
        links=[("east", (100.0, 50.0)), ("west", (0.0, 50.0))],
        attachments=[],
        pitch=PITCH,
        min_length=MINIMUM,
        length=None,
    )

    assert plan.ports["east"].side == "right"
    assert plan.ports["west"].side == "left"
    assert plan.ports["east"].point[0] == 50.0


def test_the_sides_have_outward_vectors():
    assert SIDE_VECTORS == {
        "top": (0.0, 1.0),
        "bottom": (0.0, -1.0),
        "left": (-1.0, 0.0),
        "right": (1.0, 0.0),
    }


# ======================================================
# Order and spacing
# ======================================================


def test_ports_follow_the_order_of_the_far_ends():
    plan = horizontal([("right", (90.0, 100.0)), ("left", (10.0, 100.0))], length=60.0)

    assert plan.ports["left"].point[0] < plan.ports["right"].point[0]


def test_ports_are_spaced_evenly_along_the_bar():
    plan = horizontal(
        [("a", (10.0, 100.0)), ("b", (50.0, 100.0)), ("c", (90.0, 100.0))], length=80.0
    )

    xs = [plan.ports[k].point[0] for k in "abc"]
    assert xs == pytest.approx(
        [30.0, 50.0, 70.0]
    )  # 20, 40, 60 along an 80 long bar from x=10


def test_equal_far_ends_are_ordered_by_key():
    plan = horizontal([("b", (10.0, 100.0)), ("a", (10.0, 100.0))])

    assert plan.ports["a"].point[0] < plan.ports["b"].point[0]


def test_the_two_sides_are_ordered_separately():
    plan = horizontal(
        [("up", (90.0, 100.0)), ("down", (10.0, 0.0)), ("up2", (10.0, 100.0))],
        length=60.0,
    )

    assert plan.ports["up2"].point[0] < plan.ports["up"].point[0]
    assert plan.ports["down"].side == "bottom"


# ======================================================
# Length
# ======================================================


def test_a_bar_is_long_enough_for_the_busier_side():
    plan = horizontal(
        [("a", (10.0, 100.0)), ("b", (50.0, 100.0)), ("c", (90.0, 100.0))]
    )

    assert plan.length == (3 + 1) * PITCH


def test_a_quiet_bar_is_never_shorter_than_the_minimum():
    assert horizontal([("a", (10.0, 100.0))]).length == MINIMUM


def test_a_length_from_the_layout_wins():
    plan = horizontal([("a", (10.0, 100.0))], length=100.0)

    assert plan.length == 100.0


def test_ports_never_come_closer_than_the_pitch_when_the_length_is_automatic():
    links = [(f"k{i}", (10.0 * i, 100.0)) for i in range(5)]

    plan = horizontal(links)
    xs = sorted(p.point[0] for p in plan.ports.values())

    assert all(b - a >= PITCH - 1e-9 for a, b in pairwise(xs))


def test_every_port_lies_on_the_bar():
    plan = horizontal([("a", (10.0, 100.0)), ("b", (90.0, 0.0))], [], length=40.0)

    for port in plan.ports.values():
        assert 30.0 <= port.point[0] <= 70.0


# ======================================================
# Attachments
# ======================================================


def test_attachments_take_the_side_with_fewer_links():
    plan = horizontal(
        [("a", (10.0, 100.0)), ("b", (90.0, 100.0)), ("c", (50.0, 0.0))],
        ["att:generator"],
    )

    assert plan.ports["att:generator"].side == "bottom"


def test_attachments_go_on_the_side_with_fewer_links():
    plan = horizontal(
        [("c", (50.0, 0.0)), ("d", (90.0, 0.0))], ["att:load"], length=60.0
    )

    assert plan.ports["att:load"].side == "top"


def test_attachments_with_no_links_hang_below():
    plan = horizontal([], ["att:generator", "att:load"])

    assert {plan.ports[k].side for k in ("att:generator", "att:load")} == {"bottom"}


def test_attachments_after_the_links_on_the_same_side():
    plan = horizontal(
        [("a", (10.0, 0.0)), ("b", (10.0, 100.0))], ["att:load"], length=60.0
    )

    side = plan.ports["att:load"].side
    on_side = [p for p in plan.ports.values() if p.side == side]
    assert max(on_side, key=lambda p: p.point[0]).key == "att:load"


def test_attachments_count_towards_the_length():
    plan = horizontal([], ["att:a", "att:b", "att:c"])

    assert plan.length == (3 + 1) * PITCH


def test_on_a_vertical_bar_attachments_take_the_lower_ports():
    """A load hangs below the line on its side, not between the line and the end."""
    plan = plan_bar(
        "bus",
        (50.0, 50.0),
        "v",
        links=[("east", (100.0, 50.0)), ("west", (0.0, 50.0))],
        attachments=["att:load"],
        pitch=PITCH,
        min_length=MINIMUM,
        length=None,
    )

    load, west = plan.ports["att:load"], plan.ports["west"]
    assert load.side == west.side == "left"
    assert load.point[1] < west.point[1]
