"""Extracting a GridGraph from a repository."""

from __future__ import annotations

from functools import cache

import pytest

from lazycim import CIMRepository, L
from lazycim.demo import load_toy
from lazycim.viz.graph import GridGraph

from ...conftest import RecordingRDFStore
from ...fixtures.graphs import mini_grid_graph, sample_cim_graph, topology_graph


@cache
def extract(level: str = "auto", *, ontology: bool = False) -> GridGraph:
    """One extraction per level for the whole module: SPARQL on rdflib is slow."""
    store = RecordingRDFStore(mini_grid_graph(ontology=ontology))
    return GridGraph.from_repository(CIMRepository(store), level=level)


# ======================================================
# Levels
# ======================================================


def test_auto_picks_topological_nodes_when_the_model_has_them():
    graph = extract()

    assert graph.level == "bus"
    assert set(graph.nodes) == {"TN1", "TN2", "TN3", "TN4"}


def test_auto_falls_back_to_connectivity_nodes(make_store):
    repo = CIMRepository(make_store(topology_graph()))

    graph = GridGraph.from_repository(repo)

    assert graph.level == "node"
    assert set(graph.nodes) == {"CN-ARENDAL", "CN-OSLO"}


def test_an_unknown_level_lists_the_known_ones():
    with pytest.raises(ValueError, match=r"'feeder'.*bus.*node.*substation"):
        extract("feeder")


@pytest.mark.parametrize("old", ["topological_node", "connectivity_node"])
def test_the_long_level_names_are_gone(old):
    with pytest.raises(ValueError, match="level"):
        extract(old)


@pytest.mark.parametrize(
    ("name", "cls"),
    [
        ("bus", L.TopologicalNode),
        ("node", L.ConnectivityNode),
        ("substation", L.Substation),
    ],
)
def test_a_level_can_be_named_by_its_cim_class(mini_repository, name, cls):
    by_name = GridGraph.from_repository(mini_repository, level=name)
    by_class = GridGraph.from_repository(mini_repository, level=cls)

    assert by_class.level == name
    assert set(by_class.nodes) == set(by_name.nodes)


def test_a_class_that_is_no_level_lists_the_ones_that_are(mini_repository):
    with pytest.raises(ValueError, match=r"TopologicalNode.*ConnectivityNode"):
        GridGraph.from_repository(mini_repository, level=L.VoltageLevel)


def test_connectivity_node_level_keeps_every_node_with_equipment():
    graph = extract("node")

    assert set(graph.nodes) == {"CN1a", "CN1b", "CN2", "CN2x", "CN3", "CN4"}


def test_substation_level_collapses_each_substation_to_one_node():
    graph = extract("substation")

    assert graph.level == "substation"
    assert set(graph.nodes) == {"S1", "S2", "S3"}
    assert graph.nodes["S3"].name == "Station 3"


# ======================================================
# Branches
# ======================================================


def test_lines_join_their_two_nodes_in_terminal_order():
    graph = extract()

    line = graph.branches["L12"]
    assert line.kind == "line"
    assert line.class_name == "ACLineSegment"
    assert line.nodes == ("TN1", "TN2")
    assert line.name == "Line 12"
    assert line.nominal_kv == 400.0


def test_a_transformer_takes_its_highest_winding_voltage():
    graph = extract()

    transformer = graph.branches["T3"]
    assert transformer.kind == "transformer"
    assert transformer.nodes == ("TN3", "TN4")
    assert transformer.nominal_kv == 400.0


def test_a_switch_inside_one_topological_node_disappears():
    """BRK1 is closed between two connectivity nodes of the same bus."""
    graph = extract()

    assert "BRK1" not in graph.branches


def test_a_switch_between_two_connectivity_nodes_is_kept_at_that_level():
    graph = extract("node")

    breaker = graph.branches["BRK1"]
    assert breaker.kind == "switch"
    assert breaker.closed is True
    assert breaker.nodes == ("CN1a", "CN1b")


def test_the_open_state_of_a_switch_is_read():
    graph = extract("node")

    assert graph.branches["DIS2"].closed is False


@pytest.mark.parametrize(
    ("present", "normal", "closed"),
    [(None, True, False), (None, False, True), (False, True, True), (None, None, None)],
)
def test_a_switch_with_no_present_state_falls_back_to_its_normal_state(
    make_store, present, normal, closed
):
    """As lazycim.sim.topology.switch_states: the present state wins, then normalOpen."""
    from rdflib import Literal, URIRef

    from ...fixtures.graphs import CIM, MINI

    graph = mini_grid_graph()
    switch = URIRef(f"{MINI}DIS2")
    graph.remove((switch, URIRef(f"{CIM}Switch.open"), None))
    if present is not None:
        graph.add((switch, URIRef(f"{CIM}Switch.open"), Literal(present)))
    if normal is not None:
        graph.add((switch, URIRef(f"{CIM}Switch.normalOpen"), Literal(normal)))

    drawn = GridGraph.from_repository(CIMRepository(make_store(graph)), level="node")

    assert drawn.branches["DIS2"].closed is closed


def test_switches_without_a_topological_node_still_resolve_through_their_connectivity_node():
    """DIS2 has no Terminal.TopologicalNode; CN2x maps to TN2, so it is a self-loop."""
    graph = extract()

    assert "DIS2" not in graph.branches


def test_equipment_that_is_not_drawn_is_left_out():
    graph = extract("node")

    assert "BAR1" not in graph.branches
    assert "BAR1" not in graph.attachments


def test_branches_collapsed_into_a_substation_disappear():
    graph = extract("substation")

    assert set(graph.branches) == {"L12", "L23", "L13"}


# ======================================================
# Attachments
# ======================================================


def test_loads_generators_and_shunts_attach_to_their_node():
    graph = extract()

    assert {a.id: (a.kind, a.node) for a in graph.attachments.values()} == {
        "GEN1": ("generator", "TN1"),
        "SH2": ("shunt", "TN2"),
        "LD4": ("load", "TN4"),
    }


def test_an_attachment_remembers_whether_it_is_in_service():
    graph = extract()

    assert graph.attachments["LD4"].in_service is False
    assert graph.attachments["GEN1"].in_service is True


def test_substation_level_attaches_equipment_to_the_substation():
    graph = extract("substation")

    assert graph.attachments["LD4"].node == "S3"


# ======================================================
# Nodes
# ======================================================


def test_a_topological_node_takes_the_voltage_of_its_base_voltage():
    graph = extract()

    assert graph.nodes["TN4"].nominal_kv == 132.0
    assert graph.nodes["TN1"].nominal_kv == 400.0


def test_a_connectivity_node_takes_its_voltage_from_its_voltage_level():
    graph = extract("node")

    assert graph.nodes["CN4"].nominal_kv == 132.0
    assert graph.nodes["CN1a"].nominal_kv == 400.0


def test_a_substation_takes_its_highest_voltage_level():
    graph = extract("substation")

    assert graph.nodes["S3"].nominal_kv == 400.0


def test_a_node_knows_its_containers_innermost_first():
    graph = extract()

    chain = [(c.kind, c.id) for c in graph.nodes["TN4"].containers]
    assert chain == [
        ("VoltageLevel", "VL3b"),
        ("Substation", "S3"),
        ("SubGeographicalRegion", "sgr"),
        ("GeographicalRegion", "reg"),
    ]
    assert graph.nodes["TN4"].substation.name == "Station 3"


def test_a_substation_node_carries_its_regions():
    graph = extract("substation")

    assert [c.kind for c in graph.nodes["S1"].containers] == [
        "Substation",
        "SubGeographicalRegion",
        "GeographicalRegion",
    ]


def test_node_names_fall_back_to_the_id_when_the_model_gives_none(make_store):
    repo = CIMRepository(make_store(sample_cim_graph()))

    graph = GridGraph.from_repository(repo, level="node")

    # CN_1 and CN_2 have no mRID, so the URI identifies them.
    assert set(graph.nodes) == {"http://grid/CN_1", "http://grid/CN_2"}
    assert graph.nodes["http://grid/CN_1"].name == "NIDAROS_BUS"


# ======================================================
# Classes the tables do not know
# ======================================================


def test_an_unlisted_switch_class_is_found_through_the_ontology():
    graph = extract("node", ontology=True)

    assert graph.branches["CB9"].kind == "switch"
    assert graph.branches["CB9"].class_name == "CustomBreaker"


def test_an_unknown_class_with_no_matching_ancestor_is_left_out():
    graph = extract(ontology=True)

    assert "MYS" not in graph.branches
    assert "MYS" not in graph.attachments


def test_equipment_keeps_its_own_class_when_its_parent_class_is_also_used():
    """A query for EnergyConsumer also finds ConformLoads; each keeps its class."""
    from rdflib import Literal, URIRef

    from ...fixtures.graphs import CIM, MINI, RDF_TYPE

    graph = mini_grid_graph(ontology=True)
    consumer = URIRef(f"{MINI}EC2")
    terminal = URIRef(f"{MINI}EC2.T1")
    for triple in (
        (consumer, URIRef(RDF_TYPE), URIRef(f"{CIM}EnergyConsumer")),
        (consumer, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("EC2")),
        (terminal, URIRef(RDF_TYPE), URIRef(f"{CIM}Terminal")),
        (terminal, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("EC2.T1")),
        (terminal, URIRef(f"{CIM}Terminal.ConductingEquipment"), consumer),
        (terminal, URIRef(f"{CIM}Terminal.ConnectivityNode"), URIRef(f"{MINI}CN2")),
        (terminal, URIRef(f"{CIM}Terminal.TopologicalNode"), URIRef(f"{MINI}TN2")),
    ):
        graph.add(triple)
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    drawn = GridGraph.from_repository(repo)

    assert drawn.attachments["LD4"].class_name == "ConformLoad"
    assert drawn.attachments["EC2"].class_name == "EnergyConsumer"
    assert len(drawn.attachments) == 4


def test_without_an_ontology_unlisted_classes_are_left_out():
    """A repository loaded without RDFS still draws everything the table covers."""
    graph = extract()

    assert {"L12", "T3"} <= set(graph.branches)


# ======================================================
# The toy model
# ======================================================


def test_the_toy_model_extracts_to_four_nodes_and_three_lines():
    graph = GridGraph.from_repository(load_toy())

    assert graph.level == "node"
    assert len(graph) == 4
    assert {b.name for b in graph.branches.values()} == {
        "NORTH-SOUTH-1",
        "NORTH-SOUTH-2",
        "SOUTH-TIE-LINE",
    }


def test_the_toy_branches_take_their_voltage_from_the_base_voltage():
    graph = GridGraph.from_repository(load_toy())

    assert {b.nominal_kv for b in graph.branches.values()} == {400.0}


def test_a_node_without_voltage_borrows_it_from_the_equipment_on_it():
    graph = GridGraph.from_repository(load_toy())

    assert {n.nominal_kv for n in graph.nodes.values()} == {400.0}


# ======================================================
# Models that do not look like the mini grid
# ======================================================

CIM = "http://iec.ch/TC57/CIM100#"
GRID = "http://grid/x/"


def tiny_repository(make_store, triples) -> CIMRepository:
    """A repository over ``(subject, predicate, object)`` strings under CIM100."""
    from ...fixtures.graphs import graph_from_triples

    full = [
        (
            f"{GRID}{s}",
            p if p.startswith("http") else f"{CIM}{p}",
            f"{GRID}{o[1:]}" if o.startswith("@") else o,
        )
        for s, p, o in triples
    ]
    return CIMRepository(make_store(graph_from_triples(full)))


def two_nodes_and_a_breaker(open_value: str, container: str = "VL1"):
    rdf_type = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
    rows = [
        ("S1", rdf_type, f"{CIM}Substation"),
        ("S1", "IdentifiedObject.mRID", "S1"),
        ("VL1", rdf_type, f"{CIM}VoltageLevel"),
        ("VL1", "IdentifiedObject.mRID", "VL1"),
        ("VL1", "VoltageLevel.Substation", "@S1"),
        ("SW", rdf_type, f"{CIM}Breaker"),
        ("SW", "IdentifiedObject.mRID", "SW"),
        ("SW", "Switch.open", open_value),
    ]
    for node in ("n1", "n2"):
        rows += [
            (node, rdf_type, f"{CIM}ConnectivityNode"),
            (node, "IdentifiedObject.mRID", node),
            (node, "ConnectivityNode.ConnectivityNodeContainer", f"@{container}"),
        ]
    for sequence, node in ((1, "n1"), (2, "n2")):
        terminal = f"t{sequence}"
        rows += [
            (terminal, rdf_type, f"{CIM}Terminal"),
            (terminal, "IdentifiedObject.mRID", terminal),
            (terminal, "Terminal.ConductingEquipment", "@SW"),
            (terminal, "Terminal.ConnectivityNode", f"@{node}"),
            (terminal, "ACDCTerminal.sequenceNumber", str(sequence)),
        ]
    return rows


@pytest.mark.parametrize(
    ("text", "closed"), [("true", False), ("false", True), ("1", False)]
)
def test_a_switch_state_written_as_text_is_understood(make_store, text, closed):
    """CIM/XML without an ontology gives every value as a string."""
    repo = tiny_repository(make_store, two_nodes_and_a_breaker(text))

    graph = GridGraph.from_repository(repo, level="node")

    assert graph.branches["SW"].closed is closed


def test_a_model_with_only_substations_extracts_at_the_substation_level(make_store):
    rdf_type = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
    repo = tiny_repository(
        make_store,
        [("S1", rdf_type, f"{CIM}Substation"), ("S1", "IdentifiedObject.mRID", "S1")],
    )

    graph = GridGraph.from_repository(repo)

    assert graph.level == "substation"
    assert len(graph) == 0


def test_a_node_whose_container_is_the_substation_itself_is_found_there(make_store):
    repo = tiny_repository(make_store, two_nodes_and_a_breaker("false", container="S1"))

    graph = GridGraph.from_repository(repo, level="substation")

    assert graph.nodes["S1"].substation.id == "S1"
    assert set(graph.nodes) == {"S1"}


# ======================================================
# Topological islands
# ======================================================


def test_a_node_in_an_island_has_it_as_a_container():
    graph = extract()

    island = graph.nodes["TN1"].container("TopologicalIsland")
    assert (island.id, island.name) == ("ISL", "Main island")


def test_a_node_outside_every_island_has_none():
    assert extract().nodes["TN4"].container("TopologicalIsland") is None


def test_the_island_comes_after_the_geographic_containers():
    kinds = [c.kind for c in extract().nodes["TN1"].containers]

    assert kinds == [
        "VoltageLevel",
        "Substation",
        "SubGeographicalRegion",
        "GeographicalRegion",
        "TopologicalIsland",
    ]


def test_a_connectivity_node_takes_the_island_of_its_topological_node():
    graph = extract("node")

    assert graph.nodes["CN1a"].container("TopologicalIsland").id == "ISL"
    assert graph.nodes["CN4"].container("TopologicalIsland") is None


def test_the_island_resolves_to_its_members():
    assert extract().resolve("ISL") == {"TN1", "TN2", "TN3"}
