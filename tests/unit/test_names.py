"""Unit tests for the pure CIM name helpers."""

import pytest

from lazycim._names import property_name

from ..fixtures.graphs import CIM


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        (f"{CIM}IdentifiedObject.mRID", "mRID"),
        (f"{CIM}Terminal", "Terminal"),
        ("http://example.org/cim/Conductor.r", "r"),
        ("http://example.org/cim/Conductor", "Conductor"),
    ],
)
def test_property_name(uri, expected):
    assert property_name(uri) == expected
