"""Golden tests for the SPARQL the query compiler emits.

Results tests prove a filter matches the right resources; these pin the
query text itself, so a change to it -- a lost FILTER, a variable bound in
one place and read in another, a namespaced hop falling back to a string
match -- shows up as a diff of the query rather than as a wrong answer on
some other graph. Whitespace is collapsed, and the namespace and the three
well-known IRIs are abbreviated, to keep the expectations readable.
"""

import pytest
from rdflib import Literal, URIRef

from lazycim import CIMRepository, F, L

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import CIM, TERMINAL_A1_URI, topology_graph

ABBREVIATIONS = {
    CIM: "cim:",
    "http://www.w3.org/1999/02/22-rdf-syntax-ns#type": "rdf:type",
    "http://www.w3.org/2001/XMLSchema#double": "xsd:double",
}


def plan_text(query) -> str:
    text = " ".join(query._compile_plan().patterns.split())
    for iri, short in ABBREVIATIONS.items():
        text = text.replace(iri, short)
    return text


def repository(namespace: str | None) -> CIMRepository:
    return CIMRepository(
        RecordingRDFStore(topology_graph()), default_namespace=namespace
    )


FILTERS = {
    "scalar": F.name == "A",
    "string": F.name.startswith("A"),
    "number": F.length > 1,
    "boolean": F.open == True,
    "deep": F.Terminals.ConductingEquipment.name == "A",
    "exists": F.Terminals.has(),
    "any": F.Terminals.any(F.name == "T"),
    "not": ~(F.name == "A"),
    "and": (F.name == "A") & (F.name == "B"),
    "or": (F.name == "A") | (F.name == "B"),
    "count": F.Terminals.count >= 2,
}

# With a namespace, the predicates the data states are bound directly, and a
# property it never states (length, open) is bound to an IRI nothing is stated
# with, so it matches nothing: it used to match any predicate ending in its name.
# Without one, names are matched by suffix, anchored at a separator.
NAMESPACED_ROOT = "?root <rdf:type> <cim:ConnectivityNode> ."
NAMESPACED = {
    "scalar": '?root <cim:IdentifiedObject.name> ?value_2 . FILTER(?value_2 = "A")',
    "string": '?root <cim:IdentifiedObject.name> ?value_2 . FILTER(STRSTARTS(STR(?value_2), "A"))',
    "number": "?root <urn:lazycim:no-match> ?value_2 . FILTER(<xsd:double>(?value_2) > 1)",
    "boolean": '?root <urn:lazycim:no-match> ?value_2 . FILTER(LCASE(STR(?value_2)) IN ("true", "1"))',
    "deep": '?node_1 a <cim:Terminal> . ?node_1 <cim:Terminal.ConnectivityNode> ?root . ?node_1 <cim:Terminal.ConductingEquipment> ?node_3 . ?node_3 <cim:IdentifiedObject.name> ?value_6 . FILTER(?value_6 = "A")',
    "exists": "FILTER EXISTS { ?node_1 a <cim:Terminal> . ?node_1 <cim:Terminal.ConnectivityNode> ?root . }",
    "any": 'FILTER EXISTS { ?node_1 a <cim:Terminal> . ?node_1 <cim:Terminal.ConnectivityNode> ?root . ?node_1 <cim:IdentifiedObject.name> ?value_4 . FILTER(?value_4 = "T") }',
    "not": 'FILTER NOT EXISTS { ?root <cim:IdentifiedObject.name> ?value_2 . FILTER(?value_2 = "A") }',
    "and": '{ ?root <cim:IdentifiedObject.name> ?value_2 . FILTER(?value_2 = "A") ?root <cim:IdentifiedObject.name> ?value_4 . FILTER(?value_4 = "B") }',
    "or": '{ { ?root <cim:IdentifiedObject.name> ?value_2 . FILTER(?value_2 = "A") } UNION { ?root <cim:IdentifiedObject.name> ?value_4 . FILTER(?value_4 = "B") } }',
    "count": "{ SELECT ?root WHERE { ?node_1 a <cim:Terminal> . ?node_1 <cim:Terminal.ConnectivityNode> ?root . } GROUP BY ?root HAVING(COUNT(DISTINCT ?node_1) >= 2) }",
}
UNNAMESPACED_ROOT = '?root <rdf:type> ?root_type_1 . FILTER( STRENDS(STR(?root_type_1), "#ConnectivityNode") || STRENDS(STR(?root_type_1), "/ConnectivityNode") )'
UNNAMESPACED = {
    "scalar": '?root ?property_2 ?value_3 . FILTER(STRENDS(STR(?property_2), ".name")) FILTER(?value_3 = "A")',
    "string": '?root ?property_2 ?value_3 . FILTER(STRENDS(STR(?property_2), ".name")) FILTER(STRSTARTS(STR(?value_3), "A"))',
    "number": '?root ?property_2 ?value_3 . FILTER(STRENDS(STR(?property_2), ".length")) FILTER(<xsd:double>(?value_3) > 1)',
    "boolean": '?root ?property_2 ?value_3 . FILTER(STRENDS(STR(?property_2), ".open")) FILTER(LCASE(STR(?value_3)) IN ("true", "1"))',
    "deep": '?node_2 a ?type_4 . ?node_2 ?predicate_3 ?root . FILTER(STRENDS(STR(?type_4), "#Terminal") || STRENDS(STR(?type_4), "/Terminal")) FILTER(CONTAINS(STR(?predicate_3), "#Terminal.") || CONTAINS(STR(?predicate_3), "/Terminal.")) ?node_2 ?predicate_6 ?node_5 . FILTER(STRENDS(STR(?predicate_6), ".ConductingEquipment")) ?node_5 ?property_7 ?value_8 . FILTER(STRENDS(STR(?property_7), ".name")) FILTER(?value_8 = "A")',
    "exists": 'FILTER EXISTS { ?node_2 a ?type_4 . ?node_2 ?predicate_3 ?root . FILTER(STRENDS(STR(?type_4), "#Terminal") || STRENDS(STR(?type_4), "/Terminal")) FILTER(CONTAINS(STR(?predicate_3), "#Terminal.") || CONTAINS(STR(?predicate_3), "/Terminal.")) }',
    "any": 'FILTER EXISTS { ?node_2 a ?type_4 . ?node_2 ?predicate_3 ?root . FILTER(STRENDS(STR(?type_4), "#Terminal") || STRENDS(STR(?type_4), "/Terminal")) FILTER(CONTAINS(STR(?predicate_3), "#Terminal.") || CONTAINS(STR(?predicate_3), "/Terminal.")) ?node_2 ?property_5 ?value_6 . FILTER(STRENDS(STR(?property_5), ".name")) FILTER(?value_6 = "T") }',
    "not": 'FILTER NOT EXISTS { ?root ?property_2 ?value_3 . FILTER(STRENDS(STR(?property_2), ".name")) FILTER(?value_3 = "A") }',
    "and": '{ ?root ?property_2 ?value_3 . FILTER(STRENDS(STR(?property_2), ".name")) FILTER(?value_3 = "A") ?root ?property_4 ?value_5 . FILTER(STRENDS(STR(?property_4), ".name")) FILTER(?value_5 = "B") }',
    "or": '{ { ?root ?property_2 ?value_3 . FILTER(STRENDS(STR(?property_2), ".name")) FILTER(?value_3 = "A") } UNION { ?root ?property_4 ?value_5 . FILTER(STRENDS(STR(?property_4), ".name")) FILTER(?value_5 = "B") } }',
    "count": '{ SELECT ?root WHERE { ?node_2 a ?type_4 . ?node_2 ?predicate_3 ?root . FILTER(STRENDS(STR(?type_4), "#Terminal") || STRENDS(STR(?type_4), "/Terminal")) FILTER(CONTAINS(STR(?predicate_3), "#Terminal.") || CONTAINS(STR(?predicate_3), "/Terminal.")) } GROUP BY ?root HAVING(COUNT(DISTINCT ?node_2) >= 2) }',
}


@pytest.mark.parametrize("case", FILTERS)
def test_a_namespaced_filter_binds_known_predicates(case):
    query = repository(CIM).query(L.ConnectivityNodes).where(FILTERS[case])

    assert plan_text(query) == f"{NAMESPACED_ROOT} {NAMESPACED[case]}"


@pytest.mark.parametrize("case", FILTERS)
def test_a_filter_without_a_namespace_matches_local_names(case):
    query = repository(None).query(L.ConnectivityNodes).where(FILTERS[case])

    assert plan_text(query) == f"{UNNAMESPACED_ROOT} {UNNAMESPACED[case]}"


@pytest.mark.parametrize(
    ("namespace", "expected", "result", "scopes"),
    [
        (
            CIM,
            (
                f"{NAMESPACED_ROOT} ?node_1 a <cim:Terminal> . "
                "?node_1 <cim:Terminal.ConnectivityNode> ?root ."
            ),
            "?node_1",
            ("?root", "?node_1"),
        ),
        (
            None,
            (
                f"{UNNAMESPACED_ROOT} ?node_2 a ?type_4 . ?node_2 ?predicate_3 ?root . "
                'FILTER(STRENDS(STR(?type_4), "#Terminal") || '
                'STRENDS(STR(?type_4), "/Terminal")) '
                'FILTER(CONTAINS(STR(?predicate_3), "#Terminal.") || '
                'CONTAINS(STR(?predicate_3), "/Terminal."))'
            ),
            "?node_2",
            ("?root", "?node_2"),
        ),
    ],
    ids=["namespaced", "unnamespaced"],
)
def test_a_traversal_moves_the_result_to_the_last_hop(
    namespace, expected, result, scopes
):
    query = repository(namespace).query(L.ConnectivityNodes).Terminals

    plan = query._compile_plan()
    assert plan_text(query) == expected
    assert plan.result_variable == result
    assert plan.scope_variables == scopes


def test_a_uri_rooted_query_binds_its_resources_with_values(topology_repository):
    repo, _ = topology_repository
    nodes = repo.from_mRID("TOPO-1").ConnectivityNodes

    assert plan_text(nodes.where(F.name == "A")) == (
        "VALUES ?root { <http://grid/cn-arendal> <http://grid/cn-oslo> "
        "<http://grid/cn-kristiansand> } ?root ?property_1 ?value_2 . "
        'FILTER(STRENDS(STR(?property_1), ".name")) FILTER(?value_2 = "A")'
    )


@pytest.fixture
def two_names() -> CIMRepository:
    """A namespaced repository where `name` is carried by two predicates."""
    graph = topology_graph()
    graph.add((URIRef(TERMINAL_A1_URI), URIRef(f"{CIM}Terminal.name"), Literal("T")))
    graph.add(
        (URIRef(TERMINAL_A1_URI), URIRef(f"{CIM}IdentifiedObject.name"), Literal("T0"))
    )
    return CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)


NAMES = "VALUES ?property_1 { <cim:IdentifiedObject.name> <cim:Terminal.name> }"


@pytest.mark.parametrize(
    ("root", "expression", "expected"),
    [
        (
            L.Terminals,
            F.name == "A",
            f'{NAMES} ?root ?property_1 ?value_2 . FILTER(?value_2 = "A")',
        ),
        (
            L.ConnectivityNodes,
            F.name.contains("A"),
            (
                "?root <cim:IdentifiedObject.name> ?value_2 . "
                'FILTER(CONTAINS(STR(?value_2), "A"))'
            ),
        ),
        (
            L.ConnectivityNodes,
            F.name.endswith("A"),
            '?root <cim:IdentifiedObject.name> ?value_2 . FILTER(STRENDS(STR(?value_2), "A"))',
        ),
        (
            L.ConnectivityNodes,
            F.Unknown.name == "A",
            (
                "?root <urn:lazycim:no-match> ?node_1 . "
                "VALUES ?property_3 { <cim:IdentifiedObject.name> <cim:Terminal.name> } "
                '?node_1 ?property_3 ?value_4 . FILTER(?value_4 = "A")'
            ),
        ),
        (
            L.Terminals,
            F.ConductingEquipment.BaseVoltage.nominalVoltage > 100,
            (
                "?root <cim:Terminal.ConductingEquipment> ?node_1 . "
                "?node_1 <cim:ConductingEquipment.BaseVoltage> ?node_3 . "
                "?node_3 <cim:BaseVoltage.nominalVoltage> ?value_6 . "
                "FILTER(<xsd:double>(?value_6) > 100)"
            ),
        ),
    ],
    ids=["several-predicates", "contains", "endswith", "unknown-hop", "two-hops"],
)
def test_namespaced_hops_bind_every_predicate_they_know(
    two_names, root, expression, expected
):
    query = two_names.query(root).where(expression)

    root_pattern = f"?root <rdf:type> <cim:{root.class_name}> ."
    assert plan_text(query) == f"{root_pattern} {expected}"
