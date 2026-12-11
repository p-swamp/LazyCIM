"""commit() returns a Revision; pending_changeset() previews it without writing."""

from dataclasses import replace
from datetime import UTC, datetime, timedelta, timezone

import pytest
from loguru import logger
from rdflib import Dataset, Literal, URIRef

from lazycim import CIMRepository, GraphLayout, L
from lazycim._rdf import Term
from lazycim.constants import (
    CIMS_STEREOTYPE,
    RDF_TYPE,
    RDFS_DOMAIN,
    RDFS_RANGE,
    UML_ENUMERATION,
)
from lazycim.history import ChangeSet, ObjectChange, Revision, quad

from ..fixtures.cgmes_mini import CIM
from ..fixtures.graphs import add_sample_ontology, sample_cim_graph
from ..fixtures.named_graphs import (
    DatasetSparqlBackend,
    cgmes_dataset,
    model_graph,
    oxigraph_copy,
)

DATA = {k: model_graph(k) for k in ("EQ", "SSH", "TP")}
LAYOUT = GraphLayout(model=DATA, schema={k: f"cgmes:schema:{k}" for k in DATA})


@pytest.fixture(params=["rdflib-union", "rdflib", "oxigraph"])
def backend(request):
    dataset = cgmes_dataset(union=request.param == "rdflib-union")
    if request.param == "oxigraph":
        pytest.importorskip("pyoxigraph", reason="needs the 'oxigraph' extra")
        return oxigraph_copy(dataset)
    return DatasetSparqlBackend(dataset)


def make(backend, **options) -> CIMRepository:
    return CIMRepository(backend, default_namespace=CIM, graphs=LAYOUT, **options)


def data_quads(backend) -> set:
    values = " ".join(f"<{g}>" for g in DATA.values())
    rows = backend.execute(
        f"SELECT ?s ?p ?o ?g WHERE {{ VALUES ?g {{ {values} }} GRAPH ?g {{ ?s ?p ?o }} }}"
    )["results"]["bindings"]
    return {
        (
            r["s"]["value"],
            r["p"]["value"],
            Term.from_binding(r["o"]).to_rdflib(),
            r["g"]["value"],
        )
        for r in rows
    }


def modify(repo):
    repo.query(L.Breakers).first().open = True


def create(repo):
    repo.L.Breaker(name="BRK-2", open=True)


def delete(repo):
    repo.query(L.Breakers).first().delete()


def mixed(repo):
    breaker = repo.query(L.Breakers).first()
    repo.L.Terminal(name="T-NEW", ConductingEquipment=breaker)
    breaker.delete()


@pytest.mark.parametrize("scenario", [modify, create, delete, mixed])
def test_pending_changeset_is_what_the_commit_then_does_to_the_store(backend, scenario):
    repo = make(backend)
    scenario(repo)
    before = data_quads(backend)

    pending = repo.pending_changeset()
    repo.commit()

    after = data_quads(backend)
    added = {q for d in pending.deltas.values() for q in d.added}
    removed = {q for d in pending.deltas.values() for q in d.removed}
    assert added | removed
    assert (added, removed) == (after - before, before - after)


def test_pending_changeset_changes_nothing():
    backend = DatasetSparqlBackend(cgmes_dataset(union=False))
    repo = make(backend)
    breaker = repo.query(L.Breakers).first()
    breaker.open = True
    repo.L.Breaker(name="BRK-2")
    other = repo.query(L.Terminals).first()
    other.delete()
    cache, values = dict(repo.object_cache), dict(breaker._values_by_predicate)
    status = repo.status()

    repo.pending_changeset()

    assert repo.object_cache == cache
    assert breaker._values_by_predicate == values
    assert repo.status().modified == status.modified
    assert [o.uri for o in repo.status().deleted] == [other.uri]
    assert backend.updates == []


def test_nothing_pending_is_an_empty_change_set_and_no_query():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))

    assert repo.pending_changeset() == ChangeSet({})
    assert repo.stats.by_kind["history"] == 0


def test_without_a_layout_the_change_set_has_the_default_profile():
    dataset = Dataset()
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    for triple in graph:
        dataset.default_graph.add(triple)
    repo = CIMRepository(DatasetSparqlBackend(dataset), default_namespace=CIM)
    repo.from_uri("http://grid/Line_1").name = "RENAMED"

    assert repo.pending_changeset().profiles() == ("DEFAULT",)


BREAKER_MRID = "4a000000-0000-4000-8000-000000000001"
STORED_BREAKER = f"urn:cim#_{BREAKER_MRID}"


def test_describe_reads_loaded_and_deleted_objects_without_a_query():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))
    breaker = repo.query(L.Breakers).first()
    breaker.delete()
    repo._uncache(breaker)
    before = repo.stats.by_kind["history"]

    found = repo._describe([breaker.uri], ChangeSet({}), query=True)

    assert found == {breaker.uri: (BREAKER_MRID, "Breaker")}
    assert repo.stats.by_kind["history"] == before


def test_describe_reads_new_objects_from_the_change_set_and_others_from_the_store():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))
    new = "urn:uuid:fresh"
    cs = ChangeSet.from_quads(
        [
            quad(new, RDF_TYPE, f"{CIM}Breaker", DATA["EQ"]),
            quad(new, f"{CIM}IdentifiedObject.mRID", Literal("fresh-1"), DATA["EQ"]),
        ],
        [],
        LAYOUT,
    )

    found = repo._describe([new, STORED_BREAKER, "urn:uuid:nowhere"], cs, query=True)

    assert found == {
        new: ("fresh-1", "Breaker"),
        STORED_BREAKER: (BREAKER_MRID, "Breaker"),
        "urn:uuid:nowhere": ("nowhere", "Unknown"),
    }
    assert repo.stats.by_kind["history"] == 1


def test_describe_without_query_falls_back():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))

    assert repo._describe([STORED_BREAKER], ChangeSet({}), query=False) == {
        STORED_BREAKER: (BREAKER_MRID, "Unknown")
    }
    assert repo.stats.by_kind["history"] == 0


def test_a_predicate_ranging_over_an_enumeration_is_one():
    dataset = cgmes_dataset(union=False)
    schema = dataset.graph(URIRef("cgmes:schema:EQ"))
    phases = URIRef(f"{CIM}Terminal.phases")
    schema.add(
        (URIRef(f"{CIM}PhaseCode"), URIRef(CIMS_STEREOTYPE), URIRef(UML_ENUMERATION))
    )
    schema.add((phases, URIRef(RDFS_DOMAIN), URIRef(f"{CIM}Terminal")))
    schema.add((phases, URIRef(RDFS_RANGE), URIRef(f"{CIM}PhaseCode")))
    repo = make(DatasetSparqlBackend(dataset))
    repo.query(L.Terminals).first()  # reads the Terminal vocabulary

    assert repo._known_enumeration(str(phases)) is False  # not asked yet
    assert repo._is_enumeration(str(phases)) is True
    assert repo._known_enumeration(str(phases)) is True
    assert repo._is_enumeration(f"{CIM}Terminal.ConductingEquipment") is False
    assert repo._is_enumeration(str(phases)) is True  # memoized


def test_a_commit_returns_its_revision():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))
    repo.query(L.Breakers).first().open = True

    revision = repo.commit()

    assert isinstance(revision, Revision)
    assert (revision.seq, revision.previous, revision.source) == (-1, None, "commit")
    assert revision.id.startswith("urn:uuid:")
    assert revision.valid_time == revision.committed_at
    assert revision.valid_time.tzinfo is UTC
    assert revision.changes == (
        ObjectChange(
            "modify", BREAKER_MRID, "Breaker", "SSH", "Switch.open", True, False
        ),
    )
    assert revision.changeset.profiles() == ("SSH",)


def test_a_commit_with_nothing_pending_returns_none_and_sends_nothing():
    backend = DatasetSparqlBackend(cgmes_dataset(union=False))

    assert make(backend).commit() is None
    assert backend.updates == []


def test_a_naive_valid_time_is_refused_before_anything_is_sent():
    backend = DatasetSparqlBackend(cgmes_dataset(union=False))
    repo = make(backend)
    repo.query(L.Breakers).first().open = True

    with pytest.raises(ValueError, match="timezone-aware"):
        repo.commit(valid_time=datetime(2026, 12, 8, 10, 0))  # noqa: DTZ001

    assert backend.updates == []
    assert repo.status().has_changes


def test_an_aware_valid_time_is_kept_in_utc():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))
    repo.query(L.Breakers).first().open = True
    plus_one = timezone(timedelta(hours=1))

    revision = repo.commit(valid_time=datetime(2026, 12, 8, 11, 0, tzinfo=plus_one))

    assert revision.valid_time == datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
    assert revision.valid_time.tzinfo is UTC


#: Queries the scenario below made during commit() before this plan (measured on
#: the unchanged commit at fd54b43).
FAST_PATH_COMMIT_QUERIES = 2


def test_a_commit_without_hooks_nets_nothing_against_the_store():
    backend = DatasetSparqlBackend(cgmes_dataset(union=False))
    repo = make(backend)
    terminal = repo.query(L.Terminals).first()
    terminal.ConductingEquipment = repo.query(L.Breakers).first()  # a reference
    repo.query(L.Breakers).first().open = True
    # Whether the store keeps a LazyCIM history: asked once per repository,
    # by its first commit, and not part of the fast path measured here.
    assert repo._store_keeps_history() is False
    before = repo.stats.queries

    repo.commit()

    assert repo.stats.by_kind["history"] == 1  # that question; no netting
    assert repo.stats.queries - before == FAST_PATH_COMMIT_QUERIES
    assert len(backend.updates) == 1


def test_deleting_an_object_never_read_still_deletes_it():
    backend = DatasetSparqlBackend(cgmes_dataset(union=False))
    repo = make(backend)
    repo.delete(repo.from_uri(STORED_BREAKER))

    repo.commit()

    assert not any(s == STORED_BREAKER for s, *_ in data_quads(backend))


def test_an_installed_writer_gets_the_exact_change_set_and_a_draft():
    backend = DatasetSparqlBackend(cgmes_dataset(union=False))
    repo = make(backend)
    seen = []

    def writer(runs, changeset, draft):
        seen.append((runs, changeset, draft))
        return replace(draft, seq=7, previous="urn:uuid:prev")

    repo._commit_writer = writer
    repo.query(L.Breakers).first().open = True

    revision = repo.commit()

    ((runs, changeset, draft),) = seen
    assert (draft.seq, draft.previous) == (-1, None)
    assert (revision.seq, revision.previous, revision.id) == (
        7,
        "urn:uuid:prev",
        draft.id,
    )
    assert changeset == draft.changeset and runs
    assert repo.stats.by_kind["history"] >= 1
    assert backend.updates == []


def test_a_failing_writer_keeps_every_pending_edit():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))

    def writer(runs, changeset, draft):
        raise RuntimeError("head moved")

    repo._commit_writer = writer
    repo.query(L.Breakers).first().open = True

    with pytest.raises(RuntimeError, match="head moved"):
        repo.commit()

    assert repo.status().has_changes


def test_hooks_get_the_revision_after_the_store_holds_it():
    backend = DatasetSparqlBackend(cgmes_dataset(union=False))
    seen = []

    def hook(revision):
        seen.append((revision, len(backend.updates)))

    repo = make(backend, on_commit=[hook])
    repo.query(L.Breakers).first().open = True

    revision = repo.commit()

    assert seen == [(revision, 1)]


def test_a_failing_hook_is_logged_and_the_next_one_still_runs():
    calls, errors = [], []
    sink = logger.add(errors.append, level="ERROR")

    def broken(revision):
        raise RuntimeError("kafka down")

    try:
        repo = make(
            DatasetSparqlBackend(cgmes_dataset(union=False)),
            on_commit=[broken, calls.append],
        )
        repo.query(L.Breakers).first().open = True
        revision = repo.commit()
    finally:
        logger.remove(sink)

    assert calls == [revision]
    assert any("kafka down" in str(message) for message in errors)


def test_hooks_make_the_revision_exact_at_one_presence_query():
    repo = make(
        DatasetSparqlBackend(cgmes_dataset(union=False)), on_commit=[lambda r: None]
    )
    repo.query(L.Breakers).first().open = True
    repo._store_keeps_history()  # asked once per repository, not by netting
    before = repo.stats.by_kind["history"]

    repo.commit()

    assert repo.stats.by_kind["history"] - before == 1


@pytest.mark.parametrize("fails", [True, False], ids=["write-fails", "nothing-pending"])
def test_hooks_do_not_run_without_a_revision(fails, monkeypatch):
    backend = DatasetSparqlBackend(cgmes_dataset(union=False))
    calls = []
    repo = make(backend, on_commit=[calls.append])
    if fails:
        repo.query(L.Breakers).first().open = True

        def down(sparql):
            raise OSError("down")

        monkeypatch.setattr(backend, "_update", down)
        with pytest.raises(OSError):
            repo.commit()
    else:
        assert repo.commit() is None

    assert calls == []


def test_deleting_an_object_the_store_already_dropped_completes_the_commit():
    backend = DatasetSparqlBackend(cgmes_dataset(union=False))
    calls = []
    repo = make(backend, on_commit=[calls.append])
    breaker = repo.query(L.Breakers).first()
    repo._evict_deleted(breaker)  # as refresh_if_changed does for a dropped object
    repo.delete(breaker)

    revision = repo.commit()

    assert calls == [revision]
    assert not repo.status().has_changes
    assert not any(s == STORED_BREAKER for s, *_ in data_quads(backend))


def test_blank_nodes_next_to_a_deleted_object_do_not_stop_an_exact_commit(backend):
    eq = DATA["EQ"]
    backend.update(
        f"INSERT DATA {{ GRAPH <{eq}> {{ "
        f"<{STORED_BREAKER}> <{CIM}IdentifiedObject.description> _:note . "
        f"_:other <{CIM}Terminal.ConductingEquipment> <{STORED_BREAKER}> }} }}"
    )
    repo = make(backend, on_commit=[lambda revision: None])
    repo.query(L.Breakers).first().delete()
    before = data_quads(backend)

    revision = repo.commit()

    gone = before - data_quads(backend)
    removed = [q for d in revision.changeset.deltas.values() for q in d.removed]
    assert len(removed) == len(gone)
    assert not [q for d in revision.changeset.deltas.values() for q in d.added]
