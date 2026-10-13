"""Reading a store that keeps each profile in its own named graph.

With ``graphs=`` a repository reads the model graphs of the layout, and the
vocabulary from its schema graphs, whether or not the server unions its graphs
into the default one. Every value it loads knows the graph it came from, which
is where an edit later replaces it.
"""

import pytest
from rdflib import Literal, URIRef

from lazycim import CIMRepository, GraphLayout, L

from ..fixtures.cgmes_mini import CIM
from ..fixtures.named_graphs import (
    DatasetSparqlBackend,
    cgmes_dataset,
    model_graph,
    schema_graph,
)

LAYOUT = GraphLayout(
    model={k: model_graph(k) for k in ("EQ", "SSH", "TP")},
    schema={k: schema_graph(k) for k in ("EQ", "SSH", "TP")},
)


@pytest.fixture(params=[True, False], ids=["union", "no-union"])
def backend(request) -> DatasetSparqlBackend:
    return DatasetSparqlBackend(cgmes_dataset(union=request.param))


@pytest.fixture
def repo(backend) -> CIMRepository:
    return CIMRepository(backend, default_namespace=CIM, graphs=LAYOUT)


def test_a_breaker_is_read_from_its_eq_and_ssh_graphs(repo):
    breaker = repo.query(L.Breakers).first()

    assert breaker is not None
    assert breaker.name == "BRK-1"
    assert breaker.open is False


def test_a_type_stated_in_two_graphs_is_one_object(repo):
    # Both EQ and SSH state that the breaker is a Breaker.
    assert repo.query(L.Breakers).count() == 1
    assert len(repo.query(L.Breakers).all()) == 1


def is_value_fetch(query: str) -> bool:
    return "GRAPH ?g { ?s ?p ?o" in query


def test_every_data_query_reads_the_model_graphs(repo, backend):
    repo.query(L.Breakers).first().open

    data = [
        q
        for q in backend.queries
        if "rdf-schema#domain" not in q and not is_value_fetch(q)
    ]
    assert data
    for query in data:
        assert f"FROM <{model_graph('SSH')}>" in query


def test_the_value_fetch_names_no_dataset(repo, backend):
    # A dataset clause makes Oxigraph several times slower on this query; the
    # graphs are told apart by ?g instead.
    repo.query(L.Breakers).first().open

    fetches = [q for q in backend.queries if is_value_fetch(q)]
    assert fetches
    for query in fetches:
        assert "FROM" not in query


def test_a_value_in_a_graph_outside_the_layout_is_not_loaded(backend):
    # Say an older revision of the breaker's state, kept beside the layout.
    subject = (
        CIMRepository(backend, default_namespace=CIM, graphs=LAYOUT)
        .query(L.Breakers)
        .first()
    )
    backend.dataset.graph(URIRef("urn:revision:old")).add(
        (URIRef(subject.uri), URIRef(f"{CIM}Switch.open"), Literal(True))
    )
    repo = CIMRepository(backend, default_namespace=CIM, graphs=LAYOUT)

    breaker = repo.query(L.Breakers).first()

    assert breaker.open is False
    [term] = breaker._terms[f"{CIM}Switch.open"]
    assert term.graph == model_graph("SSH")


def test_the_vocabulary_is_read_from_the_schema_graphs(repo, backend):
    repo.query(L.Breakers).first()

    schema = [q for q in backend.queries if "rdf-schema#domain" in q]
    assert schema
    for query in schema:
        assert f"FROM <{schema_graph('SSH')}>" in query
        assert f"FROM <{model_graph('SSH')}>" not in query


def test_a_loaded_value_knows_the_graph_it_came_from(repo):
    breaker = repo.query(L.Breakers).first()

    [term] = breaker._terms[f"{CIM}Switch.open"]
    assert term.graph == model_graph("SSH")
    [name] = breaker._terms[f"{CIM}IdentifiedObject.name"]
    assert name.graph == model_graph("EQ")


def test_the_layout_can_be_given_as_a_mapping(backend):
    repo = CIMRepository(
        backend,
        default_namespace=CIM,
        graphs={k: model_graph(k) for k in ("EQ", "SSH", "TP")},
    )

    assert repo.graphs == GraphLayout(
        model={k: model_graph(k) for k in ("EQ", "SSH", "TP")}
    )
    assert repo.query(L.Breakers).first().open is False


def test_discover_finds_the_layout_from_the_graph_names(backend):
    repo = CIMRepository(backend, default_namespace=CIM, graphs="discover")

    assert repo.query(L.Breakers).first().open is False
    assert repo.graphs == LAYOUT


def test_without_a_layout_the_queries_name_no_graph(backend):
    repo = CIMRepository(backend, default_namespace=CIM)

    repo.query(L.Breakers).count()

    assert repo.graphs is None
    assert not any("FROM <" in q for q in backend.queries)


def test_an_unknown_graphs_setting_is_a_value_error(backend):
    with pytest.raises(ValueError, match="graphs"):
        CIMRepository(backend, default_namespace=CIM, graphs="everything")
