import pytest

from lazycim import CIMRepository, L
from lazycim.history import HistoryConfig

from ...fixtures.cgmes_mini import CIM
from ...fixtures.history import LAYOUT, at, flip_breaker, history_repo, make_store

UNION_KINDS = ["dataset-union", "oxigraph-union"]


def many_snapshots(backend, n=5):
    repo = history_repo(
        backend, HistoryConfig(policy={"SSH": "snapshot", "EQ": "snapshot"})
    )
    for minute in range(1, n + 1):
        flip_breaker(repo)
        repo.commit(valid_time=at(minute))


def rows_to_load_the_breaker(backend) -> int:
    reader = CIMRepository(backend, default_namespace=CIM, graphs=LAYOUT)
    reader.reset_stats()
    breaker = reader.query(L.Breakers).first()
    breaker.open, breaker.name  # load both profiles' values
    return reader.stats.rows


@pytest.mark.parametrize("kind", UNION_KINDS)
def test_object_loads_read_no_more_rows_after_history(kind):
    fresh = rows_to_load_the_breaker(make_store(kind))
    backend = make_store(kind)
    many_snapshots(backend)

    assert rows_to_load_the_breaker(backend) == fresh


@pytest.mark.parametrize("kind", UNION_KINDS)
def test_queries_without_graph_see_only_data(kind):
    backend = make_store(kind)
    reader = CIMRepository(backend, default_namespace=CIM, graphs=LAYOUT)
    count = "SELECT (COUNT(*) AS ?n) WHERE { ?s ?p ?o }"
    before = reader._query(count, kind="other")
    many_snapshots(backend)

    assert int(reader._query(count, kind="other")[0]["n"]) == int(before[0]["n"])
    assert reader.query(L.Breakers).count() == 1


@pytest.mark.parametrize("kind", UNION_KINDS)
def test_discovery_ignores_history_graphs(kind):
    backend = make_store(kind)
    many_snapshots(backend)

    assert (
        CIMRepository(backend, default_namespace=CIM, graphs="discover").graphs
        == LAYOUT
    )
