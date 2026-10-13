"""A store that keeps each CGMES profile in its own named graph.

The layout of a central grid-state graph: ``cgmes:model:EQ``, ``cgmes:model:SSH``
and so on for the data, ``cgmes:schema:<keyword>`` for the vocabularies. A
repository has to read it whether or not the server unions its graphs into the
default one, and a change has to land in the graph that holds the value it
replaces, with the schema graphs never written to.

The tests marked ``xfail(strict=True)`` pin what named-graph support must do and
does not do yet; each must start passing, and lose its mark, when it does.
"""

import pytest
from rdflib import URIRef

from lazycim import CIMRepository, L

from ..fixtures.cgmes_mini import CIM
from ..fixtures.named_graphs import (
    DatasetSparqlBackend,
    cgmes_dataset,
    graph_triples,
    model_graph,
    schema_graph,
)

SSH = model_graph("SSH")
SCHEMA_GRAPHS = [schema_graph(keyword) for keyword in ("EQ", "SSH", "TP")]
OPEN = URIRef(f"{CIM}Switch.open")

NOT_YET = "named graphs are not supported yet"
no_union_not_yet = pytest.mark.xfail(
    reason=f"{NOT_YET}: without a union default graph nothing is read",
    strict=True,
)


@pytest.fixture(
    params=[
        pytest.param(True, id="union"),
        pytest.param(False, id="no-union", marks=no_union_not_yet),
    ]
)
def union(request) -> bool:
    return request.param


@pytest.fixture
def backend(union) -> DatasetSparqlBackend:
    return DatasetSparqlBackend(cgmes_dataset(union=union))


@pytest.fixture
def repo(backend) -> CIMRepository:
    return CIMRepository(backend, default_namespace=CIM)


def flip_the_breaker(repo: CIMRepository) -> str:
    breaker = repo.query(L.Breakers).first()
    assert breaker is not None, "no breaker is visible"
    breaker.open = not breaker.open
    repo.commit()
    return breaker.uri


def open_values(backend: DatasetSparqlBackend, graph: str | None, subject: str):
    return sorted(
        str(o)
        for s, p, o in graph_triples(backend.dataset, graph)
        if s == URIRef(subject) and p == OPEN
    )


# ======================================================
# Reads
# ======================================================


def test_a_breaker_is_read_from_its_eq_and_ssh_graphs(repo):
    breaker = repo.query(L.Breakers).first()

    assert breaker is not None
    assert breaker.name == "BRK-1"
    assert breaker.open is False


# ======================================================
# Writes
# ======================================================


@pytest.mark.xfail(reason=f"{NOT_YET}: an edit lands in the default graph", strict=True)
def test_flipping_a_breaker_leaves_one_value_in_its_ssh_graph(repo, backend):
    subject = flip_the_breaker(repo)

    assert open_values(backend, SSH, subject) == ["true"]
    assert open_values(backend, None, subject) == []


def test_a_commit_leaves_every_schema_graph_unchanged(repo, backend):
    before = {g: graph_triples(backend.dataset, g) for g in SCHEMA_GRAPHS}

    flip_the_breaker(repo)

    assert {g: graph_triples(backend.dataset, g) for g in SCHEMA_GRAPHS} == before


@pytest.mark.xfail(reason=f"{NOT_YET}: updates name no graph", strict=True)
def test_every_update_names_its_graph_and_none_uses_with(repo, backend):
    flip_the_breaker(repo)

    assert backend.updates
    for update in backend.updates:
        assert "GRAPH <" in update
        assert "WITH" not in update.upper().split()


@pytest.mark.xfail(
    reason="a single-value commit sends a delete and an insert separately",
    strict=True,
)
def test_a_single_value_commit_is_one_update_request(repo, backend):
    flip_the_breaker(repo)

    assert len(backend.updates) == 1
