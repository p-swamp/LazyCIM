import pytest
from rdflib import Literal, URIRef

from lazycim import GraphLayout
from lazycim.history import HistoryConfig, HistoryError, vocab
from lazycim.history.store import profile_graphs, xsd_datetime

from ...fixtures.history import (
    LAYOUT,
    at,
    by_value,
    dump,
    flip_breaker,
    history_repo,
    select,
)

UNOWNED = "cgmes:unowned"
META = HistoryConfig().meta_graph()


def test_the_unowned_graph_is_a_profile_unless_it_is_also_a_model_graph():
    with_unowned = GraphLayout(model=LAYOUT.model, unowned=UNOWNED)
    shared = GraphLayout(model=LAYOUT.model, unowned=LAYOUT.model["EQ"])

    assert profile_graphs(with_unowned) == {**LAYOUT.model, "UNOWNED": UNOWNED}
    assert profile_graphs(shared) == LAYOUT.model
    assert profile_graphs(LAYOUT) == LAYOUT.model


def test_the_unowned_graph_is_versioned_and_comes_back_in_as_of(backend):
    pytest.importorskip("pyoxigraph", reason="as_of needs the oxigraph extra")
    layout = GraphLayout(model=LAYOUT.model, schema=LAYOUT.schema, unowned=UNOWNED)
    triple = (URIRef("urn:uuid:u"), URIRef("urn:x#p"), Literal("kept"))
    backend.update(
        f"INSERT DATA {{ GRAPH <{UNOWNED}> {{ {' '.join(t.n3() for t in triple)} }} }}"
    )
    repo = history_repo(backend, graphs=layout)
    flip_breaker(repo)
    repo.commit(valid_time=at(1))
    backend.update(f"DROP GRAPH <{UNOWNED}>")

    view = repo.history.as_of(at(1))

    assert dump(view.db, [UNOWNED]) == {UNOWNED: frozenset({triple})}
    assert view.graphs.unowned == UNOWNED
    assert repo.history.as_of(at(1), profiles=["SSH"]).graphs.unowned is None


def test_a_meta_graph_with_two_heads_is_corrupt(backend, repo):
    flip_breaker(repo)
    repo.commit(valid_time=at(1))
    flip_breaker(repo)
    first = repo.commit(valid_time=at(2)).previous
    repo.history._store.update(
        f"INSERT DATA {{ GRAPH <{META}> {{ <{META}> <{vocab.HEAD}> <{first}> }} }}"
    )

    with pytest.raises(
        HistoryError, match=r"^The history has 2 heads; the meta graph is corrupt$"
    ):
        repo.history._store.read_head()


def test_the_store_sends_an_update_as_it_is(backend, repo):
    repo.history._store.update(
        f'INSERT DATA {{ GRAPH <{META}> {{ <{META}> <{vocab.LAST_EXPORT}> "x" }} }}'
    )

    assert select(
        backend,
        f"SELECT ?v WHERE {{ GRAPH <{META}> {{ <{META}> <{vocab.LAST_EXPORT}> ?v }} }}",
    ) == [{"v": "x"}]


def test_a_profile_without_any_snapshot_has_no_anchor(repo):
    flip_breaker(repo)
    repo.commit(valid_time=at(1))

    with pytest.raises(
        HistoryError,
        match=r"^No snapshot of SV at or before revision 1; "
        r"the genesis record is missing$",
    ):
        repo.history._store.anchor("SV", 1)


def test_a_naive_time_has_no_xsd_datetime():
    with pytest.raises(ValueError, match=r"^moment must be timezone-aware$"):
        xsd_datetime(at(1).replace(tzinfo=None))


def test_two_keywords_on_one_graph_are_one_profile(backend):
    pytest.importorskip("pyoxigraph", reason="as_of needs the oxigraph extra")
    ssh = LAYOUT.model["SSH"]
    shared = GraphLayout(model={**LAYOUT.model, "ZZ": ssh}, schema=LAYOUT.schema)
    repo = history_repo(backend, graphs=shared)
    flip_breaker(repo)
    repo.commit(valid_time=at(1))

    view = repo.history.as_of(at(1))

    assert profile_graphs(shared) == LAYOUT.model
    assert by_value(dump(view.db, [ssh])) == by_value(dump(backend, [ssh]))
    assert view.graphs.model == shared.model
    alias = repo.history.as_of(at(1), profiles=["ZZ"])
    assert alias.graphs.model == {"SSH": ssh, "ZZ": ssh}
