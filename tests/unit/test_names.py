"""Unit tests for the pure CIM name helpers."""

import pytest

from lazycim._names import local_name, pluralize, property_name

from ..fixtures.graphs import CIM


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        (f"{CIM}ACLineSegment", "ACLineSegment"),
        (f"{CIM}IdentifiedObject.mRID", "IdentifiedObject.mRID"),
        ("http://example.org/model/Breaker", "Breaker"),
        # A fragment wins over a later-looking path segment.
        ("http://example.org/a/b#Breaker", "Breaker"),
        ("Breaker", "Breaker"),
    ],
)
def test_local_name(uri, expected):
    assert local_name(uri) == expected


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


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Terminal", "Terminals"),
        ("Bus", "Buses"),
        ("Box", "Boxes"),
        ("Branch", "Branches"),
        ("Bush", "Bushes"),
        ("Battery", "Batteries"),
        ("Day", "Days"),
        ("Key", "Keys"),
        ("Toy", "Toys"),
        ("Buy", "Buys"),
    ],
)
def test_pluralize(name, expected):
    assert pluralize(name) == expected
