"""Reloading cached objects in place, and noticing when the store dropped them.

``repo.refresh`` and ``obj.refresh()`` are the explicit form of what cache
expiry does on its own: refetch an object and update the very Python object
callers already hold. Everything here runs without a cache policy; expiry is
tested in ``test_cache_expiry.py``.
"""

import pytest
from rdflib import Literal, URIRef

from lazycim import CIMRepository, L, ObjectDeletedError
from lazycim.lazy import LazyList, LazyObject

from ..conftest import RecordingRDFStore, set_literal
from ..fixtures.graphs import (
    CIM,
    RDF_TYPE,
    add_sample_ontology,
    sample_cim_graph,
)

LINE_URI = "http://grid/Line_1"
LINE_MRID = "LINE-NIDAROS-STJORDAL"
TERM_1_URI = "http://grid/Term_1"
TERM_2_URI = "http://grid/Term_2"
CN_1_URI = "http://grid/CN_1"
CN_2_URI = "http://grid/CN_2"


@pytest.fixture
def store() -> RecordingRDFStore:
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    return RecordingRDFStore(graph)


@pytest.fixture
def repo(store) -> CIMRepository:
    return CIMRepository(store, default_namespace=CIM)


def remove(store: RecordingRDFStore, subject=None, predicate=None, obj=None) -> None:
    """Drop matching statements behind the repository's back."""
    store.graph.remove(
        (
            None if subject is None else URIRef(subject),
            None if predicate is None else URIRef(predicate),
            None if obj is None else URIRef(obj),
        )
    )


# ======================================================
# Values
# ======================================================


def test_refresh_rereads_a_literal_another_writer_changed(repo, store):
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)

    assert line.r == 0.052
    repo.refresh(line)

    assert line.r == 0.07


def test_refresh_keeps_the_same_python_object(repo, store):
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)

    assert line.refresh() is line
    assert repo.from_uri(LINE_URI) is line
    assert repo.from_mRID(LINE_MRID) is line


def test_a_held_lazy_proxy_sees_the_refreshed_values(repo, store):
    terminal = repo.from_uri(TERM_1_URI)
    proxy = terminal.ConductingEquipment
    proxy.load()
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)

    repo.refresh(repo.from_uri(LINE_URI))

    assert proxy.r == 0.07


def test_refresh_adds_a_field_the_store_gained(repo, store):
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, f"{CIM}Conductor.length", 12.5)

    repo.refresh(line)

    assert line.length == 12.5
    assert type(line) is repo.models.cache["ACLineSegment"]
    assert "length" in type(line).model_fields


def test_refresh_clears_a_field_the_store_lost(repo, store):
    line = repo.from_uri(LINE_URI)
    remove(store, LINE_URI, f"{CIM}Conductor.x")

    repo.refresh(line)

    assert line.x is None


def test_refresh_records_no_modifications(repo, store):
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)

    repo.refresh(line)

    assert repo.status().modified == {}


def test_refresh_moves_the_mrid_key_when_the_mrid_changed(repo, store):
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, f"{CIM}IdentifiedObject.mRID", "NEW-MRID")

    repo.refresh(line)

    assert line.mRID == "NEW-MRID"
    assert repo.from_mRID("NEW-MRID") is line
    assert LINE_MRID not in repo.object_cache


# ======================================================
# References and collections
# ======================================================


def test_refresh_replaces_a_reference_that_now_points_elsewhere(repo, store):
    terminal = repo.from_uri(TERM_1_URI)
    set_literal(store, TERM_1_URI, f"{CIM}Terminal.ConnectivityNode", CN_2_URI)

    repo.refresh(terminal)

    assert terminal.ConnectivityNode.uri == CN_2_URI


def test_refresh_keeps_an_unchanged_reference_and_its_resolution(repo, store):
    terminal = repo.from_uri(TERM_1_URI)
    node = terminal.ConnectivityNode
    node.load()

    repo.refresh(terminal)

    assert terminal.ConnectivityNode is node
    assert node._cached is not None


def test_refresh_picks_up_a_new_reverse_link(repo, store):
    line = repo.from_uri(LINE_URI)
    assert len(line.Terminals) == 2
    store.add_triple("http://grid/Term_3", RDF_TYPE, f"{CIM}Terminal")
    store.add_triple(
        "http://grid/Term_3", f"{CIM}Terminal.ConductingEquipment", LINE_URI
    )

    repo.refresh(line)

    assert len(line.Terminals) == 3


def test_refresh_drops_a_removed_reverse_link(repo, store):
    line = repo.from_uri(LINE_URI)
    remove(store, TERM_2_URI, f"{CIM}Terminal.ConductingEquipment")

    repo.refresh(line)

    assert [terminal.uri for terminal in line.Terminals] == [TERM_1_URI]


def test_a_held_collection_is_a_snapshot_but_its_members_keep_their_identity(
    repo, store
):
    """The owner is what stays live; a list read off it earlier is a value."""
    line = repo.from_uri(LINE_URI)
    held = line.Terminals
    first = held[0]
    store.add_triple("http://grid/Term_3", RDF_TYPE, f"{CIM}Terminal")
    store.add_triple(
        "http://grid/Term_3", f"{CIM}Terminal.ConductingEquipment", LINE_URI
    )

    repo.refresh(line)

    assert len(held) == 2
    assert len(line.Terminals) == 3
    assert first in [line.Terminals._cached[i] for i in range(3)]


def test_refresh_accepts_proxies_and_collections(repo, store):
    line = repo.from_uri(LINE_URI)
    terminals = line.Terminals
    terminals.load()
    set_literal(store, TERM_1_URI, f"{CIM}IdentifiedObject.name", "RENAMED")
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)
    proxy = LazyObject(repo, LINE_URI)
    proxy.load()

    with repo.measure() as work:
        repo.refresh(terminals, proxy)

    assert work.queries == 2
    assert terminals[0].name == "RENAMED"
    assert proxy.r == 0.07


def test_refreshing_an_unresolved_proxy_costs_nothing(repo):
    """Nothing loaded means nothing stale: the proxy will load fresh anyway."""
    with repo.measure() as work:
        repo.refresh(LazyObject(repo, LINE_URI), LazyList(repo, [TERM_1_URI]))

    assert work.queries == 0


def test_refresh_rejects_what_it_cannot_refresh(repo):
    with pytest.raises(TypeError):
        repo.refresh("http://grid/Line_1")


# ======================================================
# Pending work
# ======================================================


def test_a_pending_edit_survives_a_refresh(repo, store):
    line = repo.from_uri(LINE_URI)
    line.name = "EDITED"
    set_literal(store, LINE_URI, f"{CIM}IdentifiedObject.name", "OTHER")
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)

    repo.refresh(line)

    assert line.name == "EDITED"
    assert line.r == 0.07


def test_refresh_rebases_a_pending_edit_so_rollback_restores_the_store_value(
    repo, store
):
    line = repo.from_uri(LINE_URI)
    line.name = "EDITED"
    set_literal(store, LINE_URI, f"{CIM}IdentifiedObject.name", "OTHER")

    repo.refresh(line)

    assert repo.status().modified[LINE_URI]["name"] == ("OTHER", "EDITED")
    repo.rollback()
    assert line.name == "OTHER"


def test_a_rebased_edit_commits_against_the_value_the_store_now_holds(repo, store):
    line = repo.from_uri(LINE_URI)
    line.name = "EDITED"
    set_literal(store, LINE_URI, f"{CIM}IdentifiedObject.name", "OTHER")

    repo.refresh(line)
    repo.commit()

    names = set(
        store.graph.objects(URIRef(LINE_URI), URIRef(f"{CIM}IdentifiedObject.name"))
    )
    assert {str(name) for name in names} == {"EDITED"}


def respell(store: RecordingRDFStore, uri: str, predicate: str, lexical: str) -> None:
    """Store a value as a plain literal another writer spelled its own way."""
    store.graph.set((URIRef(uri), URIRef(predicate), Literal(lexical)))


def test_an_edit_after_a_refresh_removes_the_term_the_refresh_read(repo, store):
    line = repo.from_uri(LINE_URI)
    respell(store, LINE_URI, f"{CIM}Conductor.r", "0.070")

    repo.refresh(line)
    line.r = 0.09
    repo.commit()

    values = store.graph.objects(URIRef(LINE_URI), URIRef(f"{CIM}Conductor.r"))
    assert [str(value) for value in values] == ["0.09"]


def test_a_rebased_edit_removes_the_term_the_refresh_read(repo, store):
    line = repo.from_uri(LINE_URI)
    line.r = 0.09
    respell(store, LINE_URI, f"{CIM}Conductor.r", "0.070")

    repo.refresh(line)
    repo.commit()

    values = store.graph.objects(URIRef(LINE_URI), URIRef(f"{CIM}Conductor.r"))
    assert [str(value) for value in values] == ["0.09"]


def test_an_edit_the_store_already_holds_is_no_longer_pending(repo, store):
    line = repo.from_uri(LINE_URI)
    line.name = "EDITED"
    set_literal(store, LINE_URI, f"{CIM}IdentifiedObject.name", "EDITED")

    repo.refresh(line)

    assert repo.status().modified == {}


def test_created_objects_are_not_refreshed(repo):
    created = repo.L.ACLineSegment(name="NEW LINE")

    with repo.measure() as work:
        repo.refresh(created)

    assert work.queries == 0
    assert created.name == "NEW LINE"


def test_objects_pending_deletion_are_not_refreshed(repo):
    line = repo.from_uri(LINE_URI)
    line.delete()

    with repo.measure() as work:
        repo.refresh(line)

    assert work.queries == 0


# ======================================================
# Cost
# ======================================================


def test_obj_refresh_requeries_the_store(repo):
    line = repo.from_uri(LINE_URI)

    with repo.measure() as work:
        refreshed = line.refresh()

    assert refreshed is line
    assert work.queries == 2
    assert work.by_kind["refresh"] == 2


def test_refreshing_many_objects_costs_one_batch(repo):
    objects = repo.from_uris([LINE_URI, TERM_1_URI, TERM_2_URI, CN_1_URI])

    with repo.measure() as work:
        repo.refresh(objects)

    assert work.queries == 2
    assert work.objects_refreshed == 4


def test_refresh_counts_what_it_reloaded(repo):
    line = repo.from_uri(LINE_URI)

    with repo.measure() as work:
        repo.refresh(line, line)

    assert work.objects_refreshed == 1


# ======================================================
# Refreshing everything
# ======================================================


def test_refresh_all_rereads_every_loaded_object(repo, store):
    line = repo.from_uri(LINE_URI)
    terminal = repo.from_uri(TERM_1_URI)
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)
    set_literal(store, TERM_1_URI, f"{CIM}IdentifiedObject.name", "RENAMED")

    repo.refresh_all()

    assert line.r == 0.07
    assert terminal.name == "RENAMED"
    assert repo.from_uri(LINE_URI) is line


def test_refresh_all_costs_one_batch_whatever_keys_the_cache_holds(repo):
    # Loaded objects are cached under their URI and their mRID.
    repo.from_mRID(LINE_MRID)
    repo.from_uris([TERM_1_URI, TERM_2_URI, CN_1_URI])

    with repo.measure() as work:
        repo.refresh_all()

    assert work.queries == 2
    assert work.by_kind["refresh"] == 2
    assert work.objects_refreshed == 4


def test_refresh_all_with_nothing_loaded_costs_nothing(repo):
    with repo.measure() as work:
        repo.refresh_all()

    assert work.queries == 0


def test_refresh_all_keeps_pending_edits(repo, store):
    line = repo.from_uri(LINE_URI)
    line.r = 0.99
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)

    repo.refresh_all()

    assert line.r == 0.99
    assert repo.status().modified


def test_refresh_all_skips_created_objects(repo):
    created = repo.L.ACLineSegment(name="NEW LINE")
    repo.from_uri(LINE_URI)

    with repo.measure() as work:
        repo.refresh_all()

    assert work.objects_refreshed == 1
    assert created.name == "NEW LINE"


def test_refresh_all_evicts_objects_the_store_dropped(repo, store):
    line = repo.from_uri(LINE_URI)
    delete_line(store)

    repo.refresh_all()

    with pytest.raises(ObjectDeletedError):
        _ = line.r


# ======================================================
# Deleted in the store
# ======================================================


def delete_line(store: RecordingRDFStore) -> None:
    remove(store, LINE_URI)
    remove(store, obj=LINE_URI)


def test_an_object_deleted_in_the_store_is_evicted_on_refresh(repo, store):
    line = repo.from_uri(LINE_URI)
    delete_line(store)

    with repo.measure() as work:
        repo.refresh(line)

    assert LINE_URI not in repo.object_cache
    assert LINE_MRID not in repo.object_cache
    assert work.objects_evicted == 1


def test_reading_a_field_of_a_deleted_object_raises_object_deleted_error(repo, store):
    line = repo.from_uri(LINE_URI)
    delete_line(store)
    repo.refresh(line)

    with pytest.raises(ObjectDeletedError) as raised:
        line.r
    with pytest.raises(ObjectDeletedError):
        line.Terminals
    assert raised.value.uri == LINE_URI


def test_a_deleted_object_is_not_hidden_by_getattr_defaults(repo, store):
    line = repo.from_uri(LINE_URI)
    delete_line(store)
    repo.refresh(line)

    with pytest.raises(ObjectDeletedError):
        getattr(line, "r", None)


def test_the_uri_and_repr_of_a_deleted_object_still_work(repo, store):
    line = repo.from_uri(LINE_URI)
    delete_line(store)
    repo.refresh(line)

    assert line.uri == LINE_URI
    assert LINE_MRID in repr(line)


def test_obj_refresh_raises_for_a_deleted_object(repo, store):
    line = repo.from_uri(LINE_URI)
    delete_line(store)

    with pytest.raises(ObjectDeletedError):
        line.refresh()


def test_batch_refresh_marks_deleted_objects_without_raising(repo, store):
    line, terminal = repo.from_uris([LINE_URI, TERM_1_URI])
    delete_line(store)

    repo.refresh(line, terminal)

    assert terminal.name == "Line1_T1"


def test_an_object_that_never_had_triples_is_not_treated_as_deleted(repo):
    ghost = repo.from_uri("http://grid/Nothing")

    repo.refresh(ghost)

    assert ghost.mRID is None
    assert "http://grid/Nothing" in repo.object_cache


def test_from_uri_after_deletion_fetches_again(repo, store):
    line = repo.from_uri(LINE_URI)
    delete_line(store)
    repo.refresh(line)

    assert repo.from_uri(LINE_URI) is not line


def test_a_deleted_object_that_reappears_is_restored_by_refresh(repo, store):
    line = repo.from_uri(LINE_URI)
    removed = list(store.graph.triples((URIRef(LINE_URI), None, None)))
    delete_line(store)
    repo.refresh(line)
    for triple in removed:
        store.graph.add(triple)

    line.refresh()

    assert line.r == 0.052
    assert repo.from_uri(LINE_URI) is line


def test_a_query_skips_nothing_because_of_a_deleted_object(repo, store):
    """A deleted object no longer matches, so queries simply stop returning it."""
    line = repo.from_uri(LINE_URI)
    delete_line(store)
    repo.refresh(line)

    assert repo.query(L.ACLineSegment).all() == []
