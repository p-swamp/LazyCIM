"""Unit tests for committing changes in batches.

A commit used to call the backend once per triple, and the GraphDB backend
turns each call into its own HTTP request -- so creating a hundred objects
meant a thousand round trips.
"""

import pytest
from rdflib import Literal, URIRef

from lazycim import CIMRepository
from lazycim.backend import GraphBackendModel

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import (
    BREAKER_URI,
    CIM,
    XSD_STRING,
    add_property,
    add_write_instances,
    write_ontology_graph,
)


class SingleTripleStore(RecordingRDFStore):
    """A duck-typed store that only knows the single-triple methods.

    Third-party backends predate the batch API and do not subclass the
    Protocol, so the repository has to probe rather than assume.
    """

    add_triples = None
    remove_triples = None

    def __getattribute__(self, name):
        if name in {"add_triples", "remove_triples"}:
            raise AttributeError(name)
        return super().__getattribute__(name)


def build_repository(store_class=RecordingRDFStore):
    graph = write_ontology_graph()
    add_write_instances(graph)
    store = store_class(graph)
    return CIMRepository(store, default_namespace=CIM), store


@pytest.fixture
def write_repo():
    return build_repository()


# ======================================================
# Batching
# ======================================================


def test_creating_many_objects_is_a_bounded_number_of_calls(write_repo):
    repo, store = write_repo
    for index in range(25):
        repo.L.Analog(name=f"MEAS {index}", unitSymbol="W")
    store.reset_counts()

    repo.commit()

    assert store.write_calls <= 2
    assert store.triples_written >= 25 * 3


def test_every_created_triple_still_reaches_the_graph(write_repo):
    repo, store = write_repo
    analog = repo.L.Analog(name="MW Flow", unitSymbol="W")

    repo.commit()

    fresh = CIMRepository(store, default_namespace=CIM)
    loaded = fresh.from_uri(analog.uri)
    assert loaded.name == "MW Flow"
    assert loaded.unitSymbol == "W"


def test_an_object_that_is_no_identified_object_gets_no_mrid_statement():
    # A PositionPoint is not an IdentifiedObject in CIM, so it has no mRID to
    # state: writing one would put an undeclared attribute into the exchange.
    graph = write_ontology_graph()
    add_property(
        graph, f"{CIM}PositionPoint.xPosition", f"{CIM}PositionPoint", XSD_STRING
    )
    store = RecordingRDFStore(graph)
    repo = CIMRepository(store, default_namespace=CIM)

    point = repo.L.PositionPoint(xPosition="4.40")
    repo.commit()

    subject = URIRef(point.uri)
    assert (
        subject,
        URIRef(f"{CIM}PositionPoint.xPosition"),
        Literal("4.40"),
    ) in store.graph
    assert (subject, URIRef(f"{CIM}IdentifiedObject.mRID"), None) not in store.graph


def test_an_identified_object_still_states_its_mrid(write_repo):
    repo, store = write_repo

    analog = repo.L.Analog(name="MW Flow")
    repo.commit()

    assert (
        URIRef(analog.uri),
        URIRef(f"{CIM}IdentifiedObject.mRID"),
        Literal(analog.mRID),
    ) in store.graph


def test_modifying_many_objects_is_a_bounded_number_of_calls(write_repo):
    repo, store = write_repo
    breaker = repo.from_mRID("BRK-1")
    node = repo.from_mRID("CN-1")
    breaker.name = "RENAMED BREAKER"
    node.name = "RENAMED NODE"
    store.reset_counts()

    repo.commit()

    # One removal run and one addition run, not one call per field.
    assert store.write_calls <= 2


def test_deleting_many_objects_is_a_bounded_number_of_calls(write_repo):
    repo, store = write_repo
    repo.from_mRID("BRK-1").delete()
    repo.from_mRID("CN-1").delete()
    store.reset_counts()

    repo.commit()

    assert store.write_calls <= 2


# ======================================================
# Ordering
# ======================================================


def test_a_creation_is_not_undone_by_a_later_deletion(write_repo):
    """Reordering adds ahead of removes would let a removal match a new triple."""
    repo, store = write_repo
    analog = repo.L.Analog(name="KEEP ME", unitSymbol="W")
    repo.from_mRID("BRK-1").delete()

    repo.commit()

    assert (
        URIRef(analog.uri),
        URIRef(f"{CIM}IdentifiedObject.name"),
        None,
    ) not in ((None, None, None),)
    fresh = CIMRepository(store, default_namespace=CIM)
    assert fresh.from_uri(analog.uri).name == "KEEP ME"


def test_a_modification_replaces_rather_than_duplicates(write_repo):
    repo, store = write_repo
    breaker = repo.from_mRID("BRK-1")

    breaker.name = "RENAMED"
    repo.commit()

    names = list(
        store.graph.objects(URIRef(breaker.uri), URIRef(f"{CIM}IdentifiedObject.name"))
    )
    assert [str(name) for name in names] == ["RENAMED"]


def test_a_modification_removes_only_the_old_value(write_repo):
    """A second value under the same predicate is not the one being replaced."""
    repo, store = write_repo
    name = URIRef(f"{CIM}IdentifiedObject.name")
    breaker = repo.from_mRID("BRK-1")
    store.graph.add((URIRef(breaker.uri), name, Literal("Alias")))

    breaker.name = "RENAMED"
    repo.commit()

    names = {str(value) for value in store.graph.objects(URIRef(breaker.uri), name)}
    assert names == {"Alias", "RENAMED"}


def test_a_modification_replaces_an_untyped_literal():
    # CIM/XML carries no datatypes, so a loaded value is stored as the plain
    # literal "true" while the repository only ever sees the coerced True.
    graph = write_ontology_graph()
    add_write_instances(graph)
    open_predicate = URIRef(f"{CIM}Breaker.open")
    graph.set((URIRef(BREAKER_URI), open_predicate, Literal("true")))
    store = RecordingRDFStore(graph)
    repo = CIMRepository(store, default_namespace=CIM)
    breaker = repo.from_mRID("BRK-1")
    assert breaker.open is True

    breaker.open = False
    repo.commit()

    values = list(store.graph.objects(URIRef(breaker.uri), open_predicate))
    assert [str(value) for value in values] == ["false"]


def test_a_modification_replaces_an_untyped_false(write_repo):
    repo, store = write_repo
    open_predicate = URIRef(f"{CIM}Breaker.open")
    store.graph.set((URIRef(BREAKER_URI), open_predicate, Literal("false")))
    breaker = repo.from_mRID("BRK-1")
    assert breaker.open is False

    breaker.open = True
    repo.commit()

    values = list(store.graph.objects(URIRef(breaker.uri), open_predicate))
    assert [str(value) for value in values] == ["true"]


def test_a_delete_still_cascades_to_references(write_repo):
    repo, store = write_repo
    node = repo.from_mRID("CN-1")
    node.measurements.create(repo.L.Analog, name="MW Flow")
    repo.commit()

    node_uri = node.uri
    node.delete()
    repo.commit()

    assert not any(str(obj) == node_uri for _, _, obj in store.graph)
    assert not any(str(subject) == node_uri for subject, _, _ in store.graph)


def test_committing_nothing_touches_the_backend(write_repo):
    repo, store = write_repo
    store.reset_counts()

    repo.commit()

    assert store.write_calls == 0


# ======================================================
# Backends without batch support
# ======================================================


def test_a_single_triple_backend_still_works():
    repo, store = build_repository(SingleTripleStore)
    analog = repo.L.Analog(name="MW Flow", unitSymbol="W")

    repo.commit()

    fresh = CIMRepository(store, default_namespace=CIM)
    assert fresh.from_uri(analog.uri).name == "MW Flow"


def test_a_single_triple_backend_falls_back_to_one_call_per_triple():
    repo, store = build_repository(SingleTripleStore)
    repo.L.Analog(name="MW Flow", unitSymbol="W")
    store.reset_counts()

    repo.commit()

    assert store.write_calls == store.triples_written
    assert store.write_calls >= 3


def test_a_single_triple_backend_still_deletes():
    repo, store = build_repository(SingleTripleStore)
    breaker = repo.from_mRID("BRK-1")
    uri = breaker.uri

    breaker.delete()
    repo.commit()

    assert not any(str(subject) == uri for subject, _, _ in store.graph)
    # Only the breaker's triples went, one exact pattern at a time.
    assert repo.from_mRID("CN-1").name == "CN 1"


def test_a_single_triple_backend_also_deletes_references_to_the_object():
    repo, store = build_repository(SingleTripleStore)
    store.graph.add(
        (
            URIRef("http://grid/m1"),
            URIRef(f"{CIM}Measurement.Breaker"),
            URIRef(BREAKER_URI),
        )
    )

    repo.from_mRID("BRK-1").delete()
    repo.commit()

    assert (None, None, URIRef(BREAKER_URI)) not in store.graph


def test_a_single_triple_backend_replaces_only_the_modified_predicate():
    """Removing the old value must not take a same-valued sibling with it."""
    repo, store = build_repository(SingleTripleStore)
    sibling = (
        URIRef(BREAKER_URI),
        URIRef(f"{CIM}IdentifiedObject.description"),
        Literal("Breaker 1"),
    )
    store.graph.add(sibling)
    breaker = repo.from_mRID("BRK-1")

    breaker.name = "Renamed"
    repo.commit()

    assert sibling in store.graph


# ======================================================
# Protocol defaults
# ======================================================


def test_the_protocol_loops_when_a_backend_only_writes_one_triple():
    calls: list[tuple] = []

    class _Backend(GraphBackendModel):
        def execute(self, query):  # pragma: no cover - not exercised here
            return {}

        @classmethod
        def from_env(cls, name="<name>"):  # pragma: no cover
            return cls()

        def to_CIMGraph_backend(self):  # pragma: no cover
            raise NotImplementedError

        def add_triple(self, subject, predicate, obj):
            calls.append(("add", subject, predicate, obj))

        def remove_triple(self, subject, predicate=None, obj=None):
            calls.append(("remove", subject, predicate, obj))

    backend = _Backend()
    backend.add_triples([("s1", "p", "o"), ("s2", "p", "o")])
    backend.remove_triples([("s1", None, None), ("s2", "p", "o")])

    assert calls == [
        ("add", "s1", "p", "o"),
        ("add", "s2", "p", "o"),
        ("remove", "s1", None, None),
        ("remove", "s2", "p", "o"),
    ]
