import json
from dataclasses import replace
from uuid import uuid4

from rdflib import Literal, URIRef

from lazycim.history import ChangeSet, HistoryConfig, ObjectChange, Revision, vocab
from lazycim.history.store import HistoryStore

from ...fixtures.history import LAYOUT, PROFILES, T0, dump, select
from ...fixtures.named_graphs import model_graph

CONFIG = HistoryConfig()
SSH = model_graph("SSH")
S = "urn:uuid:4a000000-0000-4000-8000-000000000099"
P = "http://iec.ch/TC57/CIM100#Switch.open"


def new_revision(changeset: ChangeSet, *, seq: int, previous: str | None) -> Revision:
    return Revision(
        id=f"urn:uuid:{uuid4()}",
        seq=seq,
        previous=previous,
        valid_time=T0,
        committed_at=T0,
        source="commit",
        changes=(),
        changeset=changeset,
    )


def genesis_revision() -> Revision:
    return Revision(
        id=f"urn:uuid:{uuid4()}",
        seq=0,
        previous=None,
        valid_time=T0,
        committed_at=T0,
        source="genesis",
        changes=(),
        changeset=ChangeSet(deltas={}),
    )


def history_store(backend) -> HistoryStore:
    return HistoryStore(CONFIG, LAYOUT, query=lambda *a, **k: [], update=backend.update)


def head(backend) -> list[str]:
    meta = CONFIG.meta_graph()
    return [
        r["h"]
        for r in select(
            backend,
            f"SELECT ?h WHERE {{ GRAPH <{meta}> {{ <{meta}> <{vocab.HEAD}> ?h }} }}",
        )
    ]


def flip(added: str, removed: str) -> ChangeSet:
    return ChangeSet.from_quads(
        [(S, P, Literal(added), SSH)], [(S, P, Literal(removed), SSH)], LAYOUT
    )


def first_commit(backend, store, revision=None) -> tuple[Revision, Revision]:
    backend.update(f'INSERT DATA {{ GRAPH <{SSH}> {{ <{S}> <{P}> "false" }} }}')
    genesis = genesis_revision()
    if revision is None:
        revision = new_revision(flip("true", "false"), seq=1, previous=genesis.id)
    else:
        revision = replace(revision, previous=genesis.id)
    operations = store.genesis_request(genesis) + store.commit_request(
        revision.changeset, revision, None
    )
    backend.update(" ;\n".join(operations))
    return genesis, revision


def test_genesis_and_the_first_revision_go_in_one_request(backend):
    store = history_store(backend)
    backend.update(f'INSERT DATA {{ GRAPH <{SSH}> {{ <{S}> <{P}> "false" }} }}')
    before = dump(backend, LAYOUT.data_graphs)
    genesis = genesis_revision()
    revision = new_revision(flip("true", "false"), seq=1, previous=genesis.id)

    backend.update(
        " ;\n".join(
            store.genesis_request(genesis)
            + store.commit_request(revision.changeset, revision, None)
        )
    )

    assert head(backend) == [revision.id]
    for profile in PROFILES:
        snapshot = CONFIG.revision_graph(genesis.id, profile, "snapshot")
        assert dump(backend, [snapshot])[snapshot] == before[model_graph(profile)]
    after = dump(backend, [SSH])[SSH]
    assert (URIRef(S), URIRef(P), Literal("true")) in after
    assert (URIRef(S), URIRef(P), Literal("false")) not in after
    added = CONFIG.revision_graph(revision.id, "SSH", "added")
    removed = CONFIG.revision_graph(revision.id, "SSH", "removed")
    assert dump(backend, [added])[added] == {(URIRef(S), URIRef(P), Literal("true"))}
    assert dump(backend, [removed])[removed] == {
        (URIRef(S), URIRef(P), Literal("false"))
    }


def test_the_meta_record_says_everything_about_the_revision(backend):
    store = history_store(backend)
    genesis, revision = first_commit(backend, store)
    meta = CONFIG.meta_graph()

    (row,) = select(
        backend,
        f"""SELECT ?seq ?prev ?source ?published ?compacted ?payload WHERE {{
        GRAPH <{meta}> {{ <{revision.id}> a <{vocab.REVISION}> ; <{vocab.SEQ}> ?seq ;
          <{vocab.PREVIOUS}> ?prev ; <{vocab.SOURCE}> ?source ; <{vocab.PUBLISHED}> ?published ;
          <{vocab.COMPACTED}> ?compacted ; <{vocab.PAYLOAD}> ?payload }} }}""",
    )
    assert (row["seq"], row["prev"], row["source"]) == ("1", genesis.id, "commit")
    assert (row["published"], row["compacted"]) == ("false", "false")
    assert '"seq":1' in row["payload"]
    (genesis_row,) = select(
        backend,
        f"""SELECT ?published WHERE {{ GRAPH <{meta}> {{
        <{meta}> <{vocab.GENESIS}> <{genesis.id}> . <{genesis.id}> <{vocab.SEQ}> 0 ;
        <{vocab.PUBLISHED}> ?published }} }}""",
    )
    assert genesis_row["published"] == "true"


def test_the_payload_keeps_quotes_backslashes_newlines_and_accents(backend):
    store = history_store(backend)
    odd = 'say "hi"\\ there\nsecond line, Ålesund ⚡'
    change = ObjectChange(
        "modify", "4a", "Breaker", "SSH", "IdentifiedObject.name", odd, "old"
    )
    revision = replace(
        new_revision(flip("true", "false"), seq=1, previous=None), changes=(change,)
    )
    _genesis, revision = first_commit(backend, store, revision)
    meta = CONFIG.meta_graph()

    (row,) = select(
        backend,
        f"SELECT ?payload WHERE {{ GRAPH <{meta}> {{ <{revision.id}> "
        f"<{vocab.PAYLOAD}> ?payload }} }}",
    )

    assert json.loads(row["payload"]) == revision.to_json()
    assert Revision.from_json(json.loads(row["payload"])).changes == (change,)


def everything(backend) -> dict:
    graphs = [
        r["g"]
        for r in select(backend, "SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")
    ]
    return dump(backend, graphs)


def test_a_request_with_a_stale_head_changes_nothing_at_all(backend):
    store = history_store(backend)
    _genesis, first = first_commit(backend, store)
    before = everything(backend)
    second = new_revision(flip("false", "true"), seq=2, previous=first.id)

    backend.update(
        " ;\n".join(
            store.commit_request(second.changeset, second, "urn:uuid:not-the-head")
        )
    )

    assert everything(backend) == before  # no graph changed, none was created
    assert head(backend) == [first.id]


def test_a_request_before_genesis_does_nothing_once_a_head_exists(backend):
    store = history_store(backend)
    _genesis, _first = first_commit(backend, store)
    before = everything(backend)
    late = genesis_revision()
    second = new_revision(flip("false", "true"), seq=1, previous=late.id)

    backend.update(
        " ;\n".join(
            store.genesis_request(late)
            + store.commit_request(second.changeset, second, None)
        )
    )

    assert everything(backend) == before


def test_large_change_sets_are_chunked_and_all_written(backend):
    store = history_store(backend)
    _genesis, first = first_commit(backend, store)
    added = [(f"urn:uuid:n{i}", P, Literal(str(i)), SSH) for i in range(2500)]
    revision = new_revision(
        ChangeSet.from_quads(added, [], LAYOUT), seq=2, previous=first.id
    )

    operations = store.commit_request(revision.changeset, revision, first.id)
    backend.update(" ;\n".join(operations))

    assert sum("INSERT" in op and f"GRAPH <{SSH}>" in op for op in operations) == 3
    graph = CONFIG.revision_graph(revision.id, "SSH", "added")
    assert len(dump(backend, [graph])[graph]) == 2500
    assert len(dump(backend, [SSH])[SSH]) >= 2500
    assert head(backend) == [revision.id]
