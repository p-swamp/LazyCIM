"""Writing to a store that keeps each profile in its own named graph.

An edit replaces a value in the graph that holds it. A new value goes to the
graph of the profile whose vocabulary declares its predicate (the first in
CGMES order when several do), else to the layout's ``unowned`` graph, else it
is an ``UnownedPredicateError``. A new object is typed in every graph that
receives one of its values, as a CGMES file of each profile types it. A schema
graph is never written to, and nothing is written to the default graph.
"""

import pytest
from rdflib import Literal, URIRef

from lazycim import CIMRepository, GraphLayout, L, UnownedPredicateError
from lazycim.constants import RDF_TYPE

from ..fixtures.cgmes_mini import CIM
from ..fixtures.named_graphs import (
    DatasetSparqlBackend,
    cgmes_dataset,
    graph_triples,
    model_graph,
    schema_graph,
)

EQ, SSH, TP = model_graph("EQ"), model_graph("SSH"), model_graph("TP")
SCHEMAS = [schema_graph(k) for k in ("EQ", "SSH", "TP")]


def layout(**options) -> GraphLayout:
    return GraphLayout(
        model={k: model_graph(k) for k in ("EQ", "SSH", "TP")},
        schema={k: schema_graph(k) for k in ("EQ", "SSH", "TP")},
        **options,
    )


@pytest.fixture(params=[True, False], ids=["union", "no-union"])
def backend(request) -> DatasetSparqlBackend:
    return DatasetSparqlBackend(cgmes_dataset(union=request.param))


def make(backend, graphs=None) -> CIMRepository:
    return CIMRepository(backend, default_namespace=CIM, graphs=graphs or layout())


def stated(backend, graph, subject, predicate):
    return {
        o
        for s, p, o in graph_triples(backend.dataset, graph)
        if s == URIRef(subject) and p == URIRef(predicate)
    }


def subjects_in(backend, graph):
    return {s for s, _p, _o in graph_triples(backend.dataset, graph)}


def test_an_edit_replaces_the_value_in_the_graph_that_holds_it(backend):
    repo = make(backend)
    breaker = repo.query(L.Breakers).first()

    breaker.open = True
    repo.commit()

    assert stated(backend, SSH, breaker.uri, f"{CIM}Switch.open") == {Literal("true")}
    assert stated(backend, None, breaker.uri, f"{CIM}Switch.open") == set()


def test_a_new_object_writes_each_value_to_its_profiles_graph(backend):
    repo = make(backend)

    breaker = repo.L.Breaker(name="BRK-2", open=True)
    repo.commit()

    uri = breaker.uri
    assert stated(backend, EQ, uri, f"{CIM}IdentifiedObject.name") == {Literal("BRK-2")}
    assert stated(backend, SSH, uri, f"{CIM}Switch.open")
    assert stated(backend, TP, uri, f"{CIM}IdentifiedObject.name") == set()
    # Typed in each graph that holds one of its values, as each file types it.
    for graph in (EQ, SSH):
        assert stated(backend, graph, uri, RDF_TYPE) == {URIRef(f"{CIM}Breaker")}
    assert URIRef(uri) not in subjects_in(backend, TP)
    assert URIRef(uri) not in subjects_in(backend, None)


def test_a_value_whose_profile_has_no_graph_is_refused(backend):
    repo = make(backend, layout_without_tp())
    node = repo.query(L.ConnectivityNodes).first()

    node.TopologicalNode = node  # any reference: TP owns the predicate
    with pytest.raises(
        UnownedPredicateError, match=r"ConnectivityNode\.TopologicalNode"
    ):
        repo.commit()


def test_a_value_whose_profile_has_no_graph_goes_to_the_unowned_graph(backend):
    repo = make(backend, layout_without_tp(unowned="cgmes:model:EXT"))
    node = repo.query(L.ConnectivityNodes).first()

    node.TopologicalNode = node
    repo.commit()

    assert stated(
        backend, "cgmes:model:EXT", node.uri, f"{CIM}ConnectivityNode.TopologicalNode"
    ) == {URIRef(node.uri)}


def layout_without_tp(**options) -> GraphLayout:
    return GraphLayout(
        model={k: model_graph(k) for k in ("EQ", "SSH")},
        schema={k: schema_graph(k) for k in ("EQ", "SSH", "TP")},
        **options,
    )


def test_a_deleted_object_leaves_every_model_graph_and_no_schema_graph(backend):
    repo = make(backend)
    before = {g: graph_triples(backend.dataset, g) for g in SCHEMAS}
    breaker = repo.query(L.Breakers).first()

    breaker.delete()
    repo.commit()

    for graph in (EQ, SSH, TP):
        assert URIRef(breaker.uri) not in subjects_in(backend, graph)
    assert {g: graph_triples(backend.dataset, g) for g in SCHEMAS} == before


def test_every_update_names_its_graph_and_is_one_request(backend):
    repo = make(backend)
    breaker = repo.query(L.Breakers).first()

    breaker.open = True
    repo.commit()

    [update] = backend.updates
    assert "GRAPH <" in update
    assert "WITH" not in update.upper().split()
