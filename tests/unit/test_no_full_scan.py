"""No read the repository makes on its own walks every triple of the store.

A full scan costs time in proportion to the store, and every reader pays it:
about 9 s on a 445k-quad Oxigraph store for the first query. What a query
engine does for a scan is ask for every triple -- a lookup with subject,
predicate and object all left open -- so the store here counts those lookups.
A bounded query always fixes one of them: a class, a predicate, or the
subjects a VALUES block names.

Only the change probe without a scope reads every triple, by design: it is
the fingerprint of the whole store, asked for explicitly.
"""

import pytest
from rdflib import Graph

from lazycim import CIMRepository, F, L

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import CIM, add_sample_ontology, sample_cim_graph


class ScanCountingGraph(Graph):
    """An rdflib graph that counts the lookups leaving every position open."""

    def __init__(self) -> None:
        super().__init__()
        self.full_scans = 0

    def triples(self, triple, *args, **kwargs):
        subject, predicate, obj = triple
        if subject is None and predicate is None and obj is None:
            self.full_scans += 1
        return super().triples(triple, *args, **kwargs)


@pytest.fixture
def graph() -> ScanCountingGraph:
    graph = ScanCountingGraph()
    source = sample_cim_graph()
    add_sample_ontology(source)
    for triple in source:
        graph.add(triple)
    graph.full_scans = 0
    return graph


@pytest.fixture
def repo(graph) -> CIMRepository:
    return CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)


@pytest.mark.parametrize(
    "read",
    [
        pytest.param(lambda r: r.query(L.ACLineSegments).count(), id="count"),
        pytest.param(lambda r: r.query(L.ACLineSegments).all(), id="all"),
        pytest.param(
            lambda r: r.query(L.ACLineSegments).where(F.name == "x").all(),
            id="filter",
        ),
        pytest.param(
            lambda r: (
                r.query(L.ACLineSegments).where(F.Terminals.any(F.name == "x")).all()
            ),
            id="collection-hop",
        ),
        pytest.param(lambda r: r.from_mRID("LINE-NIDAROS-STJORDAL"), id="from-mrid"),
        pytest.param(
            lambda r: [
                t.ConnectivityNode.load()
                for line in r.query(L.ACLineSegments).all()
                for t in line.Terminals
            ],
            id="navigation",
        ),
        pytest.param(lambda r: r.change_token(L.ACLineSegment), id="scoped-probe"),
    ],
)
def test_a_read_never_scans_every_triple(repo, graph, read):
    read(repo)

    assert graph.full_scans == 0


def test_the_unscoped_change_probe_is_the_one_full_scan(repo, graph):
    repo.change_token()

    assert graph.full_scans >= 1
