"""A store that keeps a history, opened by a repository made without history=."""

import pytest
from rdflib import Dataset

from lazycim import CIMRepository, L
from lazycim.history import (
    HistoryConfig,
    HistoryLayoutError,
    vocab,
)

from ...fixtures.cgmes_mini import CIM
from ...fixtures.history import LAYOUT, at, flip_breaker, history_repo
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
