import pytest
from rdflib import Dataset, Literal, URIRef

from lazycim import CIMRepository, GraphLayout, L
from lazycim.history import (
    BackdatedChangeError,
    ChangeSet,
    HistoryConfig,
    HistoryConflictError,
    HistoryLayoutError,
    HistoryNotEnabledError,
    vocab,
)

from ...fixtures.cgmes_mini import CIM
from ...fixtures.history import (
    LAYOUT,
    PROFILES,
    at,
    dump,
    flip_breaker,
    history_repo,
    select,
)
from ...fixtures.named_graphs import DatasetSparqlBackend, model_graph

CONFIG = HistoryConfig()


class QueryOnly:
    def execute(self, query):
        return {"results": {"bindings": []}}


def test_history_true_means_the_default_config(repo):
    assert repo.history.config == HistoryConfig()


def test_history_is_off_by_default(backend):
    repo = CIMRepository(backend, default_namespace=CIM, graphs=LAYOUT)

    with pytest.raises(
        HistoryNotEnabledError,
        match=r"^History is not enabled; pass history=True to CIMRepository$",
    ):
        repo.history


def test_history_needs_a_layout(backend):
    with pytest.raises(HistoryLayoutError, match=r"^History needs a graph layout"):
        CIMRepository(backend, default_namespace=CIM, history=True)


def test_history_needs_a_backend_that_applies_and_updates():
    with pytest.raises(
        HistoryLayoutError,
        match=r"^History needs a backend with apply\(\) and update\(\); "
        r"QueryOnly lacks apply\(\), update\(\)$",
    ):
        CIMRepository(QueryOnly(), graphs=LAYOUT, history=True)


def test_history_refuses_a_layout_inside_its_namespace(backend):
    with pytest.raises(ValueError, match=r"inside the history namespace"):
        history_repo(
            backend, graphs=GraphLayout(model={"EQ": "urn:lazycim:history:EQ"})
        )


def test_a_discovered_layout_is_checked_on_first_use():
    repo = CIMRepository(
        DatasetSparqlBackend(Dataset()), graphs="discover", history=True
    )

    with pytest.raises(HistoryLayoutError, match=r"^History needs a graph layout"):
        repo.history


def test_the_first_commit_writes_genesis_and_revision_one(backend, repo):
    before = dump(backend, LAYOUT.data_graphs)
    breaker = flip_breaker(repo)

    revision = repo.commit(valid_time=at(1))

    assert (revision.seq, revision.valid_time) == (1, at(1))
    genesis = revision.previous
    meta = CONFIG.meta_graph()
    assert select(
        backend,
        f"SELECT ?h WHERE {{ GRAPH <{meta}> {{ <{meta}> <{vocab.HEAD}> ?h }} }}",
    ) == [{"h": revision.id}]
    for profile in PROFILES:
        snapshot = CONFIG.revision_graph(genesis, profile, "snapshot")
        assert dump(backend, [snapshot])[snapshot] == before[model_graph(profile)]
    ssh = dump(backend, [model_graph("SSH")])[model_graph("SSH")]
    assert (
        sum(
            1
            for s, p, _o in ssh
            if str(s) == breaker.uri and str(p) == f"{CIM}Switch.open"
        )
        == 1
    )


def test_later_commits_chain_on_the_head(repo):
    flip_breaker(repo)
    first = repo.commit(valid_time=at(1))
    flip_breaker(repo)

    second = repo.commit(valid_time=at(1))  # an equal valid_time is allowed

    assert (second.seq, second.previous) == (2, first.id)


def test_a_backdated_commit_sends_nothing_and_keeps_the_edit(
    backend, repo, monkeypatch
):
    flip_breaker(repo)
    repo.commit(valid_time=at(2))
    flip_breaker(repo)
    sent: list[str] = []
    monkeypatch.setattr(backend, "_update", lambda sparql: sent.append(sparql))

    with pytest.raises(
        BackdatedChangeError,
        match=r"^valid_time 2026-12-08T10:01:00\+00:00 is before the head's "
        r"2026-12-08T10:02:00\+00:00; history is linear$",
    ):
        repo.commit(valid_time=at(1))

    assert sent == []
    assert repo.status().has_changes is True


def test_history_installs_its_commit_writer(backend):
    assert history_repo(backend)._commit_writer is not None
    assert (
        CIMRepository(backend, default_namespace=CIM, graphs=LAYOUT)._commit_writer
        is None
    )


def open_changeset(breaker_uri: str, frm: str, to: str) -> ChangeSet:
    ssh, p = model_graph("SSH"), f"{CIM}Switch.open"
    return ChangeSet.from_quads(
        [(breaker_uri, p, Literal(to), ssh)],
        [(breaker_uri, p, Literal(frm), ssh)],
        LAYOUT,
    )


def test_a_given_changeset_commits_without_pending_edits(backend, repo):
    breaker = repo.query(L.Breakers).first()
    changeset = open_changeset(breaker.uri, "false", "true")

    revision = repo._commit_changeset(
        changeset, valid_time=at(1), source="import:urn:uuid:x"
    )

    assert (revision.seq, revision.source, revision.valid_time) == (
        1,
        "import:urn:uuid:x",
        at(1),
    )
    assert revision.changes and revision.changes[0].attribute == "Switch.open"
    assert (
        URIRef(breaker.uri),
        URIRef(f"{CIM}Switch.open"),
        Literal("true"),
    ) in dump(backend, [model_graph("SSH")])[model_graph("SSH")]


def test_a_given_changeset_with_a_stale_expected_head_writes_nothing(backend, repo):
    breaker = repo.query(L.Breakers).first()
    first = repo._commit_changeset(
        open_changeset(breaker.uri, "false", "true"), valid_time=at(1), source="commit"
    )
    before = dump(backend, LAYOUT.data_graphs)

    with pytest.raises(HistoryConflictError) as caught:
        repo._commit_changeset(
            open_changeset(breaker.uri, "true", "false"),
            valid_time=at(2),
            source="commit",
            expected_head=None,
        )

    assert (caught.value.expected, caught.value.observed) == (None, first.id)
    assert dump(backend, LAYOUT.data_graphs) == before


def test_the_store_reads_the_meta_graph_past_the_layout(backend, repo):
    flip_breaker(repo)
    revision = repo.commit(valid_time=at(1))
    meta = CONFIG.meta_graph()

    rows = repo.history._store.select(
        f"SELECT ?h WHERE {{ GRAPH <{meta}> {{ <{meta}> <{vocab.HEAD}> ?h }} }}"
    )

    assert rows == [{"h": revision.id}]
