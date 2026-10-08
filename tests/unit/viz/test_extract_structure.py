"""The whole extracted graph of the mini grid, field by field.

Every field of every node, branch and attachment is stated here, checked by hand
against ``tests/fixtures/graphs.py``, so a field that stops being filled, or
filled wrongly, cannot pass unnoticed.
"""

from __future__ import annotations

from types import SimpleNamespace

import pytest

from lazycim.viz.extract import _flag, _scalar, classify
from lazycim.viz.graph import Attachment, Container, GridBranch, GridNode

from .test_extract import extract, tiny_repository, two_nodes_and_a_breaker

VL = {
    "VL1": Container("VoltageLevel", "VL1", "VL 1"),
    "VL2": Container("VoltageLevel", "VL2", "VL 2"),
    "VL3": Container("VoltageLevel", "VL3", "VL 3"),
    "VL3b": Container("VoltageLevel", "VL3b", "VL 3 low"),
}
STATION = {
    "S1": Container("Substation", "S1", "Station 1"),
    "S2": Container("Substation", "S2", "Station 2"),
    "S3": Container("Substation", "S3", "Station 3"),
}
REGIONS = (
    Container("SubGeographicalRegion", "sgr", "Sub region"),
    Container("GeographicalRegion", "reg", "Region"),
)
ISLAND = Container("TopologicalIsland", "ISL", "Main island")


def bus(node_id, level, kv, vl, station, island=True):
    return GridNode(
        node_id,
        node_id,
        level,
        kv,
        (VL[vl], STATION[station], *REGIONS, *((ISLAND,) if island else ())),
    )


def test_the_topological_graph_field_by_field():
    graph = extract("topological_node")

    assert graph.level == "topological_node"
    assert graph.nodes == {
        "TN1": bus("TN1", "topological_node", 400.0, "VL1", "S1"),
        "TN2": bus("TN2", "topological_node", 400.0, "VL2", "S2"),
        "TN3": bus("TN3", "topological_node", 400.0, "VL3", "S3"),
        "TN4": bus("TN4", "topological_node", 132.0, "VL3b", "S3", island=False),
    }
    assert graph.branches == {
        "L12": GridBranch(
            "L12", "Line 12", "line", "ACLineSegment", ("TN1", "TN2"), 400.0
        ),
        "L23": GridBranch(
            "L23", "Line 23", "line", "ACLineSegment", ("TN2", "TN3"), 400.0
        ),
        "L13": GridBranch(
            "L13", "Line 13", "line", "ACLineSegment", ("TN1", "TN3"), 400.0
        ),
        "T3": GridBranch(
            "T3",
            "Transformer 3",
            "transformer",
            "PowerTransformer",
            ("TN3", "TN4"),
            400.0,
        ),
    }
    assert graph.attachments == {
        "GEN1": Attachment(
            "GEN1", "Generator 1", "generator", "SynchronousMachine", "TN1", True
        ),
        "SH2": Attachment(
            "SH2", "Shunt 2", "shunt", "LinearShuntCompensator", "TN2", True
        ),
        "LD4": Attachment("LD4", "Load 4", "load", "ConformLoad", "TN4", False),
    }


def test_the_connectivity_graph_field_by_field():
    graph = extract("connectivity_node")

    assert graph.level == "connectivity_node"
    assert graph.nodes == {
        "CN1a": bus("CN1a", "connectivity_node", 400.0, "VL1", "S1"),
        "CN1b": bus("CN1b", "connectivity_node", 400.0, "VL1", "S1"),
        "CN2": bus("CN2", "connectivity_node", 400.0, "VL2", "S2"),
        "CN2x": bus("CN2x", "connectivity_node", 400.0, "VL2", "S2"),
        "CN3": bus("CN3", "connectivity_node", 400.0, "VL3", "S3"),
        "CN4": bus("CN4", "connectivity_node", 132.0, "VL3b", "S3", island=False),
    }
    assert graph.branches == {
        "L12": GridBranch(
            "L12", "Line 12", "line", "ACLineSegment", ("CN1a", "CN2"), 400.0
        ),
        "L23": GridBranch(
            "L23", "Line 23", "line", "ACLineSegment", ("CN2", "CN3"), 400.0
        ),
        "L13": GridBranch(
            "L13", "Line 13", "line", "ACLineSegment", ("CN1b", "CN3"), 400.0
        ),
        "BRK1": GridBranch(
            "BRK1", "Breaker 1", "switch", "Breaker", ("CN1a", "CN1b"), None, True, True
        ),
        "DIS2": GridBranch(
            "DIS2",
            "Disconnector 2",
            "switch",
            "Disconnector",
            ("CN2", "CN2x"),
            None,
            False,
            True,
        ),
        "T3": GridBranch(
            "T3",
            "Transformer 3",
            "transformer",
            "PowerTransformer",
            ("CN3", "CN4"),
            400.0,
        ),
    }
    assert {a.id: a.node for a in graph.attachments.values()} == {
        "GEN1": "CN1a",
        "SH2": "CN2",
        "LD4": "CN4",
    }


def test_the_substation_graph_field_by_field():
    graph = extract("substation")

    assert graph.level == "substation"
    assert graph.nodes == {
        key: GridNode(
            key, f"Station {key[1]}", "substation", 400.0, (STATION[key], *REGIONS)
        )
        for key in ("S1", "S2", "S3")
    }
    assert graph.branches == {
        "L12": GridBranch(
            "L12", "Line 12", "line", "ACLineSegment", ("S1", "S2"), 400.0
        ),
        "L23": GridBranch(
            "L23", "Line 23", "line", "ACLineSegment", ("S2", "S3"), 400.0
        ),
        "L13": GridBranch(
            "L13", "Line 13", "line", "ACLineSegment", ("S1", "S3"), 400.0
        ),
    }
    assert {a.id: (a.node, a.in_service) for a in graph.attachments.values()} == {
        "GEN1": ("S1", True),
        "SH2": ("S2", True),
        "LD4": ("S3", False),
    }


def test_classes_the_table_does_not_know_are_skipped_without_stopping_the_rest():
    graph = extract(ontology=True)

    assert "MYS" not in graph.branches and "MYS" not in graph.attachments
    assert "T3" in graph.branches  # sorts after the unknown class
    assert "L12" in graph.branches


# ======================================================
# State written as text
# ======================================================


@pytest.mark.parametrize(
    ("raw", "expected"),
    [
        (True, True),
        (False, False),
        ("true", True),
        ("TRUE", True),
        (" True ", True),
        ("1", True),
        ("false", False),
        ("0", False),
        ("no", False),
        (None, None),
        ([], None),
        (["true"], True),
    ],
)
def test_a_flag_is_read_whatever_it_is_written_as(raw, expected):
    assert _flag(raw) is expected


def test_an_empty_relationship_has_no_value_and_a_full_one_its_first():
    assert _scalar([]) is None
    assert _scalar(["a", "b"]) == "a"
    assert _scalar([7]) == 7
    assert _scalar(None) is None
    assert _scalar(float("nan")) is None
    assert _scalar("x") == "x"


def test_equipment_with_no_in_service_flag_is_in_service(make_store):
    repo = tiny_repository(make_store, two_nodes_and_a_breaker("false"))
    from lazycim.viz import GridGraph

    graph = GridGraph.from_repository(repo, level="connectivity_node")

    assert graph.branches["SW"].in_service is True


def test_equipment_marked_out_of_service_is_out_of_service(make_store):
    rows = [*two_nodes_and_a_breaker("false"), ("SW", "Equipment.inService", "false")]
    repo = tiny_repository(make_store, rows)
    from lazycim.viz import GridGraph

    graph = GridGraph.from_repository(repo, level="connectivity_node")

    assert graph.branches["SW"].in_service is False


# ======================================================
# Classes found through the ontology
# ======================================================


def stub(chain):
    ontology = SimpleNamespace(chain=lambda uri: chain)
    return SimpleNamespace(_ontology=ontology)


CIM = "http://iec.ch/TC57/CIM100#"


def test_a_class_is_found_by_its_nearest_known_ancestor():
    repo = stub([f"{CIM}MyLine", f"{CIM}ACLineSegment", f"{CIM}Conductor"])

    assert classify(repo, f"{CIM}MyLine") == "line"


def test_a_class_with_no_known_ancestor_is_not_drawn():
    repo = stub([f"{CIM}Mystery", f"{CIM}Conductor", f"{CIM}Equipment"])

    assert classify(repo, f"{CIM}Mystery") is None


def test_the_class_itself_is_not_looked_for_among_its_own_ancestors():
    """Only ancestors count once the table has missed the class by name."""
    repo = stub([f"{CIM}Mystery", f"{CIM}Breaker"])

    assert classify(repo, f"{CIM}Mystery") == "switch"
