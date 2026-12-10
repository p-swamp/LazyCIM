import pytest
from rdflib import Literal, URIRef

from lazycim._rdf import Term
from lazycim.history import DEFAULT_GRAPH, expand_wildcards, quad

from ...fixtures.named_graphs import DatasetSparqlBackend, cgmes_dataset, model_graph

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
