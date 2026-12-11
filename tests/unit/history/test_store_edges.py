import pytest
from rdflib import Literal, URIRef

from lazycim import GraphLayout, L
from lazycim.history import HistoryConfig, HistoryError, vocab
from lazycim.history.store import profile_graphs, xsd_datetime

from ...fixtures.history import (
    LAYOUT,
    at,
    by_value,
    deltas_of,
    dump,
    flip_breaker,
    history_repo,
    select,
)
from ...fixtures.named_graphs import model_graph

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

    assert repo.history._store.anchor("SV", 1) is None
    assert repo.history._store.recorded_profiles() == set(LAYOUT.model)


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


def test_a_profile_that_joins_after_genesis_is_recorded_from_the_head_it_joins_on(
    backend,
):
    pytest.importorskip("pyoxigraph", reason="as_of needs the oxigraph extra")
    dl = model_graph("DL")
    triple = (URIRef("urn:uuid:dl"), URIRef("urn:x#p"), Literal("drawn"))
    repo = history_repo(backend)
    flip_breaker(repo)
    repo.commit(valid_time=at(1))
    flip_breaker(repo)
    joined_on = repo.commit(valid_time=at(2))
    backend.update(
        f"INSERT DATA {{ GRAPH <{dl}> {{ {' '.join(t.n3() for t in triple)} }} }}"
    )
    wider = history_repo(
        backend,
        graphs=GraphLayout(model={**LAYOUT.model, "DL": dl}, schema=LAYOUT.schema),
    )
    flip_breaker(wider)
    joining = wider.commit(valid_time=at(3))
    backend.update(f"DROP GRAPH <{dl}>")

    assert deltas_of(backend, joined_on.id)["DL"].keys() == {"policy", "checkpoint"}
    assert "DL" not in deltas_of(backend, joining.id)
    assert "DL" not in wider.history.changeset(joining.id).profiles()
    assert dump(wider.history.as_of(at(1)).db, [dl]) == {dl: frozenset()}
    assert dump(wider.history.as_of(at(2)).db, [dl]) == {dl: frozenset({triple})}
    assert dump(wider.history.as_of(at(3)).db, [dl]) == {dl: frozenset({triple})}


def test_a_profile_never_recorded_is_an_empty_graph_in_as_of(backend, repo):
    pytest.importorskip("pyoxigraph", reason="as_of needs the oxigraph extra")
    dl = model_graph("DL")
    flip_breaker(repo)
    repo.commit(valid_time=at(1))
    reader = history_repo(
        backend,
        graphs=GraphLayout(model={**LAYOUT.model, "DL": dl}, schema=LAYOUT.schema),
    )

    assert dump(reader.history.as_of(at(1)).db, [dl]) == {dl: frozenset()}


def test_a_snapshot_profile_changed_by_the_commit_it_joins_on_keeps_an_exact_change(
    backend,
):
    pytest.importorskip("pyoxigraph", reason="as_of needs the oxigraph extra")
    narrow = history_repo(
        backend,
        graphs=GraphLayout(
            model={k: LAYOUT.model[k] for k in ("EQ", "TP")}, schema=LAYOUT.schema
        ),
    )
    line = narrow.query(L.ACLineSegments).first()
    line.name = "renamed"
    head = narrow.commit(valid_time=at(1))
    wider = history_repo(backend, HistoryConfig(policy={"SSH": "snapshot"}))
    was_open = wider.query(L.Breakers).first().open
    breaker = flip_breaker(wider)

    rev = wider.commit(valid_time=at(2))

    assert deltas_of(backend, head.id)["SSH"].keys() == {"policy", "checkpoint"}
    assert deltas_of(backend, rev.id)["SSH"].keys() == {"policy", "snapshot"}
    assert wider.history.changeset(rev.id) == rev.changeset
    before = wider.history.as_of(at(1), profiles=["EQ", "SSH"])
    assert before.from_mRID(breaker.mRID).open is was_open
