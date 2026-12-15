"""Every query the repository sends passes through one place that scopes it.

``CIMRepository._dataset_clause`` returns the dataset clause (``FROM <g>``…)
for a query of a given kind; with nothing configured it is empty and the query
text is exactly what it always was. Named graphs and revision-pinned reads
build on this, so no query may bypass it.
"""

import pytest

from lazycim import CIMRepository, F, L

from ..conftest import RecordingRDFStore, set_literal
from ..fixtures.graphs import CIM, add_sample_ontology, sample_cim_graph

LINE_URI = "http://grid/Line_1"


@pytest.fixture
def store() -> RecordingRDFStore:
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    return RecordingRDFStore(graph)


@pytest.fixture
def repo(store) -> CIMRepository:
    return CIMRepository(store, default_namespace=CIM)


def workload(repo: CIMRepository, store: RecordingRDFStore) -> None:
    """Something of everything a reader and a writer do."""
    repo.query(L.ACLineSegments).count()
    lines = repo.query(L.ACLineSegments).all()
    repo.query(L.ACLineSegments).where(F.name == "nothing").all()
    for line in lines:
        for terminal in line.Terminals:
            terminal.ConnectivityNode.load()
    repo.from_mRID("LINE-NIDAROS-STJORDAL")
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)
    repo.refresh(repo.from_uri(LINE_URI))
    repo.change_token()
    repo.change_token(L.ACLineSegment)
    line = repo.from_uri(LINE_URI)
    line.r = 0.09
    repo.commit()


def test_with_no_dataset_the_queries_are_unchanged(repo, store):
    workload(repo, store)
    plain = without_history_probe(store.queries)

    fresh = RecordingRDFStore(store.graph)
    marked = CIMRepository(fresh, default_namespace=CIM)
    marked._dataset_clause = lambda kind, scope=None: ""
    workload(marked, fresh)

    assert without_history_probe(fresh.queries) == plain


def without_history_probe(queries: list[str]) -> list[str]:
    """The queries but the one asking, once and wherever the layout is first
    looked at, whether the store keeps a LazyCIM history."""
    probes = [q for q in queries if "urn:lazycim:history:meta" in q]
    assert len(probes) == 1
    return [q for q in queries if q not in probes]


def test_every_query_passes_through_the_dataset_clause(repo, store):
    repo._dataset_clause = lambda kind, scope=None: f"# dataset for {kind}\n"

    workload(repo, store)

    assert store.queries
    unscoped = [q for q in store.queries if "# dataset for " not in q]
    assert unscoped == []


def test_the_dataset_clause_is_told_what_the_query_is_for(repo, store):
    kinds: list[str] = []

    def clause(kind: str, scope: str | None = None) -> str:
        kinds.append(kind)
        return ""

    repo._dataset_clause = clause
    workload(repo, store)

    assert {"ontology", "plan", "instance"} <= set(kinds)
    assert len(kinds) == len(store.queries)
