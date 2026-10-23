"""Reading the tables a drawing needs."""

from __future__ import annotations

import pytest

from lazycim.viz._read import number, ordered_points, scalar


def test_an_empty_relationship_has_no_value_and_a_full_one_its_first():
    assert scalar([]) is None
    assert scalar(["a", "b"]) == "a"
    assert scalar([7]) == 7
    assert scalar(None) is None
    assert scalar(float("nan")) is None
    assert scalar("x") == "x"


@pytest.mark.parametrize(
    ("raw", "expected"), [("400", 400.0), (["132"], 132.0), (None, None), ([], None)]
)
def test_a_number_is_read_from_text_or_a_list_and_unset_stays_unset(raw, expected):
    assert number(raw) == expected


def test_points_come_back_per_owner_in_sequence_order():
    rows = [
        {"owner": "A", "x": 2.0, "y": 0.0, "sequence": 2},
        {"owner": "A", "x": 1.0, "y": 0.0, "sequence": 1},
        {"owner": "B", "x": 5.0, "y": 5.0, "sequence": float("nan")},
    ]

    assert ordered_points(rows, "owner") == {
        "A": [(1.0, 0.0), (2.0, 0.0)],
        "B": [(5.0, 5.0)],
    }


def test_a_point_without_both_coordinates_or_an_owner_is_skipped():
    rows = [
        {"owner": "A", "x": 1.0, "y": None},
        {"owner": None, "x": 1.0, "y": 1.0},
        {"owner": "A", "x": float("nan"), "y": 1.0},
    ]

    assert ordered_points(rows, "owner") == {}
