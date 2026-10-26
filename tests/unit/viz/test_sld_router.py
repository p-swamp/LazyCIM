"""Orthogonal routing of links between busbar ports."""

from __future__ import annotations

import itertools

import pytest

from lazycim.viz.sld.ports import Port
from lazycim.viz.sld.router import LinkRequest, route_links, route_to_point

STUB = 8.0
GAP = 4.0


def port(key, x, y, side):
    return Port(key, (float(x), float(y)), side)


def route(*requests, **options):
    options.setdefault("stub", STUB)
    options.setdefault("gap", GAP)
    return route_links(list(requests), **options)


def request(key, start, end, waypoints=()):
    return LinkRequest(key, start, end, tuple(waypoints))


def is_orthogonal(points):
    return all(a[0] == b[0] or a[1] == b[1] for a, b in itertools.pairwise(points))


# ======================================================
# Facing ports: a straight line or a Z
# ======================================================


def test_facing_ports_in_line_are_joined_by_a_straight_line():
    result = route(request("l", port("l", 10, 50, "top"), port("l", 10, 100, "bottom")))

    assert result["l"] == [(10.0, 50.0), (10.0, 100.0)]


def test_facing_ports_not_in_line_get_a_z_with_the_jog_halfway():
    result = route(request("l", port("l", 10, 50, "top"), port("l", 40, 100, "bottom")))

    assert result["l"] == [(10.0, 50.0), (10.0, 75.0), (40.0, 75.0), (40.0, 100.0)]


def test_a_z_works_downwards_too():
    result = route(request("l", port("l", 10, 100, "bottom"), port("l", 40, 50, "top")))

    assert result["l"] == [(10.0, 100.0), (10.0, 75.0), (40.0, 75.0), (40.0, 50.0)]


def test_facing_ports_on_vertical_bars_get_a_z_on_its_side():
    result = route(request("l", port("l", 50, 10, "right"), port("l", 100, 40, "left")))

    assert result["l"] == [(50.0, 10.0), (75.0, 10.0), (75.0, 40.0), (100.0, 40.0)]


# ======================================================
# Parallel links share a channel
# ======================================================


def test_two_links_with_overlapping_spans_get_different_jogs():
    a = request("a", port("a", 10, 50, "top"), port("a", 60, 100, "bottom"))
    b = request("b", port("b", 30, 50, "top"), port("b", 80, 100, "bottom"))

    result = route(a, b)

    jog_a, jog_b = result["a"][1][1], result["b"][1][1]
    assert jog_a != jog_b
    assert abs(jog_a - jog_b) == pytest.approx(GAP)
    assert (jog_a + jog_b) / 2 == pytest.approx(75.0)


def test_links_that_do_not_overlap_share_a_track():
    a = request("a", port("a", 10, 50, "top"), port("a", 30, 100, "bottom"))
    b = request("b", port("b", 50, 50, "top"), port("b", 70, 100, "bottom"))

    result = route(a, b)

    assert result["a"][1][1] == result["b"][1][1] == 75.0


def jog(points):
    """The height of a Z's one horizontal run."""
    (y,) = {a[1] for a, b in itertools.pairwise(points) if a[1] == b[1]}
    return y


def test_links_in_channels_that_overlap_get_separate_tracks_too():
    """Not the same pair of rows, but their jogs would meet on one line."""
    a = request("a", port("a", 0, 0, "top"), port("a", 10, 40, "bottom"))
    b = request("b", port("b", 2, 10, "top"), port("b", 12, 30, "bottom"))

    result = route(a, b)

    assert abs(jog(result["a"]) - jog(result["b"])) >= GAP - 1e-9
    assert crossings(result["a"], result["b"]) == 0
    assert 10.0 < jog(result["b"]) < 30.0  # each jog stays in its own channel


def test_us_whose_bars_differ_by_a_hair_share_their_levels_out():
    """Bases 0.06 pt apart once fell either side of a rounding and met."""
    a = request("a", port("a", 0, 10.04, "top"), port("a", 40, 10.0, "top"))
    b = request("b", port("b", 10, 10.06, "top"), port("b", 30, 10.0, "top"))

    result = route(a, b)
    level = {key: max(y for _, y in points) for key, points in result.items()}

    assert abs(level["a"] - level["b"]) >= GAP - 0.1


def test_the_order_requests_are_given_in_does_not_matter():
    a = request("a", port("a", 10, 50, "top"), port("a", 60, 100, "bottom"))
    b = request("b", port("b", 30, 50, "top"), port("b", 80, 100, "bottom"))

    assert route(a, b) == route(b, a)


def test_a_crowded_channel_squeezes_its_tracks_to_fit():
    requests = [
        request(
            f"k{i}",
            port(f"k{i}", 10 + i, 50, "top"),
            port(f"k{i}", 60 + i, 60, "bottom"),
        )
        for i in range(6)
    ]

    result = route(*requests)

    for points in result.values():
        assert 50.0 < points[1][1] < 60.0


# ======================================================
# Same side: a U
# ======================================================


def test_two_top_ports_on_one_row_are_joined_by_a_u_above():
    result = route(request("l", port("l", 10, 50, "top"), port("l", 40, 50, "top")))

    assert result["l"] == [(10.0, 50.0), (10.0, 58.0), (40.0, 58.0), (40.0, 50.0)]


def test_a_u_clears_the_higher_bar():
    result = route(request("l", port("l", 10, 50, "top"), port("l", 40, 80, "top")))

    assert result["l"] == [(10.0, 50.0), (10.0, 88.0), (40.0, 88.0), (40.0, 80.0)]


def test_two_bottom_ports_get_a_u_below():
    result = route(
        request("l", port("l", 10, 50, "bottom"), port("l", 40, 50, "bottom"))
    )

    assert result["l"] == [(10.0, 50.0), (10.0, 42.0), (40.0, 42.0), (40.0, 50.0)]


def test_nested_us_get_their_own_levels():
    a = request("a", port("a", 10, 50, "top"), port("a", 90, 50, "top"))
    b = request("b", port("b", 30, 50, "top"), port("b", 60, 50, "top"))

    result = route(a, b)

    assert result["a"][1][1] != result["b"][1][1]


# ======================================================
# Facing away, and mixed sides
# ======================================================


def test_ports_facing_away_from_each_other_go_around():
    result = route(request("l", port("l", 10, 100, "top"), port("l", 40, 50, "bottom")))

    points = result["l"]
    assert points[0] == (10.0, 100.0) and points[-1] == (40.0, 50.0)
    assert is_orthogonal(points)
    assert points[1][1] > 100.0  # leaves upward
    assert points[-2][1] < 50.0  # arrives from below


def test_a_vertical_port_to_a_horizontal_one_makes_an_l():
    result = route(request("l", port("l", 10, 50, "top"), port("l", 60, 90, "left")))

    assert result["l"] == [(10.0, 50.0), (10.0, 90.0), (60.0, 90.0)]


# ======================================================
# Waypoints from the layout
# ======================================================


def test_waypoints_are_passed_through_with_corners_where_needed():
    result = route(
        request(
            "l",
            port("l", 10, 50, "top"),
            port("l", 40, 100, "bottom"),
            waypoints=[(30.0, 70.0)],
        )
    )

    points = result["l"]
    assert points[0] == (10.0, 50.0) and points[-1] == (40.0, 100.0)
    assert (30.0, 70.0) in points or (10.0, 70.0) in points
    assert is_orthogonal(points)
    assert points[1][0] == 10.0  # leaves the top port vertically


def test_waypoints_already_aligned_get_no_extra_corners():
    result = route(
        request(
            "l",
            port("l", 10, 50, "top"),
            port("l", 10, 100, "bottom"),
            waypoints=[(10.0, 70.0)],
        )
    )

    assert result["l"] == [(10.0, 50.0), (10.0, 100.0)]


# ======================================================
# Everything is orthogonal
# ======================================================

SIDES = ("top", "bottom", "left", "right")


@pytest.mark.parametrize(
    ("start_side", "end_side"), list(itertools.product(SIDES, SIDES))
)
@pytest.mark.parametrize(
    "end", [(40.0, 100.0), (40.0, 50.0), (10.0, 100.0), (-20.0, 20.0)]
)
def test_every_pair_of_sides_gives_an_orthogonal_route_between_its_ports(
    start_side, end_side, end
):
    start = port("l", 10, 50, start_side)
    stop = port("l", end[0], end[1], end_side)

    points = route(request("l", start, stop))["l"]

    assert points[0] == start.point and points[-1] == stop.point
    assert is_orthogonal(points)
    assert all(a != b for a, b in itertools.pairwise(points))


# ======================================================
# To a point (three-winding junctions)
# ======================================================


def test_a_leg_to_a_junction_leaves_perpendicular_and_turns_once():
    points = route_to_point(port("l", 10, 50, "top"), (40.0, 80.0))

    assert points == [(10.0, 50.0), (10.0, 80.0), (40.0, 80.0)]


def test_a_leg_to_a_junction_from_a_side_port_goes_across_first():
    points = route_to_point(port("l", 10, 50, "right"), (40.0, 80.0))

    assert points == [(10.0, 50.0), (40.0, 50.0), (40.0, 80.0)]


def test_a_leg_to_a_junction_in_line_is_straight():
    assert route_to_point(port("l", 10, 50, "top"), (10.0, 90.0)) == [
        (10.0, 50.0),
        (10.0, 90.0),
    ]


# ======================================================
# No crossings between links sharing a channel
# ======================================================


def crossings(first, second):
    """How many times two orthogonal polylines properly cross."""
    count = 0
    for a0, a1 in itertools.pairwise(first):
        for b0, b1 in itertools.pairwise(second):
            horizontal, vertical = (a0, a1), (b0, b1)
            if a0[1] != a1[1]:
                horizontal, vertical = (b0, b1), (a0, a1)
            if horizontal[0][1] != horizontal[1][1] or vertical[0][0] != vertical[1][0]:
                continue
            x, y = vertical[0][0], horizontal[0][1]
            if min(horizontal[0][0], horizontal[1][0]) < x < max(
                horizontal[0][0], horizontal[1][0]
            ) and min(vertical[0][1], vertical[1][1]) < y < max(
                vertical[0][1], vertical[1][1]
            ):
                count += 1
    return count


@pytest.mark.parametrize(
    ("a_ends", "b_ends"),
    [
        ((10, 60), (30, 80)),  # both rightward, overlapping
        ((60, 10), (80, 30)),  # both leftward, overlapping
        ((10, 60), (60, 90)),  # touching spans
    ],
)
def test_links_sharing_a_channel_do_not_cross(a_ends, b_ends):
    a = request(
        "a", port("a", a_ends[0], 50, "top"), port("a", a_ends[1], 100, "bottom")
    )
    b = request(
        "b", port("b", b_ends[0], 50, "top"), port("b", b_ends[1], 100, "bottom")
    )

    result = route(a, b)

    assert crossings(result["a"], result["b"]) == 0


def test_the_crossing_counter_sees_a_real_crossing():
    assert crossings([(0, 5), (10, 5)], [(5, 0), (5, 10)]) == 1


def test_nested_links_in_one_direction_cross_once_which_a_single_jog_cannot_avoid():
    a = request("a", port("a", 10, 50, "top"), port("a", 90, 100, "bottom"))
    b = request("b", port("b", 30, 50, "top"), port("b", 60, 100, "bottom"))

    result = route(a, b)

    assert crossings(result["a"], result["b"]) == 1


# ======================================================
# Round the other bars
# ======================================================


def touches(points, bar):
    """Whether an orthogonal route enters a bar's box (its edges do not count)."""
    x0, y0, x1, y1 = bar
    for (ax, ay), (bx, by) in itertools.pairwise(points):
        if ax == bx and x0 < ax < x1 and min(ay, by) < y1 and y0 < max(ay, by):
            return True
        if ay == by and y0 < ay < y1 and min(ax, bx) < x1 and x0 < max(ax, bx):
            return True
    return False


#: Three horizontal bars stacked at y = 0, 50 and 100, 40 pt long, 4 pt thick.
STACK = {
    "A": (-20.0, -2.0, 20.0, 2.0),
    "B": (-20.0, 48.0, 20.0, 52.0),
    "C": (-20.0, 98.0, 20.0, 102.0),
}


def test_a_link_past_a_bar_in_its_way_goes_round_its_end():
    """Drawn straight, A-C would run through B, and read as joined to it."""
    a_to_c = request("ac", port("ac", 0, 2, "top"), port("ac", 0, 98, "bottom"))

    result = route(a_to_c, bars=STACK)["ac"]

    assert not touches(result, STACK["B"])
    assert is_orthogonal(result)
    assert result[0] == (0.0, 2.0) and result[-1] == (0.0, 98.0)
    assert result[1][0] == 0.0 and result[-2][0] == 0.0  # leaves and arrives square


def test_a_jog_that_would_run_along_a_bar_is_moved_off_it():
    bars = {
        "A": (-20.0, -2.0, 20.0, 2.0),
        "B": (30.0, 48.0, 70.0, 52.0),
        "C": (80.0, 98.0, 120.0, 102.0),
    }
    a_to_c = request("ac", port("ac", 10, 2, "top"), port("ac", 90, 98, "bottom"))

    result = route(a_to_c, bars=bars)["ac"]

    assert not touches(result, bars["B"])
    assert len(result) == 4  # still a Z, with its jog off the bar


def test_a_link_is_not_kept_off_its_own_bars():
    a_to_b = request("ab", port("ab", 0, 2, "top"), port("ab", 0, 48, "bottom"))

    assert route(a_to_b, bars=STACK)["ab"] == route(a_to_b)["ab"]


def test_a_bar_out_of_the_way_changes_nothing():
    z = request("z", port("z", 10, 50, "top"), port("z", 40, 100, "bottom"))
    far = {"F": (500.0, 500.0, 540.0, 504.0)}

    assert route(z, bars=far)["z"] == route(z)["z"]


def test_going_round_does_not_depend_on_the_other_links():
    a_to_c = request("ac", port("ac", 0, 2, "top"), port("ac", 0, 98, "bottom"))
    other = request("x", port("x", -10, 2, "top"), port("x", -10, 48, "bottom"))

    alone = route(a_to_c, bars=STACK)["ac"]

    assert route(a_to_c, other, bars=STACK)["ac"] == alone
