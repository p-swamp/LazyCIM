"""Nordic44 kept the way a central grid-state graph keeps it: a graph per profile.

The unit tests in ``tests/unit/test_named_graphs.py`` pin the behaviour on the
mini exchange; these run it on a real model with the CGMES 3.0 vocabularies,
whose data uses the European extension namespace beside ``cim:``.
"""

from __future__ import annotations

import pytest
from rdflib import URIRef

from lazycim import CIMRepository, L

from ..fixtures.corpora import CorpusUnavailable, cgmes_rdfs_files, nordic44_files
from ..fixtures.named_graphs import (
    DatasetSparqlBackend,
    cgmes_dataset,
    graph_triples,
    model_graph,
)

CIM = "http://iec.ch/TC57/CIM100#"
OPEN = URIRef(f"{CIM}Switch.open")
PROFILES = ("EQ", "TP", "SSH", "SV", "GL")

pytestmark = pytest.mark.integration

no_union_not_yet = pytest.mark.xfail(
    reason="named graphs are not supported yet: without a union default graph "
    "nothing is read",
    strict=True,
)


@pytest.fixture(scope="module")
def corpus():
    try:
        files = {path.stem.rsplit("_", 1)[-1]: path for path in nordic44_files()}
        vocabularies = cgmes_rdfs_files()
    except CorpusUnavailable as error:
        pytest.skip(f"Nordic44 or the CGMES RDFS unavailable: {error}")
    return {keyword: files[keyword] for keyword in PROFILES}, vocabularies


@pytest.fixture(
    params=[
        pytest.param(True, id="union"),
        pytest.param(False, id="no-union", marks=no_union_not_yet),
    ]
)
def backend(request, corpus) -> DatasetSparqlBackend:
    model_files, vocabularies = corpus
    return DatasetSparqlBackend(
        cgmes_dataset(
            union=request.param,
            model_files=model_files,
            vocabulary_files=vocabularies,
        )
    )


@pytest.fixture
def repo(backend) -> CIMRepository:
    return CIMRepository(backend, default_namespace=CIM)


def test_every_breaker_and_its_state_is_read(repo):
    breakers = repo.query(L.Breakers).all()

    assert len(breakers) == 29
    assert {type(breaker.open) for breaker in breakers} == {bool}


@pytest.mark.xfail(
    reason="named graphs are not supported yet: an edit lands in the default graph",
    strict=True,
)
def test_flipping_a_breaker_leaves_one_value_in_its_ssh_graph(repo, backend):
    breaker = repo.query(L.Breakers).first()
    assert breaker is not None, "no breaker is visible"
    flipped = not breaker.open
    breaker.open = flipped
    repo.commit()

    def values(graph):
        return sorted(
            str(o)
            for s, p, o in graph_triples(backend.dataset, graph)
            if s == URIRef(breaker.uri) and p == OPEN
        )

    assert values(model_graph("SSH")) == [str(flipped).lower()]
    assert values(None) == []
