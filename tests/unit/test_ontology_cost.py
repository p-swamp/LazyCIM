"""Unit tests for what ontology resolution costs, and that it costs it once.

Schema discovery is pure lookup against triples that do not change while a
repository is open, so every one of these paths should be paid for once and
then be free. These tests pin that, because the failure mode is invisible:
the answers stay correct, only the query count grows.
"""

import pytest

from lazycim import CIMRepository
from lazycim.constants import RDF_TYPE

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import (
    ACLINESEGMENT_CHAIN,
    CIM,
    XSD_FLOAT,
    XSD_STRING,
    add_property,
    add_subclass_chain,
    graph_from_triples,
)


@pytest.fixture
def cim_model() -> tuple[CIMRepository, RecordingRDFStore]:
    """A six-deep hierarchy with declared properties and a reverse collection."""
    graph = graph_from_triples(
        [
            ("http://grid/line-1", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/line-1", f"{CIM}IdentifiedObject.mRID", "LINE-1"),
            ("http://grid/line-1", f"{CIM}IdentifiedObject.name", "LINE ONE"),
        ]
    )
    add_subclass_chain(graph, ACLINESEGMENT_CHAIN)
    add_subclass_chain(graph, [f"{CIM}Terminal", f"{CIM}IdentifiedObject"])
    add_property(
        graph, f"{CIM}IdentifiedObject.mRID", f"{CIM}IdentifiedObject", XSD_STRING
    )
    add_property(
        graph, f"{CIM}IdentifiedObject.name", f"{CIM}IdentifiedObject", XSD_STRING
    )
    add_property(graph, f"{CIM}Conductor.r", f"{CIM}Conductor", XSD_FLOAT)
    add_property(graph, f"{CIM}Conductor.x", f"{CIM}Conductor", XSD_FLOAT)
    add_property(
        graph,
        f"{CIM}Terminal.ConductingEquipment",
        f"{CIM}Terminal",
        f"{CIM}ConductingEquipment",
    )
    store = RecordingRDFStore(graph)
    return CIMRepository(store, default_namespace=CIM), store


# ======================================================
# rdfs:range lookups
# ======================================================


def test_a_predicate_range_is_cached(cim_model):
    repo, store = cim_model
    predicate = f"{CIM}Terminal.ConductingEquipment"
    first = repo._ontology.range_of(predicate)

    store.reset_counts()
    second = repo._ontology.range_of(predicate)

    assert second == first == f"{CIM}ConductingEquipment"
    assert store.query_count == 0


def test_an_undeclared_range_is_cached_as_absent(cim_model):
    """A negative result must be remembered too, or it is re-queried forever."""
    repo, store = cim_model

    assert repo._ontology.range_of(f"{CIM}Nothing.declared") is None

    store.reset_counts()
    assert repo._ontology.range_of(f"{CIM}Nothing.declared") is None
    assert store.query_count == 0


# ======================================================
# Schema discovery
# ======================================================


def test_once_the_schema_is_read_a_class_schema_costs_nothing(cim_model):
    repo, store = cim_model
    repo._ontology.chain(f"{CIM}ACLineSegment")

    store.reset_counts()
    schema = repo._ontology.schema(f"{CIM}ACLineSegment")

    assert {"mRID", "name", "r", "x"} <= set(schema)
    assert (schema["mRID"], schema["name"], schema["r"]) == (str, str, float)
    assert store.query_count == 0


def test_once_the_schema_is_read_the_ontology_schema_costs_nothing(cim_model):
    repo, store = cim_model
    repo._ontology.chain(f"{CIM}ACLineSegment")

    store.reset_counts()
    schema = repo._ontology.ontology_schema("ACLineSegment", CIM)

    assert schema["r"][1] == f"{CIM}Conductor.r"
    assert store.query_count == 0


def test_the_whole_schema_is_one_query_whatever_classes_follow(cim_model):
    repo, _ = cim_model
    ontology = repo._ontology

    with repo.measure() as work:
        ontology.ontology_schema("ACLineSegment", CIM)
        ontology.range_of(f"{CIM}Terminal.ConductingEquipment")
        ontology.chain(f"{CIM}Terminal")
        ontology.descendants(f"{CIM}Equipment")
        ontology.domain_properties([f"{CIM}Terminal"])

    # The schema, and the one-off read of the store's namespaces (the top of a
    # chain asks whether it is an alias of another class).
    assert work.by_kind == {"ontology": 2}


def test_a_store_that_cannot_answer_the_whole_schema_is_asked_class_by_class(
    cim_model,
):
    repo, store = cim_model
    answer = store.execute

    def refusing_the_schema_read(query):
        if "?child ?parent ?property" in query:
            raise ValueError("the store is away")
        return answer(query)

    store.execute = refusing_the_schema_read

    assert repo._ontology.chain(f"{CIM}ACLineSegment") == ACLINESEGMENT_CHAIN
    assert (
        repo._ontology.range_of(f"{CIM}Terminal.ConductingEquipment")
        == f"{CIM}ConductingEquipment"
    )
    assert "r" in repo._ontology.schema(f"{CIM}ACLineSegment")


def test_domain_properties_carry_their_range_for_every_class_asked(cim_model):
    repo, _ = cim_model

    by_class = repo._ontology.domain_properties([f"{CIM}Conductor", f"{CIM}Equipment"])

    assert by_class == {
        f"{CIM}Conductor": [
            (f"{CIM}Conductor.r", XSD_FLOAT),
            (f"{CIM}Conductor.x", XSD_FLOAT),
        ],
        f"{CIM}Equipment": [],
    }


def test_the_ontology_schema_types_each_field_and_always_has_an_mrid():
    """mRID is implied even when the ontology does not declare it."""
    graph = graph_from_triples([])
    add_subclass_chain(graph, [f"{CIM}Breaker", f"{CIM}Switch"])
    add_property(graph, f"{CIM}Switch.ratedCurrent", f"{CIM}Switch", XSD_FLOAT)
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    schema = repo._ontology.ontology_schema("Breaker", CIM)

    assert schema == {
        "mRID": (str, f"{CIM}IdentifiedObject.mRID"),
        "ratedCurrent": (float, f"{CIM}Switch.ratedCurrent"),
    }


def test_an_ancestor_property_wins_over_a_leaf_of_the_same_name():
    """Preserves the existing override order: the most distant ancestor wins.

    `_write_modification` depends on it, because that is what makes `name`
    resolve to the IdentifiedObject.name predicate rather than a subclass's.
    """
    graph = graph_from_triples([])
    add_subclass_chain(graph, [f"{CIM}Breaker", f"{CIM}IdentifiedObject"])
    add_property(graph, f"{CIM}Breaker.name", f"{CIM}Breaker", XSD_STRING)
    add_property(
        graph, f"{CIM}IdentifiedObject.name", f"{CIM}IdentifiedObject", XSD_STRING
    )
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    schema = repo._ontology.ontology_schema("Breaker", CIM)

    assert schema["name"][1] == f"{CIM}IdentifiedObject.name"


def test_schema_discovery_is_unaffected_by_a_missing_ontology():
    """An ontology-less store still yields a discovery-built model."""
    graph = graph_from_triples(
        [
            ("http://grid/line-1", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/line-1", f"{CIM}IdentifiedObject.mRID", "LINE-1"),
            ("http://grid/line-1", f"{CIM}Conductor.r", "0.052"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    line = repo.from_uri("http://grid/line-1")

    assert line.mRID == "LINE-1"
    assert line.r == 0.052


# ======================================================
# Attribute access on absent collections
# ======================================================


def test_touching_an_absent_collection_repeatedly_is_free(cim_model):
    """`__getattribute__` resolves an empty collection on every None-valued
    capitalized attribute, and that resolution used to run a range query per
    ontology predicate -- every single time.
    """
    repo, store = cim_model
    line = repo.from_uri("http://grid/line-1")
    line.Terminals  # Warm whatever this costs the first time.

    store.reset_counts()
    for _ in range(25):
        line.Terminals

    assert store.query_count == 0


def test_an_unresolvable_collection_is_also_remembered(cim_model):
    repo, store = cim_model
    line = repo.from_uri("http://grid/line-1")

    with pytest.raises(AttributeError):
        line.Nonexistents
    store.reset_counts()
    for _ in range(10):
        with pytest.raises(AttributeError):
            line.Nonexistents

    assert store.query_count == 0


def test_resolving_an_absent_collection_still_returns_an_attachable_list(cim_model):
    """Caching the outcome must not turn the collection into a shared object."""
    repo, _store = cim_model
    line = repo.from_uri("http://grid/line-1")

    first = line.Terminals
    second = line.Terminals

    assert first is not second
    assert len(first) == 0
    assert first._owner_uri == line.uri


# ======================================================
# Invalidation
# ======================================================


def test_invalidate_caches_forces_rediscovery(cim_model):
    repo, store = cim_model
    repo._ontology.schema(f"{CIM}ACLineSegment")
    repo._ontology.range_of(f"{CIM}Terminal.ConductingEquipment")

    repo.invalidate_caches()
    store.reset_counts()
    repo._ontology.schema(f"{CIM}ACLineSegment")

    assert store.query_count > 0


def test_invalidate_caches_can_keep_loaded_objects(cim_model):
    repo, _store = cim_model
    line = repo.from_uri("http://grid/line-1")

    repo.invalidate_caches(instances=False)

    assert repo.from_uri("http://grid/line-1") is line


def test_invalidate_caches_can_drop_loaded_objects(cim_model):
    repo, _store = cim_model
    line = repo.from_uri("http://grid/line-1")

    repo.invalidate_caches()

    assert repo.from_uri("http://grid/line-1") is not line


@pytest.mark.parametrize("change", ["modify", "delete"])
def test_invalidate_caches_keeps_each_kind_of_pending_change(cim_model, change):
    repo, _store = cim_model
    line = repo.from_uri("http://grid/line-1")
    if change == "modify":
        line.name = "RENAMED"
    else:
        line.delete()

    repo.invalidate_caches()

    assert repo.object_cache["http://grid/line-1"] is line


def test_invalidate_caches_keeps_pending_changes(cim_model):
    """Dropping caches must not discard uncommitted work."""
    repo, _store = cim_model
    line = repo.from_uri("http://grid/line-1")
    line.name = "RENAMED"

    repo.invalidate_caches()

    assert repo.status().has_changes is True
