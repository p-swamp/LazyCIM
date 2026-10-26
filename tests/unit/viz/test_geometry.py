"""The plane geometry shared by the scene builders and renderers."""

from __future__ import annotations

import math

import pytest

from lazycim.viz.geometry import (
    along,
    box,
    centroid,
    clip_polygon,
    hull,
    hull_around,
    overlaps,
    place,
    square,
    unit,
)


def test_unit_points_from_the_first_point_to_the_second():
    assert unit((0.0, 0.0), (3.0, 4.0)) == (0.6, 0.8)


def test_unit_of_one_point_twice_does_not_divide_by_zero():
    assert unit((1.0, 1.0), (1.0, 1.0)) == (0.0, 0.0)


def test_along_finds_the_middle_of_unequal_segments():
    """Halfway along 0-1-4 is at length 2, on the second segment."""
    point, angle, segment = along([(0.0, 0.0), (1.0, 0.0), (1.0, 3.0)])

    assert point == (1.0, 1.0)
    assert angle == 90.0
    assert segment == 1


def test_along_goes_any_fraction_of_the_way():
    point, _, _ = along([(0.0, 0.0), (10.0, 0.0)], 0.25)

    assert point == (2.5, 0.0)


def test_along_needs_two_points():
    with pytest.raises(ValueError, match="two points"):
        along([(0.0, 0.0)])


def test_centroid_is_the_mean_point():
    assert centroid([(0.0, 0.0), (2.0, 0.0), (1.0, 3.0)]) == (1.0, 1.0)


def test_centroid_of_nothing_is_refused():
    with pytest.raises(ValueError, match="no points"):
        centroid([])


def test_hull_keeps_the_corners_and_drops_the_inside():
    corners = [(0.0, 0.0), (2.0, 0.0), (2.0, 2.0), (0.0, 2.0)]

    found = hull([*corners, (1.0, 1.0), (1.0, 0.0)])

    assert set(found) == set(corners)
    assert len(found) == 4


def test_hull_of_two_points_is_both():
    assert hull([(1.0, 0.0), (0.0, 0.0), (1.0, 0.0)]) == [(0.0, 0.0), (1.0, 0.0)]


def test_a_padded_hull_stands_off_every_centre_by_the_radius():
    outline = hull_around([(0.0, 0.0), (10.0, 0.0)], 2.0, 8)

    xs = [x for x, _ in outline]
    ys = [y for _, y in outline]
    assert min(xs) == pytest.approx(-2.0)
    assert max(xs) == pytest.approx(12.0)
    assert max(ys) == pytest.approx(2.0)


def test_box_holds_every_point_and_grows_by_the_pad():
    assert box([(1.0, 5.0), (3.0, 2.0)], pad=1.0) == (0.0, 1.0, 4.0, 6.0)


def test_square_is_centred_on_its_point():
    assert square((5.0, 5.0), 2.0) == (4.0, 4.0, 6.0, 6.0)


@pytest.mark.parametrize(
    ("other", "expected"),
    [
        ((1.0, 1.0, 3.0, 3.0), True),
        ((2.0, 0.0, 3.0, 1.0), False),
        ((5, 5, 6, 6), False),
    ],
)
def test_boxes_overlap_only_when_they_share_area(other, expected):
    assert overlaps((0.0, 0.0, 2.0, 2.0), other) is expected


def test_place_scales_turns_and_moves_a_point():
    x, y = place((1.0, 0.0), 2.0, 90.0, (10.0, 10.0))

    assert x == pytest.approx(10.0)
    assert y == pytest.approx(12.0)
    assert math.dist((x, y), (10.0, 10.0)) == pytest.approx(2.0)


def test_along_a_diagonal_heads_at_45_degrees():
    point, angle, segment = along([(0.0, 0.0), (10.0, 10.0)])

    assert point == pytest.approx((5.0, 5.0))
    assert angle == pytest.approx(45.0)
    assert segment == 0


def test_a_zero_length_polyline_has_its_point_as_its_middle():
    point, _, segment = along([(3.0, 4.0), (3.0, 4.0)])

    assert point == (3.0, 4.0)
    assert segment == 0


def test_unit_points_straight_down_for_a_point_below():
    assert unit((1.0, 1.0), (1.0, -1.0)) == pytest.approx((0.0, -1.0))


def test_the_hull_runs_counter_clockwise_and_leaves_out_collinear_points():
    assert hull([(0, 0), (2, 0), (4, 0), (4, 4), (0, 4)]) == [
        (0, 0),
        (4, 0),
        (4, 4),
        (0, 4),
    ]


def test_the_hull_of_a_triangle_is_all_three_corners():
    assert sorted(hull([(0, 0), (6, 0), (3, 5)])) == [(0, 0), (3, 5), (6, 0)]


def test_the_hull_of_one_point_twice_is_that_point():
    assert hull([(1, 1), (1, 1)]) == [(1, 1)]


# ======================================================
# Clipping a polygon to a box
# ======================================================

FRAME = (0.0, 0.0, 10.0, 10.0)


def test_a_polygon_inside_the_box_is_kept_as_it_is():
    square_inside = [(2.0, 2.0), (4.0, 2.0), (4.0, 4.0), (2.0, 4.0)]

    assert clip_polygon(square_inside, FRAME) == square_inside


def test_a_polygon_across_the_edge_is_cut_along_it():
    across = [(5.0, 5.0), (15.0, 5.0), (15.0, 8.0), (5.0, 8.0)]

    clipped = clip_polygon(across, FRAME)

    assert max(x for x, _ in clipped) == 10.0
    assert sorted(set(clipped)) == [(5.0, 5.0), (5.0, 8.0), (10.0, 5.0), (10.0, 8.0)]


def test_a_polygon_outside_the_box_is_gone():
    assert clip_polygon([(20.0, 20.0), (30.0, 20.0), (25.0, 30.0)], FRAME) == []


def test_a_polygon_round_the_box_becomes_the_box():
    around = [(-5.0, -5.0), (15.0, -5.0), (15.0, 15.0), (-5.0, 15.0)]

    assert sorted(set(clip_polygon(around, FRAME))) == [
        (0.0, 0.0),
        (0.0, 10.0),
        (10.0, 0.0),
        (10.0, 10.0),
    ]
