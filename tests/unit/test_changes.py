"""Unit tests for the pending-change summary returned by `repo.status()`."""

import pytest

from lazycim.changes import ChangeStatus
from lazycim.models import DynamicCIMObject


def test_an_empty_status_has_no_changes():
    status = ChangeStatus()

    assert status.has_changes is False
    assert repr(status) == "Created [0]:\n\nModified [0]:\n\nDeleted [0]:"


@pytest.mark.parametrize(
    "changes",
    [
        {"created": [DynamicCIMObject(mRID="C")]},
        {"modified": {"urn:x": {"name": ("old", "new")}}},
        {"deleted": [DynamicCIMObject(mRID="D")]},
    ],
    ids=["created", "modified", "deleted"],
)
def test_any_one_kind_of_change_is_a_change(changes):
    assert ChangeStatus(**changes).has_changes is True


def test_the_summary_lists_every_change_under_its_heading():
    status = ChangeStatus(
        created=[DynamicCIMObject(mRID="C1"), DynamicCIMObject(mRID="C2")],
        modified={"urn:uuid:m": {"name": ("old", "new"), "open": (True, False)}},
        deleted=[DynamicCIMObject(mRID="D1")],
    )

    expected = (
        "Created [2]:\n"
        "  + DynamicCIMObject(mRID='C1')\n"
        "  + DynamicCIMObject(mRID='C2')\n"
        "\n"
        "Modified [1]:\n"
        "  ~ urn:uuid:m\n"
        "      name: 'old' -> 'new'\n"
        "      open: True -> False\n"
        "\n"
        "Deleted [1]:\n"
        "  - DynamicCIMObject(mRID='D1')"
    )
    assert repr(status) == expected
    assert str(status) == expected
