"""A store that keeps a history, opened by a repository made without history=."""

import pytest
from rdflib import Dataset

from lazycim import CIMRepository, L
from lazycim.history import (
    HistoryConfig,
    HistoryLayoutError,
    HistoryNotEnabledError,
    vocab,
)

from ...fixtures.cgmes_mini import CIM
from ...fixtures.history import LAYOUT, at, dump, flip_breaker, history_repo
from ...fixtures.named_graphs import DatasetSparqlBackend

META = HistoryConfig().meta_graph()


def with_history(backend) -> bool:
    """Commit one breaker flip with history on; the breaker's new value."""
    writer = history_repo(backend)
    breaker = flip_breaker(writer)
    writer.commit(valid_time=at(1))
    return breaker.open


def plain(backend, **options) -> CIMRepository:
    return CIMRepository(backend, default_namespace=CIM, **options)


def test_without_a_layout_a_store_that_keeps_a_history_reads_the_latest_version(
    backend,
):
    latest = with_history(backend)

    repo = plain(backend)

    assert [b.open for b in repo.query(L.Breakers).all()] == [latest]
    assert repo.graphs is not None
    assert repo.graphs.model == LAYOUT.model


def test_without_a_layout_a_store_without_history_keeps_its_default_graph(backend):
    assert plain(backend).graphs is None


def test_a_history_store_whose_graphs_follow_no_convention_is_refused():
    backend = DatasetSparqlBackend(Dataset())
    backend.update(
        f"INSERT DATA {{ GRAPH <{META}> {{ <{META}> <{vocab.HEAD}> <urn:uuid:r> }} }}"
    )

    with pytest.raises(
        HistoryLayoutError,
        match=r"^This store keeps a LazyCIM history, but none of its graphs is "
        r"named cgmes:model:<keyword>; pass graphs= to CIMRepository$",
    ):
        plain(backend).graphs


@pytest.mark.parametrize(
    "graphs", [LAYOUT, "discover", None], ids=["layout", "discover", "none"]
)
def test_a_commit_without_history_on_a_store_that_keeps_one_is_refused(backend, graphs):
    with_history(backend)
    repo = plain(backend, graphs=graphs)
    before = dump(backend, [*LAYOUT.data_graphs, META])
    flip_breaker(repo)

    with pytest.raises(
        HistoryNotEnabledError,
        match=r"^This store keeps a LazyCIM history, which a commit without "
        r"history= would not record; pass history=True to CIMRepository$",
    ):
        repo.commit(valid_time=at(2))

    assert dump(backend, [*LAYOUT.data_graphs, META]) == before
    assert repo.status().has_changes is True


def test_a_commit_with_nothing_pending_is_not_refused(backend):
    with_history(backend)

    assert plain(backend, graphs=LAYOUT).commit() is None


def test_a_store_without_history_is_asked_once_whether_it_keeps_one(backend):
    repo = plain(backend, graphs=LAYOUT)
    flip_breaker(repo)
    repo.commit()
    flip_breaker(repo)
    repo.commit()

    assert repo.stats.by_kind["history"] == 1
