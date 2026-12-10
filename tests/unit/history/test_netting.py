import pytest
from rdflib import BNode, Literal, URIRef
from rdflib.namespace import XSD

from lazycim import GraphLayout
from lazycim._rdf import Term
from lazycim.history import (
    DEFAULT_GRAPH,
    ChangeSet,
    changeset_from_operations,
    exact_changeset,
    expand_wildcards,
    net_changeset,
    quad,
)

from ...fixtures.named_graphs import (
    DatasetSparqlBackend,
    cgmes_dataset,
    model_graph,
    oxigraph_copy,
)

CIM = "http://iec.ch/TC57/CIM100#"
EQ, SSH = model_graph("EQ"), model_graph("SSH")
DATA = (EQ, SSH)
A, B = "urn:uuid:a", "urn:uuid:b"
NAME, REF = f"{CIM}IdentifiedObject.name", f"{CIM}Terminal.ConductingEquipment"


def fake_query(rows):
    sent: list[str] = []

    def query(sparql: str):
        sent.append(sparql)
        return rows

    return query, sent


def test_without_wildcards_nothing_is_asked():
    query, sent = fake_query([])

    out = expand_wildcards([("add", (A, NAME, "A", EQ))], query, None)

    assert out == [("add", quad(A, NAME, Literal("A"), EQ))]
    assert sent == []


def test_a_wildcard_is_replaced_in_place_by_what_the_store_holds():
    rows = [
        {"s": URIRef(B), "p": URIRef(NAME), "o": Literal("B"), "g": URIRef(EQ)},
        {"s": URIRef(A), "p": URIRef(REF), "o": URIRef(B), "g": URIRef(EQ)},
    ]
    query, sent = fake_query(rows)

    out = expand_wildcards(
        [
            ("add", (A, NAME, "A", EQ)),
            ("remove", (B, None, None, DATA)),
            ("remove", (None, None, B, DATA)),
            ("add", (A, NAME, "A2", EQ)),
        ],
        query,
        None,
    )

    assert out == [
        ("add", quad(A, NAME, Literal("A"), EQ)),
        ("remove", quad(B, NAME, Literal("B"), EQ)),
        ("remove", quad(A, REF, URIRef(B), EQ)),
        ("add", quad(A, NAME, Literal("A2"), EQ)),
    ]
    assert len(sent) == 1
    assert f"VALUES ?g {{ <{EQ}> <{SSH}> }}" in sent[0]


def test_a_wildcard_also_removes_what_the_same_commit_added():
    query, _sent = fake_query([])

    out = expand_wildcards(
        [("add", (A, REF, URIRef(B), EQ)), ("remove", (None, None, B, DATA))],
        query,
        None,
    )

    assert out == [
        ("add", quad(A, REF, URIRef(B), EQ)),
        ("remove", quad(A, REF, URIRef(B), EQ)),
    ]


def test_wildcards_are_asked_in_chunks_of_a_thousand():
    query, sent = fake_query([])
    operations = [("remove", (f"urn:uuid:{i}", None, None, DATA)) for i in range(1001)]

    expand_wildcards(operations, query, None)

    assert len(sent) == 2


def test_the_default_graph_is_asked_without_graph():
    rows = [{"s": URIRef(B), "p": URIRef(NAME), "o": Literal("B")}]
    query, sent = fake_query(rows)

    out = expand_wildcards([("remove", (B, None, None, (DEFAULT_GRAPH,)))], query, None)

    assert out == [("remove", quad(B, NAME, Literal("B"), DEFAULT_GRAPH))]
    assert "GRAPH" not in sent[0]


@pytest.mark.parametrize("union", [True, False])
def test_the_query_runs_on_a_real_store(union):
    backend = DatasetSparqlBackend(cgmes_dataset(union=union))

    def query(sparql):
        return [
            {k: Term.from_binding(v).to_rdflib() for k, v in row.items()}
            for row in backend.execute(sparql)["results"]["bindings"]
        ]

    breaker = "urn:cim#_4a000000-0000-4000-8000-000000000001"
    out = expand_wildcards([("remove", (breaker, None, None, DATA))], query, None)

    assert {q[3] for _k, q in out} == {EQ, SSH}
    assert all(q[0] == breaker for _k, q in out)


OPEN = f"{CIM}Switch.open"
OLD, NEW = quad(A, OPEN, Literal("false"), SSH), quad(A, OPEN, Literal("true"), SSH)
GUESS = quad(A, OPEN, Literal(False), SSH)
LAYOUT = GraphLayout(model={"EQ": EQ, "SSH": SSH})


def presence(*present_indexes):
    return fake_query([{"i": Literal(i)} for i in present_indexes])


def test_a_present_removal_and_an_absent_addition_net_to_a_modification():
    query, sent = presence(0)

    cs = net_changeset([("remove", OLD), ("add", NEW)], query, LAYOUT)

    assert cs == ChangeSet.from_quads([NEW], [OLD], LAYOUT)
    assert "VALUES (?i ?s ?p ?o ?g)" in sent[0]


def test_removals_of_values_that_never_existed_vanish():
    query, _ = presence(0)

    cs = net_changeset(
        [("remove", OLD), ("remove", GUESS), ("add", NEW)], query, LAYOUT
    )

    assert cs.deltas["SSH"].removed == frozenset({OLD})


@pytest.mark.parametrize(
    ("operations", "present"),
    [
        ([("add", NEW), ("remove", NEW)], ()),
        ([("remove", OLD), ("add", OLD)], (0,)),
        ([("add", OLD)], (0,)),
    ],
    ids=["add-then-remove", "remove-then-add", "add-present"],
)
def test_a_round_trip_or_a_no_op_nets_to_nothing(operations, present):
    query, _ = presence(*present)

    assert net_changeset(operations, query, LAYOUT).is_empty()


def test_each_distinct_quad_is_asked_once_in_chunks_of_a_thousand():
    query, sent = presence()
    quads = [quad(f"urn:uuid:{i}", OPEN, Literal("x"), SSH) for i in range(1001)]

    net_changeset([("add", q) for q in quads] + [("add", quads[0])], query, LAYOUT)

    assert len(sent) == 2


@pytest.mark.parametrize("store", ["rdflib", "oxigraph"])
def test_a_non_canonical_removal_is_present_on_every_store(store):
    if store == "oxigraph":
        pytest.importorskip("pyoxigraph", reason="needs the 'oxigraph' extra")
    dataset = cgmes_dataset(union=False)
    backend = (
        DatasetSparqlBackend(dataset) if store == "rdflib" else oxigraph_copy(dataset)
    )
    stored = Literal("0.050", datatype=XSD.double, normalize=False)
    backend.update(
        f"INSERT DATA {{ GRAPH <{SSH}> {{ <{A}> <{OPEN}> {stored.n3()} }} }}"
    )

    def query(sparql):
        return [
            {k: Term.from_binding(v).to_rdflib() for k, v in row.items()}
            for row in backend.execute(sparql)["results"]["bindings"]
        ]

    removed = quad(A, OPEN, stored, SSH)
    cs = net_changeset([("remove", removed)], query, LAYOUT)

    assert cs.deltas["SSH"].removed == frozenset({removed})


def test_the_fast_path_assumes_removals_existed_and_additions_did_not():
    cs = changeset_from_operations(
        [
            ("remove", (A, OPEN, Literal("false"), SSH)),
            ("add", (A, OPEN, Literal("true"), SSH)),
        ],
        LAYOUT,
    )

    assert cs == ChangeSet.from_quads([NEW], [OLD], LAYOUT)


def test_the_fast_path_expands_wildcards_over_known_and_in_flight_quads():
    known_name = quad(B, NAME, Literal("B"), EQ)

    cs = changeset_from_operations(
        [
            ("add", (A, REF, URIRef(B), EQ)),
            ("remove", (B, None, None, DATA)),
            ("remove", (None, None, B, DATA)),
        ],
        LAYOUT,
        known=[known_name],
    )

    assert cs == ChangeSet.from_quads([], [known_name], LAYOUT)


def test_an_object_created_and_deleted_in_one_commit_is_no_change():
    cs = changeset_from_operations(
        [("add", (A, NAME, "A", EQ)), ("remove", (A, None, None, DATA))], LAYOUT
    )

    assert cs.is_empty()


def test_what_a_wildcard_read_from_the_store_is_not_asked_about_again():
    stored = {"s": URIRef(B), "p": URIRef(NAME), "o": Literal("B"), "g": URIRef(EQ)}
    sent: list[str] = []

    def query(sparql):
        sent.append(sparql)
        return [] if "VALUES (?i" in sparql else [stored]

    cs = exact_changeset([("remove", (B, None, None, DATA))], query, LAYOUT)

    assert cs == ChangeSet.from_quads([], [quad(B, NAME, Literal("B"), EQ)], LAYOUT)
    assert len(sent) == 1


def test_a_blank_node_is_never_asked_about():
    query, sent = presence()
    note = quad(A, NAME, BNode("note"), EQ)

    cs = net_changeset([("remove", note), ("add", NEW)], query, LAYOUT)

    assert cs == ChangeSet.from_quads([NEW], [note], LAYOUT)
    assert "_:note" not in sent[0]
