"""Unit tests for turning a resource's SPARQL rows into field values."""

import pytest

from lazycim._rdf import Term
from lazycim._rows import (
    coerce_literal,
    forward_fields,
    looks_like_uri,
    reverse_collection_name,
    reverse_collections,
)
from lazycim.constants import RDF_TYPE

from ..fixtures.graphs import CIM

# ======================================================
# Value coercion
# ======================================================


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://grid/a", True),
        ("https://grid/a", True),
        ("urn:uuid:1234", True),
        ("file:///models/grid.xml", True),
        ("ftp://grid/a", True),
        ("plain text", False),
        ("not:a:scheme", False),
        (42, False),
        (None, False),
    ],
)
def test_looks_like_uri(value, expected):
    """Any RFC 3986 scheme counts, not just http, so file:// backends work."""
    assert looks_like_uri(value) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("true", True),
        ("TRUE", True),
        ("false", False),
        ("False", False),
        ("42", 42),
        ("-7", -7),
        ("3.5", 3.5),
        ("1e5", 100000.0),
        ("1E5", 100000.0),
        ("not a number", "not a number"),
        ("", ""),
        (42, 42),
        (None, None),
    ],
)
def test_coerce_literal(value, expected):
    assert coerce_literal(value) == expected


# ======================================================
# Forward rows
# ======================================================


def test_forward_rows_split_into_literals_references_and_types():
    fields = forward_fields(
        [
            {"p": RDF_TYPE, "o": f"{CIM}ACLineSegment"},
            {"p": f"{CIM}IdentifiedObject.name", "o": "LINE"},
            {"p": f"{CIM}Conductor.r", "o": "0.5"},
            {"p": f"{CIM}ACLineSegment.Terminals", "o": "http://grid/t1"},
            {"p": f"{CIM}ACLineSegment.Terminals", "o": "http://grid/t2"},
        ]
    )

    assert fields.literals == {"name": "LINE", "r": 0.5}
    assert fields.references == {"Terminals": ["http://grid/t1", "http://grid/t2"]}
    assert fields.rdf_types == [f"{CIM}ACLineSegment"]


def test_a_repeated_literal_keeps_the_last_value():
    fields = forward_fields(
        [
            {"p": f"{CIM}IdentifiedObject.name", "o": "first"},
            {"p": f"{CIM}IdentifiedObject.name", "o": "second"},
        ]
    )

    assert fields.literals == {"name": "second"}


def test_a_reference_stated_in_two_graphs_is_one_reference_with_both_terms():
    target = "http://grid/node"
    stated = [
        {
            "p": f"{CIM}Terminal.ConnectivityNode",
            "o": Term(target, "uri", graph=graph),
        }
        for graph in ("cgmes:model:EQ", "cgmes:model:TP")
    ]

    fields = forward_fields(stated)

    assert fields.references == {"ConnectivityNode": [target]}
    assert fields.references_by_predicate == {
        f"{CIM}Terminal.ConnectivityNode": [target]
    }
    # Both are kept as terms: an edit removes the value from each graph.
    graphs = [t.graph for t in fields.terms[f"{CIM}Terminal.ConnectivityNode"]]
    assert graphs == ["cgmes:model:EQ", "cgmes:model:TP"]


# ======================================================
# Reverse rows
# ======================================================


@pytest.mark.parametrize(
    ("predicate", "subject_type", "expected"),
    [
        (f"{CIM}Terminal.ConductingEquipment", None, "Terminals"),
        (f"{CIM}Terminal.ConductingEquipment", f"{CIM}Breaker", "Terminals"),
        ("http://example.org/model/Terminal.Node", None, "Terminals"),
        ("http://grid/links", f"{CIM}Switch", "Switches"),
        ("http://grid/links", "http://example.org/model/Battery", "Batteries"),
        ("http://grid/links", None, "linkses"),
        ("http://grid/links", "", "linkses"),
    ],
)
def test_reverse_collection_name(predicate, subject_type, expected):
    assert reverse_collection_name(predicate, subject_type) == expected


def test_reverse_rows_group_each_subject_once_and_skip_rdf_type():
    collections = reverse_collections(
        [
            {"s": "http://grid/t1", "p": f"{CIM}Terminal.ConductingEquipment"},
            {"s": "http://grid/t1", "p": f"{CIM}Terminal.AlternateEquipment"},
            {"s": "http://grid/t2", "p": f"{CIM}Terminal.ConductingEquipment"},
            {"s": "http://grid/x", "p": RDF_TYPE, "type": f"{CIM}Terminal"},
            {"s": "http://grid/m", "p": "http://grid/links", "type": f"{CIM}Analog"},
        ]
    )

    assert collections == {
        "Terminals": ["http://grid/t1", "http://grid/t2"],
        "Analogs": ["http://grid/m"],
    }
