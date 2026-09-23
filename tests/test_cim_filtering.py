"""Public behavior tests for LazyCIM graph filtering."""

from typing import Any

import pytest
from rdflib import Graph, Literal, URIRef

from p_swamp.cim import CIMRepository, F, L
from p_swamp.cim.constants import RDF_TYPE

CIM = "http://iec.ch/TC57/CIM100#"
TOPOLOGY_URI = "http://grid/topology"
ARENDAL_URI = "http://grid/cn-arendal"
OSLO_URI = "http://grid/cn-oslo"
KRISTIANSAND_URI = "http://grid/cn-kristiansand"
TERMINAL_A1_URI = "http://grid/terminal-a1"
TERMINAL_A2_URI = "http://grid/terminal-a2"
TERMINAL_O1_URI = "http://grid/terminal-o1"


class CountingRDFStore:
    """Small RDFLib-backed store that records backend executions."""

    def __init__(self, graph: Graph) -> None:
        self.graph = graph
        self.query_count = 0

    def execute(self, query: str) -> dict[str, Any]:
        self.query_count += 1
        result = self.graph.query(query)
        variables = [str(variable) for variable in result.vars]
        bindings = []

        for row in result:
            binding = {}
            for variable, value in zip(variables, row):
                if value is not None:
                    binding[variable] = {"value": str(value)}
            bindings.append(binding)

        return {"head": {"vars": variables}, "results": {"bindings": bindings}}


@pytest.fixture
def topology_repository() -> tuple[CIMRepository, CountingRDFStore]:
    """Repository containing a topology with two connectivity nodes."""
    graph = Graph()
    rdf_type = URIRef(RDF_TYPE)
    topology = URIRef(TOPOLOGY_URI)
    arendal = URIRef(ARENDAL_URI)
    oslo = URIRef(OSLO_URI)
    kristiansand = URIRef(KRISTIANSAND_URI)
    terminal_a1 = URIRef(TERMINAL_A1_URI)
    terminal_a2 = URIRef(TERMINAL_A2_URI)
    terminal_o1 = URIRef(TERMINAL_O1_URI)
    line = URIRef("http://grid/line-1")
    base_voltage = URIRef("http://grid/base-voltage-300")

    graph.add((topology, rdf_type, URIRef(f"{CIM}TopologicalIsland")))
    graph.add((topology, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("TOPO-1")))
    graph.add((topology, URIRef(f"{CIM}TopologicalIsland.ConnectivityNodes"), arendal))
    graph.add((topology, URIRef(f"{CIM}TopologicalIsland.ConnectivityNodes"), oslo))
    graph.add(
        (topology, URIRef(f"{CIM}TopologicalIsland.ConnectivityNodes"), kristiansand)
    )
    graph.add((arendal, rdf_type, URIRef(f"{CIM}ConnectivityNode")))
    graph.add((arendal, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("CN-ARENDAL")))
    graph.add(
        (arendal, URIRef(f"{CIM}IdentifiedObject.name"), Literal("ARENDAL CN 002"))
    )
    graph.add((oslo, rdf_type, URIRef(f"{CIM}ConnectivityNode")))
    graph.add((oslo, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("CN-OSLO")))
    graph.add((oslo, URIRef(f"{CIM}IdentifiedObject.name"), Literal("OSLO CN 001")))
    graph.add((kristiansand, rdf_type, URIRef(f"{CIM}ConnectivityNode")))
    graph.add(
        (
            kristiansand,
            URIRef(f"{CIM}IdentifiedObject.mRID"),
            Literal("CN-KRISTIANSAND"),
        )
    )
    graph.add(
        (
            kristiansand,
            URIRef(f"{CIM}IdentifiedObject.name"),
            Literal("KRISTIANSAND CN 003"),
        )
    )
    graph.add((line, rdf_type, URIRef(f"{CIM}ACLineSegment")))
    graph.add((line, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("LINE-1")))
    graph.add((line, URIRef(f"{CIM}IdentifiedObject.name"), Literal("ARENDAL LINE")))
    graph.add((line, URIRef(f"{CIM}ConductingEquipment.BaseVoltage"), base_voltage))
    graph.add((base_voltage, rdf_type, URIRef(f"{CIM}BaseVoltage")))
    graph.add((base_voltage, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("BV-300")))
    graph.add((base_voltage, URIRef(f"{CIM}BaseVoltage.nominalVoltage"), Literal(300)))

    for terminal, node, sequence_number, mrid in (
        (terminal_a1, arendal, 1, "TERM-A1"),
        (terminal_a2, arendal, 2, "TERM-A2"),
        (terminal_o1, oslo, 1, "TERM-O1"),
    ):
        graph.add((terminal, rdf_type, URIRef(f"{CIM}Terminal")))
        graph.add((terminal, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal(mrid)))
        graph.add((terminal, URIRef(f"{CIM}Terminal.ConnectivityNode"), node))
        graph.add((terminal, URIRef(f"{CIM}Terminal.ConductingEquipment"), line))
        graph.add(
            (
                terminal,
                URIRef(f"{CIM}ACDCTerminal.sequenceNumber"),
                Literal(sequence_number),
            )
        )

    graph.add((terminal_a1, URIRef(f"{CIM}ACDCTerminal.connected"), Literal("true")))
    graph.add((terminal_a2, URIRef(f"{CIM}ACDCTerminal.connected"), Literal("false")))
    graph.add((terminal_o1, URIRef(f"{CIM}ACDCTerminal.connected"), Literal("false")))

    store = CountingRDFStore(graph)
    return CIMRepository(store), store


def test_query_construction_is_lazy(topology_repository) -> None:
    """Building a filter must not execute a new backend query."""
    repository, store = topology_repository
    topology = repository.from_mRID("TOPO-1")
    queries_before_filter = store.query_count

    query = topology.ConnectivityNodes.where(F.name.contains("ARENDAL"))

    assert store.query_count == queries_before_filter
    assert query.all()[0].name == "ARENDAL CN 002"
    assert store.query_count > queries_before_filter


def test_query_filters_relationship_collection(topology_repository) -> None:
    """A scalar expression filters the related CIM resources."""
    repository, _ = topology_repository
    topology = repository.from_mRID("TOPO-1")

    results = topology.ConnectivityNodes.where(F.name == "ARENDAL CN 002").all()

    assert [result.uri for result in results] == [ARENDAL_URI]


def test_string_and_logical_filters(topology_repository) -> None:
    """String predicates and boolean expression trees filter one collection."""
    repository, _ = topology_repository
    topology = repository.from_mRID("TOPO-1")

    results = topology.ConnectivityNodes.where(
        (F.name.startswith("ARENDAL") | F.name.startswith("KRISTIANSAND"))
        & ~F.name.endswith("001")
    ).all()

    assert {result.uri for result in results} == {ARENDAL_URI, KRISTIANSAND_URI}


def test_relationship_and_collection_filters(topology_repository) -> None:
    """Relationship paths use existential semantics and support collection operators."""
    repository, _ = topology_repository
    topology = repository.from_mRID("TOPO-1")

    sequence_one = topology.ConnectivityNodes.where(
        F.Terminals.sequenceNumber == 1
    ).all()
    two_terminals = topology.ConnectivityNodes.where(F.Terminals.count >= 2).all()
    no_terminals = topology.ConnectivityNodes.where(~F.Terminals.has()).all()
    any_sequence_one = topology.ConnectivityNodes.where(
        F.Terminals.any(F.sequenceNumber == 1)
    ).all()

    assert {result.uri for result in sequence_one} == {ARENDAL_URI, OSLO_URI}
    assert [result.uri for result in two_terminals] == [ARENDAL_URI]
    assert [result.uri for result in no_terminals] == [KRISTIANSAND_URI]
    assert {result.uri for result in any_sequence_one} == {ARENDAL_URI, OSLO_URI}


def test_deep_relationship_filter(topology_repository) -> None:
    """A path can traverse reverse and forward CIM relationships in one predicate."""
    repository, _ = topology_repository
    topology = repository.from_mRID("TOPO-1")

    results = topology.ConnectivityNodes.where(
        F.Terminals.ConductingEquipment.BaseVoltage.nominalVoltage >= 300
    ).all()

    assert {result.uri for result in results} == {ARENDAL_URI, OSLO_URI}


def test_query_chaining_and_materializers(topology_repository) -> None:
    """Queries traverse relationships lazily and expose all materializers."""
    repository, _ = topology_repository
    topology = repository.from_mRID("TOPO-1")

    terminals = topology.ConnectivityNodes.where(
        F.name.contains("ARENDAL")
    ).Terminals.where(F.sequenceNumber == 1)

    assert terminals.exists()
    assert terminals.count() == 1
    assert terminals.first().uri == TERMINAL_A1_URI
    assert [result.uri for result in terminals.all()] == [TERMINAL_A1_URI]


def test_graph_class_entrypoint_is_lazy(topology_repository) -> None:
    """Building a class-rooted query does not execute backend work."""
    repository, store = topology_repository
    queries_before_query = store.query_count

    query = repository.query(L.ACLineSegments).where(F.name.contains("ARENDAL"))

    assert store.query_count == queries_before_query
    assert [result.uri for result in query.all()] == ["http://grid/line-1"]
    assert store.query_count > queries_before_query


def test_graph_class_entrypoint_accepts_singular_and_plural_aliases(
    topology_repository,
) -> None:
    """Singular and plural CIM class tokens refer to the same graph type."""
    repository, _ = topology_repository

    singular = repository.query(L.ACLineSegment).all()
    plural = repository.query(L.ACLineSegments).all()

    assert [result.uri for result in singular] == ["http://grid/line-1"]
    assert [result.uri for result in plural] == ["http://grid/line-1"]


def test_graph_class_entrypoint_can_constrain_namespace(topology_repository) -> None:
    """A namespace argument constrains the root rdf:type URI exactly."""
    repository, _ = topology_repository

    matching = repository.query(L.ACLineSegments, namespace=CIM).where(
        F.name.contains("ARENDAL")
    )
    mismatched = repository.query(
        L.ACLineSegments,
        namespace="http://example.invalid/CIM#",
    )

    assert [result.uri for result in matching.all()] == ["http://grid/line-1"]
    assert mismatched.all() == []


def test_graph_class_entrypoint_supports_relationship_filters(
    topology_repository,
) -> None:
    """Class-rooted queries reuse existing graph traversal filters."""
    repository, _ = topology_repository

    results = (
        repository.query(L.ConnectivityNodes)
        .where(F.Terminals.ConductingEquipment.BaseVoltage.nominalVoltage >= 300)
        .all()
    )

    assert {result.uri for result in results} == {ARENDAL_URI, OSLO_URI}


def test_graph_class_entrypoint_materializers(topology_repository) -> None:
    """Class-rooted queries expose the normal query materializers."""
    repository, _ = topology_repository
    query = repository.query(L.Terminals, namespace=CIM).where(F.sequenceNumber == 1)

    assert query.exists()
    assert query.count() == 2
    assert query.first().uri == TERMINAL_A1_URI
    assert {result.uri for result in query.all()} == {TERMINAL_A1_URI, TERMINAL_O1_URI}


def test_namespaced_query_uses_concrete_predicates(topology_repository) -> None:
    """Known namespaces avoid string-filtered predicate scans."""
    repository, _ = topology_repository
    query = repository.query(L.ConnectivityNodes, namespace=CIM).where(
        F.Terminals.connected == True
    )

    patterns, _ = query._compile_plan()

    assert f"<{CIM}ConnectivityNode>" in patterns
    assert f"<{CIM}Terminal.ConnectivityNode>" in patterns
    assert f"<{CIM}ACDCTerminal.connected>" in patterns
    assert "Terminal.ConductingEquipment" not in patterns
    assert "STRENDS" not in patterns
    assert "CONTAINS" not in patterns


def test_namespaced_predicate_catalog_is_cached(topology_repository) -> None:
    """Repeated namespaced queries reuse discovered predicates."""
    repository, store = topology_repository
    query = repository.query(L.ConnectivityNodes, namespace=CIM).where(
        F.Terminals.connected == True
    )

    query._compile_plan()
    queries_after_first_compile = store.query_count
    query._compile_plan()

    assert queries_after_first_compile == 1
    assert store.query_count == queries_after_first_compile


def test_boolean_filter_matches_lexically_serialized_cim_values(
    topology_repository,
) -> None:
    """Boolean filters work when a CIM profile serializes true or false as text."""
    repository, _ = topology_repository
    node = repository.from_uri(ARENDAL_URI)

    results = node.Terminals.where(F.connected == True).all()

    assert [result.uri for result in results] == [TERMINAL_A1_URI]


def test_filter_expressions_cannot_be_used_as_booleans() -> None:
    """Python boolean operators cannot silently discard part of a filter."""
    with pytest.raises(TypeError, match="truth value"):
        bool(F.name == "ARENDAL")


def test_any_requires_an_expression() -> None:
    """Collection any() rejects a path that lacks a predicate."""
    with pytest.raises(TypeError, match="expression"):
        F.Terminals.any(F.sequenceNumber)


def test_dataframe_explicit_projection_from_current_and_root(
    topology_repository,
) -> None:
    """DataFrame projections can combine current and root query-path objects."""
    repository, _ = topology_repository

    df = (
        repository.query(L.ConnectivityNodes, namespace=CIM)
        .where(F.name.contains("ARENDAL"))
        .Terminals.to_dataframe(
            terminal_mrid=F.mRID,
            terminal_sequence=F.sequenceNumber,
            node_mrid=F._root.mRID,
            line_mrid=F.ConductingEquipment,
        )
    )

    records = sorted(df.to_dict("records"), key=lambda row: row["terminal_mrid"])

    assert records == [
        {
            "terminal_mrid": "TERM-A1",
            "terminal_sequence": 1,
            "node_mrid": "CN-ARENDAL",
            "line_mrid": "LINE-1",
        },
        {
            "terminal_mrid": "TERM-A2",
            "terminal_sequence": 2,
            "node_mrid": "CN-ARENDAL",
            "line_mrid": "LINE-1",
        },
    ]


def test_dataframe_explicit_projection_uses_path_indices(topology_repository) -> None:
    """Path-index projections can reference every object in the query history."""
    repository, _ = topology_repository

    df = (
        repository.query(L.ConnectivityNodes, namespace=CIM)
        .where(F.mRID == "CN-ARENDAL")
        .Terminals.to_dataframe(
            indexed_terminal_mrid=F.Path(1).mRID,
            root_node_mrid=F.Path(0).mRID,
            terminal_mrid=F.Path(-1).mRID,
        )
    )

    records = sorted(df.to_dict("records"), key=lambda row: row["terminal_mrid"])

    assert records == [
        {
            "indexed_terminal_mrid": "TERM-A1",
            "root_node_mrid": "CN-ARENDAL",
            "terminal_mrid": "TERM-A1",
        },
        {
            "indexed_terminal_mrid": "TERM-A2",
            "root_node_mrid": "CN-ARENDAL",
            "terminal_mrid": "TERM-A2",
        },
    ]


def test_dataframe_flattens_cim_objects_and_lists_to_mrids(
    topology_repository,
) -> None:
    """CIM object references are represented by mRID values in DataFrames."""
    repository, _ = topology_repository

    df = (
        repository.query(L.ConnectivityNodes, namespace=CIM)
        .where(F.mRID == "CN-ARENDAL")
        .to_dataframe(node_mrid=F.mRID, terminals=F.Terminals)
    )

    record = df.to_dict("records")[0]

    assert record["node_mrid"] == "CN-ARENDAL"
    assert sorted(record["terminals"]) == ["TERM-A1", "TERM-A2"]


def test_dataframe_projects_cim_class_name_and_uri(topology_repository) -> None:
    """`cim_class`/`cim_class_uri` project the resolved object's RDF type."""
    repository, _ = topology_repository

    df = (
        repository.query(L.ConnectivityNodes, namespace=CIM)
        .where(F.mRID == "CN-ARENDAL")
        .to_dataframe(
            node_class=F.cim_class,
            node_class_uri=F.cim_class_uri,
            terminal_class=F.Terminals.cim_class,
            equipment_class=F.Terminals.ConductingEquipment.cim_class,
            equipment_class_uri=F.Terminals.ConductingEquipment.cim_class_uri,
        )
    )

    record = df.to_dict("records")[0]

    assert record["node_class"] == "ConnectivityNode"
    assert record["node_class_uri"] == f"{CIM}ConnectivityNode"
    assert sorted(record["terminal_class"]) == ["Terminal", "Terminal"]
    assert sorted(record["equipment_class"]) == ["ACLineSegment", "ACLineSegment"]
    assert sorted(record["equipment_class_uri"]) == [
        f"{CIM}ACLineSegment",
        f"{CIM}ACLineSegment",
    ]


def test_dataframe_maps_paths_through_relationship_collections(
    topology_repository,
) -> None:
    """Explicit projections map fields across related CIM collections."""
    repository, _ = topology_repository

    df = repository.query(L.ACLineSegments, namespace=CIM).to_dataframe(
        line_mrid=F.mRID,
        connectivity_nodes=F.Terminal.ConnectivityNode,
    )

    assert df.to_dict("records") == [
        {
            "line_mrid": "LINE-1",
            "connectivity_nodes": ["CN-ARENDAL", "CN-ARENDAL", "CN-OSLO"],
        }
    ]


def test_dataframe_flat_maps_deep_relationship_collections(
    topology_repository,
) -> None:
    """Collection traversal remains flat across deeper relationship paths."""
    repository, _ = topology_repository
    arendal = repository.from_mRID("CN-ARENDAL")
    expected_nodes = [
        line_terminal.ConnectivityNode.mRID
        for node_terminal in arendal.Terminals
        for line_terminal in node_terminal.ConductingEquipment.Terminals
    ]

    df = (
        repository.query(L.ConnectivityNodes, namespace=CIM)
        .where(F.mRID == "CN-ARENDAL")
        .to_dataframe(
            connected_nodes=(F.Terminals.ConductingEquipment.Terminals.ConnectivityNode)
        )
    )

    assert df.to_dict("records") == [{"connected_nodes": expected_nodes}]


def test_dataframe_collection_paths_preserve_empty_and_missing_values(
    topology_repository,
) -> None:
    """Collection projections distinguish empty collections from missing links."""
    repository, store = topology_repository
    terminal_without_node = URIRef("http://grid/terminal-without-node")
    line = URIRef("http://grid/line-1")
    store.graph.add((terminal_without_node, URIRef(RDF_TYPE), URIRef(f"{CIM}Terminal")))
    store.graph.add(
        (
            terminal_without_node,
            URIRef(f"{CIM}IdentifiedObject.mRID"),
            Literal("TERM-WITHOUT-NODE"),
        )
    )
    store.graph.add(
        (
            terminal_without_node,
            URIRef(f"{CIM}Terminal.ConductingEquipment"),
            line,
        )
    )

    empty_df = (
        repository.query(L.ConnectivityNodes, namespace=CIM)
        .where(F.mRID == "CN-KRISTIANSAND")
        .to_dataframe(
            terminal_nodes=F.Terminals.ConnectivityNode,
            first_terminal_node=F.Terminals[0].ConnectivityNode,
        )
    )
    line_df = repository.query(L.ACLineSegments, namespace=CIM).to_dataframe(
        terminal_nodes=F.Terminals.ConnectivityNode
    )

    assert empty_df.to_dict("records") == [
        {"terminal_nodes": [], "first_terminal_node": None}
    ]
    assert line_df.to_dict("records")[0]["terminal_nodes"].count(None) == 1


def test_dataframe_projects_indexed_relationship_items(topology_repository) -> None:
    """Indexed paths select items using the existing LazyList order."""
    repository, _ = topology_repository
    line = repository.from_mRID("LINE-1")
    expected_nodes = [terminal.ConnectivityNode.mRID for terminal in line.Terminals]

    df = repository.query(L.ACLineSegments, namespace=CIM).to_dataframe(
        line_terminal1_cn=F.Terminal[0].ConnectivityNode,
        line_terminal2_cn=F.Terminal[1].ConnectivityNode,
        last_terminal_cn=F.Terminals[-1].ConnectivityNode,
        missing_terminal_cn=F.Terminal[99].ConnectivityNode,
    )

    assert df.to_dict("records") == [
        {
            "line_terminal1_cn": expected_nodes[0],
            "line_terminal2_cn": expected_nodes[1],
            "last_terminal_cn": expected_nodes[-1],
            "missing_terminal_cn": None,
        }
    ]


def test_dataframe_indexed_paths_compose_with_query_scope(topology_repository) -> None:
    """Relationship indexes remain distinct from F.Path query-scope indexes."""
    repository, _ = topology_repository
    arendal = repository.from_mRID("CN-ARENDAL")
    first_terminal_mrid = arendal.Terminals[0].mRID

    df = (
        repository.query(L.ConnectivityNodes, namespace=CIM)
        .where(F.mRID == "CN-ARENDAL")
        .Terminals.to_dataframe(
            terminal_mrid=F.mRID,
            root_first_terminal_mrid=F.Path(0).Terminals[0].mRID,
        )
    )

    assert set(df["terminal_mrid"]) == {"TERM-A1", "TERM-A2"}
    assert df["root_first_terminal_mrid"].tolist() == [
        first_terminal_mrid,
        first_terminal_mrid,
    ]


def test_indexed_path_validation(topology_repository) -> None:
    """Invalid and unsupported relationship indexes fail clearly."""
    repository, _ = topology_repository

    with pytest.raises(TypeError, match="integer"):
        F.Terminal["first"]

    with pytest.raises(TypeError, match="collection"):
        repository.query(L.ACLineSegments, namespace=CIM).to_dataframe(
            invalid=F.name[0]
        )

    with pytest.raises(ValueError, match="dataframe projections"):
        repository.query(L.ConnectivityNodes, namespace=CIM).where(
            F.Terminals[0].connected == True
        )


def test_dataframe_automatic_projection_includes_current_and_depth(
    topology_repository,
) -> None:
    """Automatic projection includes current fields and requested ancestors."""
    repository, _ = topology_repository

    df = (
        repository.query(L.ConnectivityNodes, namespace=CIM)
        .where(F.mRID == "CN-ARENDAL")
        .Terminals.to_dataframe(depth=1)
    )
    records = sorted(df.to_dict("records"), key=lambda row: row["mRID"])

    assert records[0]["mRID"] == "TERM-A1"
    assert records[0]["sequenceNumber"] == 1
    assert records[0]["ConnectivityNode"] == "CN-ARENDAL"
    assert records[0]["ConductingEquipment"] == "LINE-1"
    assert records[0]["root.mRID"] == "CN-ARENDAL"
    assert records[0]["root.name"] == "ARENDAL CN 002"


def test_dataframe_projection_validation(topology_repository) -> None:
    """Projection arguments fail early when they are not valid paths."""
    repository, _ = topology_repository
    query = repository.query(L.Terminals, namespace=CIM)

    with pytest.raises(TypeError, match="Path"):
        query.to_dataframe(name="mRID")

    with pytest.raises(ValueError, match="depth"):
        query.to_dataframe(depth=-1)

    with pytest.raises(ValueError, match="Path"):
        query.to_dataframe(root=F.Path(3).mRID)
