"""Public behavior tests for LazyCIM object creation and change tracking."""

from typing import Any

import pytest
from rdflib import URIRef

from lazycim import CIMRepository
from lazycim.lazy import LazyList

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import (
    CIM,
    CN_URI,
    add_write_instances,
    write_ontology_graph,
)


def test_default_namespace_normalizes_and_stores(write_repository) -> None:
    """`default_namespace` should be stored (normalized) on the repository."""
    repo, _ = write_repository
    assert repo.default_namespace == CIM


def test_create_object_generates_uuid_identity(write_repository) -> None:
    """`repo.L.Analog(...)` creates an in-memory, ontology-validated, tracked object."""
    repo, _ = write_repository
    analog = repo.L.Analog(name="MW Flow", unitSymbol="W")

    assert analog.name == "MW Flow"
    assert analog.unitSymbol == "W"
    assert analog.uri == f"urn:uuid:{analog.mRID}"
    assert analog in repo.status().created


def test_create_with_explicit_mrid_derives_uri(write_repository) -> None:
    """An explicit `mRID` overrides the default uuid but the URI still derives from it."""
    repo, _ = write_repository
    analog = repo.L.Analog(mRID="custom-id", name="Flow")

    assert analog.mRID == "custom-id"
    assert analog.uri == "urn:uuid:custom-id"


def test_create_rejects_non_ontology_field(write_repository) -> None:
    """Fields outside the ontology-derived schema must never be accepted on creation."""
    repo, _ = write_repository
    with pytest.raises(
        TypeError, match=r"^Analog has no ontology field\(s\): bogusField, otherField$"
    ):
        repo.L.Analog(name="MW Flow", otherField=1, bogusField="x")


def test_create_takes_an_explicit_namespace_without_a_default(write_repository) -> None:
    _, store = write_repository
    repo = CIMRepository(store, namespace_mode="explicit")

    analog = repo.L.Analog(namespace=CIM.rstrip("#"), name="Flow")

    assert analog.name == "Flow"
    with pytest.raises(
        ValueError,
        match=r"^No namespace provided and repository has no default_namespace\.$",
    ):
        repo.L.Analog(name="Flow")


def test_modifying_loaded_object_tracks_change(write_repository) -> None:
    """Setting an ontology field on a loaded object records old/new values."""
    repo, _ = write_repository
    breaker = repo.from_mRID("BRK-1")

    breaker.open = False

    status = repo.status()
    assert status.modified[breaker.uri]["open"] == (True, False)
    assert status.has_changes is True


def test_modifying_non_ontology_field_raises(write_repository) -> None:
    """Setting a field absent from the ontology schema must raise, never silently discover it."""
    repo, _ = write_repository
    breaker = repo.from_mRID("BRK-1")

    with pytest.raises(AttributeError):
        breaker.bogusField = "x"


def test_delete_marks_object_pending_without_writing(write_repository) -> None:
    """`delete()` only marks pending deletion; nothing is written until commit."""
    repo, store = write_repository
    breaker = repo.from_mRID("BRK-1")
    triples_before = len(store.graph)

    breaker.delete()

    status = repo.status()
    assert breaker in status.deleted
    assert len(store.graph) == triples_before
    assert repo.from_mRID("BRK-1").uri == breaker.uri


def test_repo_delete_marks_same_as_object_delete(write_repository) -> None:
    """`repo.delete(obj)` is equivalent to `obj.delete()`."""
    repo, _ = write_repository
    cn = repo.from_mRID("CN-1")

    repo.delete(cn)

    assert cn in repo.status().deleted


def test_collection_create_sets_relationship(write_repository) -> None:
    """`collection.create(cls, **fields)` builds and attaches a new related object."""
    repo, _ = write_repository
    cn = repo.from_mRID("CN-1")

    analog = cn.measurements.create(repo.L.Analog, name="MW Flow")

    assert analog.PowerSystemResource == cn
    assert analog in repo.status().created


def test_collection_add_is_equivalent(write_repository) -> None:
    """`collection.add(obj)` attaches an already-created object the same way `create()` does."""
    repo, _ = write_repository
    cn = repo.from_mRID("CN-1")
    analog = repo.L.Analog(name="MW Flow 2")

    cn.measurements.add(analog)

    assert analog.PowerSystemResource == cn


def test_collection_add_attaches_each_object_once(write_repository) -> None:
    """`add` points the object at the cached owner and lists it exactly once."""
    repo, _ = write_repository
    cn = repo.from_mRID("CN-1")
    measurements = cn.measurements
    analog = repo.L.Analog(name="MW Flow 2")
    size_before = len(measurements)
    loaded_before = measurements.loaded_count

    assert measurements.add(analog) is analog
    measurements.add(analog)

    assert analog.PowerSystemResource is cn
    assert len(measurements) == size_before + 1
    # Attached already loaded: reading it back costs no fetch.
    assert measurements.loaded_count == loaded_before + 1
    assert measurements[size_before] is analog
    assert measurements == LazyList(repo, [analog.uri])


def test_collection_add_names_the_field_it_cannot_resolve(write_repository) -> None:
    """Breakers declare no link to a node, so attaching one has no predicate."""
    repo, _ = write_repository
    breaker = repo.L.Breaker(name="B")

    with pytest.raises(
        ValueError,
        match=r"^Cannot resolve a unique relationship field on Breaker for "
        r"'Measurements' \(found 0 candidate\(s\)\)\.$",
    ):
        repo.from_mRID("CN-1").measurements.add(breaker)


def test_declared_empty_relationship_is_attachable(write_repository) -> None:
    """A declared relationship with a None value resolves to an empty collection."""
    repo, _ = write_repository
    terminal_cls = repo.models.get_or_create("Terminal", {"Measurements": Any})
    terminal = terminal_cls.model_validate({"mRID": "TERM-1", "Measurements": None})
    terminal._repo = repo
    terminal._uri = "urn:uuid:term-1"

    measurements = terminal.Measurements

    assert measurements is not None
    assert measurements.create(repo.L.Analog, name="MW Flow 3").Terminal == terminal


def test_status_repr_lists_changes(write_repository) -> None:
    """`repo.status()` renders a human-readable summary of pending changes."""
    repo, _ = write_repository
    repo.L.Analog(name="MW Flow")
    breaker = repo.from_mRID("BRK-1")
    breaker.open = False
    breaker.delete()

    text = repr(repo.status())

    assert "Created" in text
    assert "Modified" in text
    assert "Deleted" in text


def test_commit_persists_created_object(write_repository) -> None:
    """Committing writes new triples so a fresh repository over the same store can see them."""
    repo, store = write_repository
    analog = repo.L.Analog(name="MW Flow", unitSymbol="W")

    repo.commit()

    assert not repo.status().has_changes
    fresh_repo = CIMRepository(store, default_namespace=CIM)
    fetched = fresh_repo.from_uri(analog.uri)
    assert fetched.name == "MW Flow"
    assert fetched.unitSymbol == "W"


def test_commit_persists_modification(write_repository) -> None:
    """Committing a field change updates the underlying triples."""
    repo, store = write_repository
    breaker = repo.from_mRID("BRK-1")
    breaker.open = False

    repo.commit()

    assert not repo.status().has_changes
    fresh_repo = CIMRepository(store, default_namespace=CIM)
    fetched = fresh_repo.from_mRID("BRK-1")
    assert fetched.open is False


def test_commit_cascades_delete_of_referenced_object(write_repository) -> None:
    """Deleting an object referenced elsewhere removes triples on both sides (cascade)."""
    repo, store = write_repository
    cn = repo.from_mRID("CN-1")
    cn.measurements.create(repo.L.Analog, name="MW Flow")
    repo.commit()

    cn_uri = cn.uri
    cn.delete()
    repo.commit()

    fresh_repo = CIMRepository(store, default_namespace=CIM)
    with pytest.raises(ValueError):
        fresh_repo.from_mRID("CN-1")
    assert not any(str(o) == cn_uri for _, _, o in store.graph)


def test_rollback_discards_pending_changes(write_repository) -> None:
    """Rollback restores modified fields, forgets created objects, and touches no triples."""
    repo, store = write_repository
    triples_before = len(store.graph)
    breaker = repo.from_mRID("BRK-1")
    breaker.open = False
    analog = repo.L.Analog(name="MW Flow")

    repo.rollback()

    assert not repo.status().has_changes
    assert repo.from_mRID("BRK-1").open is True
    assert len(store.graph) == triples_before
    with pytest.raises(ValueError):
        repo.from_mRID(analog.mRID)


def test_rollback_clears_deletion_marker(write_repository) -> None:
    """Rollback un-marks a pending deletion."""
    repo, _ = write_repository
    breaker = repo.from_mRID("BRK-1")
    breaker.delete()

    repo.rollback()

    assert not repo.status().has_changes
    assert breaker not in repo.status().deleted


def test_creating_an_object_never_writes_a_collection_placeholder(
    write_repository,
) -> None:
    """A to-many association must not be serialized as a literal.

    Reading an unset capitalized field materializes an empty ``LazyList``
    rather than ``None``, so a naive "write every non-None ontology field"
    loop puts the literal "<LazyList count=0>" into the graph. Each member of
    a collection carries the link on its own side instead.
    """
    repo, store = write_repository

    # ConnectivityNode.Terminals is a declared to-many end, so reading it on a
    # brand-new node yields an empty LazyList rather than None.
    node = repo.L.ConnectivityNode(name="NEW NODE")
    repo.commit()

    written = list(store.graph.triples((URIRef(node.uri), None, None)))
    assert written

    for _subject, predicate, obj in written:
        assert "LazyList" not in str(obj), (
            f"{predicate} was written as a collection placeholder: {obj!r}"
        )
        assert "LazyObject" not in str(obj)

    # The collection end itself must simply be absent.
    assert not list(
        store.graph.objects(
            URIRef(node.uri), URIRef(f"{CIM}ConnectivityNode.Terminals")
        )
    )


def test_created_associations_are_written_as_references(write_repository) -> None:
    """An association value must reach the graph as an IRI, not a literal."""
    repo, store = write_repository
    node = repo.from_mRID("CN-1")

    analog = repo.L.Analog(name="PMU", PowerSystemResource=node)
    repo.commit()

    association = URIRef(f"{CIM}Measurement.PowerSystemResource")
    values = list(store.graph.objects(URIRef(analog.uri), association))

    assert values == [URIRef(node.uri)]
    assert isinstance(values[0], URIRef)


# ======================================================
# Identity and the object cache
# ======================================================


def test_created_objects_are_cached_by_uri_and_mrid(write_repository) -> None:
    repo, _ = write_repository

    analog = repo.L.Analog(mRID="M1", name="Flow")

    assert analog.repo is repo
    assert repo.object_cache["urn:uuid:M1"] is analog
    assert repo.object_cache["M1"] is analog


def test_adding_an_object_built_elsewhere_tracks_it(write_repository) -> None:
    repo, _ = write_repository
    analog = repo.models.get_or_create("Analog", {}).model_validate({"mRID": "M2"})
    analog._uri = "urn:uuid:M2"

    assert repo.add(analog) is analog

    assert analog.repo is repo
    assert repo.object_cache["urn:uuid:M2"] is analog
    assert repo.object_cache["M2"] is analog
    assert analog in repo.status().created


def test_an_object_without_a_uri_cannot_be_added_or_deleted(write_repository) -> None:
    repo, _ = write_repository
    detached = repo.models.get_or_create("Analog", {}).model_validate({"mRID": "M3"})

    with pytest.raises(ValueError, match=r"^Cannot track an object without a URI\.$"):
        repo.add(detached)
    with pytest.raises(ValueError, match=r"^Cannot delete an object without a URI\.$"):
        repo.delete(detached)


def test_committing_a_delete_forgets_the_object(write_repository) -> None:
    repo, _ = write_repository
    breaker = repo.from_mRID("BRK-1")

    breaker.delete()
    repo.commit()

    assert breaker.uri not in repo.object_cache
    assert "BRK-1" not in repo.object_cache


def test_rollback_forgets_created_objects(write_repository) -> None:
    repo, _ = write_repository
    analog = repo.L.Analog(mRID="M4", name="Flow")

    repo.rollback()

    assert analog.uri not in repo.object_cache
    assert "M4" not in repo.object_cache


def test_rollback_restores_every_object_still_cached(write_repository) -> None:
    """An evicted object is skipped; the ones after it are still restored."""
    repo, store = write_repository
    breaker = repo.from_mRID("BRK-1")
    node = repo.from_mRID("CN-1")
    breaker.name = "Evicted"
    node.name = "Changed"
    repo.object_cache.pop(breaker.uri)
    store.reset_counts()

    repo.rollback()

    assert node.name == "CN 1"
    assert breaker.name == "Evicted"
    assert not repo.status().has_changes
    assert store.write_calls == 0


# ======================================================
# Commit ordering
# ======================================================


class _OrderRecordingStore(RecordingRDFStore):
    """Records which kind of batch call reached the backend, in order."""

    def __init__(self, graph) -> None:
        super().__init__(graph)
        self.calls: list[str] = []

    def add_triples(self, triples) -> None:
        self.calls.append("add")
        super().add_triples(triples)

    def remove_triples(self, patterns) -> None:
        self.calls.append("remove")
        super().remove_triples(patterns)


def test_modifications_remove_old_values_before_adding_new_ones() -> None:
    graph = write_ontology_graph()
    add_write_instances(graph)
    store = _OrderRecordingStore(graph)
    repo = CIMRepository(store, default_namespace=CIM)
    breaker = repo.from_mRID("BRK-1")
    breaker.open = False
    breaker.name = "Renamed"

    repo.commit()

    assert store.calls == ["remove", "add"]


def test_an_object_without_a_uri_has_no_empty_collections(write_repository) -> None:
    """Without a URI there is no owner for a collection to attach to."""
    repo, _ = write_repository
    node = repo.models.get_or_create("ConnectivityNode", {}).model_validate({})
    node._repo = repo

    with pytest.raises(AttributeError):
        node.measurements


def test_setting_a_private_name_is_not_a_change(write_repository) -> None:
    repo, _ = write_repository
    breaker = repo.from_mRID("BRK-1")

    breaker._scratch = "anything"

    assert breaker._scratch == "anything"
    assert not repo.status().has_changes


def test_committing_a_creation_types_the_object(write_repository) -> None:
    repo, _ = write_repository
    analog = repo.L.Analog(name="Flow")

    repo.commit()

    assert analog._rdf_type == f"{CIM}Analog"


def test_a_rolled_back_object_is_still_tracked(write_repository) -> None:
    repo, _ = write_repository
    breaker = repo.from_mRID("BRK-1")
    breaker.open = False
    repo.rollback()

    breaker.open = False

    assert breaker.repo is repo
    assert repo.status().modified[breaker.uri]["open"] == (True, False)


def test_changing_a_reference_removes_the_old_one(write_repository) -> None:
    repo, store = write_repository
    node = repo.from_mRID("CN-1")
    analog = repo.L.Analog(name="Flow", PowerSystemResource=node)
    repo.commit()
    other = repo.L.ConnectivityNode(name="CN 2")
    repo.commit()

    analog.PowerSystemResource = other
    repo.commit()

    predicate = URIRef(f"{CIM}Measurement.PowerSystemResource")
    assert list(store.graph.objects(URIRef(analog.uri), predicate)) == [
        URIRef(other.uri)
    ]


def test_without_a_namespace_a_modification_writes_nothing(write_repository) -> None:
    _, store = write_repository
    repo = CIMRepository(store, namespace_mode="explicit")
    breaker = repo.from_mRID("BRK-1")
    breaker.open = False
    store.reset_counts()

    repo.commit()

    assert store.write_calls == 0


def test_deleting_an_evicted_object_still_commits(write_repository) -> None:
    repo, store = write_repository
    breaker = repo.from_mRID("BRK-1")
    breaker.delete()
    repo.invalidate_caches()
    repo.object_cache.clear()

    repo.commit()

    assert (URIRef(breaker.uri), None, None) not in store.graph


def test_each_empty_collection_is_resolved_on_its_own(write_repository) -> None:
    """An unresolvable name on one class must not answer for another."""
    repo, _ = write_repository
    breaker = repo.from_mRID("BRK-1")
    node = repo.from_mRID("CN-1")
    with pytest.raises(AttributeError):
        breaker.Nothings

    assert len(node.measurements) == 0


def test_a_collection_loaded_from_data_attaches_by_its_owner_type(
    write_repository,
) -> None:
    """A reverse collection read from the graph knows its owner only by URI."""
    repo, store = write_repository
    store.graph.add(
        (
            URIRef("http://grid/t-1"),
            URIRef(f"{CIM}Terminal.ConnectivityNode"),
            URIRef(CN_URI),
        )
    )
    store.graph.add(
        (
            URIRef("http://grid/t-1"),
            URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
            URIRef(f"{CIM}Terminal"),
        )
    )
    node = repo.from_mRID("CN-1")
    terminal = repo.L.Terminal(name="T2")

    node.Terminals.add(terminal)

    assert terminal.ConnectivityNode is node


def test_a_modification_of_an_evicted_object_asks_nothing(write_repository) -> None:
    """Without the object there is no class to look a predicate up for."""
    repo, store = write_repository
    breaker = repo.from_mRID("BRK-1")
    breaker.open = False
    repo.object_cache.pop(breaker.uri)
    store.reset_counts()

    with repo.measure() as work:
        repo.commit()

    assert work.queries == 0
    assert store.write_calls == 0
