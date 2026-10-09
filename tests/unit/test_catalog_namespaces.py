"""The predicate catalog spans every namespace the data states, in one query."""

from __future__ import annotations

import pytest
from rdflib import Literal, URIRef

from lazycim import CIMRepository
from lazycim._catalog import PredicateCatalog

from ..conftest import RecordingRDFStore
from ..fixtures.namespaces import (
    BOUNDARY_POINT,
    CIM,
    CONTINGENCY_EQUIPMENT,
    CU,
    EU,
    EU_DATA,
    LINE,
    NC,
    bound_multi_namespace_graph,
    multi_namespace_graph,
)


@pytest.fixture
def mixed():
    store = RecordingRDFStore(multi_namespace_graph())
    return CIMRepository(store, default_namespace=CIM), store


# ======================================================
# One query, every namespace
# ======================================================


def test_the_catalog_is_one_query_whatever_namespaces_are_asked_about(mixed):
    repo, _ = mixed

    with repo.measure() as work:
        repo._predicates.named(CIM, "name")
        repo._predicates.named(CU, "name")
        repo._predicates.named(EU, "fromEndName")
        repo._predicates.named_any("shortName")
        repo._predicates.owned_by_any("Terminal")
        repo._predicates.data_namespaces()

    assert work.by_kind == {"catalog": 1}


def test_named_stays_within_its_namespace(mixed):
    repo, _ = mixed

    assert repo._predicates.named(CIM, "name") == (
        f"{CIM}IdentifiedObject.name",
        f"{CIM}Terminal.name",
    )
    assert repo._predicates.named(CU, "name") == (f"{CU}IdentifiedObject.name",)
    assert repo._predicates.named(EU, "name") == ()
    assert repo._predicates.named("http://nowhere/ns#", "name") == ()


def test_named_any_spans_namespaces(mixed):
    repo, _ = mixed

    assert repo._predicates.named_any("shortName") == (
        f"{EU}IdentifiedObject.shortName",
        f"{EU_DATA}IdentifiedObject.shortName",
    )
    assert repo._predicates.named_any("mRID") == (
        f"{CIM}IdentifiedObject.mRID",
        f"{CU}IdentifiedObject.mRID",
    )
    assert repo._predicates.named_any("unknown") == ()


def test_owned_by_any_spans_namespaces_and_filters_by_target(mixed):
    repo, _ = mixed

    assert repo._predicates.owned_by_any("BoundaryPoint") == (
        f"{EU}BoundaryPoint.ConnectivityNode",
        f"{EU}BoundaryPoint.fromEndName",
    )
    assert repo._predicates.owned_by_any("BoundaryPoint", "ConnectivityNode") == (
        f"{EU}BoundaryPoint.ConnectivityNode",
    )
    # Whole name after the dot, not a suffix of it.
    assert repo._predicates.owned_by_any("BoundaryPoint", "Node") == ()
    assert repo._predicates.owned_by_any("ContingencyElement") == (
        f"{CU}ContingencyElement.Contingency",
    )


def test_a_predicate_is_listed_with_the_types_that_state_it(mixed):
    repo, _ = mixed

    assert f"{CIM}Terminal.name" in repo._predicates.used_on(f"{CIM}Terminal")
    assert f"{CIM}Terminal.name" not in repo._predicates.used_on(f"{CIM}ACLineSegment")
    assert repo._predicates.used_on("http://nowhere/ns#Thing") == frozenset()


def test_the_names_the_data_states_are_grouped_by_namespace(mixed):
    repo, _ = mixed

    names = repo._predicates.data_namespaces()

    assert names[EU_DATA] == {
        "IdentifiedObject.shortName",
        "OperationalLimitType",
        "OperationalLimitType.kind",
        "OperationalLimitType.direction",
        "OperationalLimitType.acceptableDuration",
        "LimitKind.highVoltage",
    }
    assert names[EU] == {
        "BoundaryPoint",
        "BoundaryPoint.ConnectivityNode",
        "BoundaryPoint.fromEndName",
        "IdentifiedObject.shortName",
        # The graph holds its own RDFS, whose enumeration value is typed.
        "LimitKind",
    }
    assert "ContingencyElement.Contingency" in names[CU]
    assert "Contingency" in names[NC]
    # rdf:type is how a type is stated, not a name the data states.
    assert not any("type" == local for found in names.values() for local in found)


def test_without_a_registry_a_namespace_ends_at_the_last_separator():
    rows = [
        {"predicate": "http://a/ns#X.p", "type": "http://a/ns#X"},
        {"predicate": "http://b/ns/Y.q"},
        {"predicate": "plain"},
        {"value": "http://a/ns#Kind.one"},
    ]
    catalog = PredicateCatalog(lambda query, **kw: rows)

    assert catalog.data_namespaces() == {
        "http://a/ns#": {"X.p", "X", "Kind.one"},
        "http://b/ns/": {"Y.q"},
        "": {"plain"},
    }


# ======================================================
# Commits keep it current
# ======================================================


def test_a_commit_adds_its_predicates_to_the_catalog(mixed):
    repo, _ = mixed
    assert repo._predicates.named_any("fromEndName") == (
        f"{EU}BoundaryPoint.fromEndName",
    )

    point = repo.L.BoundaryPoint(name="B", fromEndName="South")
    repo.commit()

    with repo.measure() as work:
        assert f"{EU}BoundaryPoint.fromEndName" in repo._predicates.used_on(
            f"{EU}BoundaryPoint"
        )
        assert repo._predicates.used_on(f"{EU}BoundaryPoint") >= {
            f"{CIM}IdentifiedObject.name",
            f"{EU}BoundaryPoint.fromEndName",
        }
    assert work.queries == 0
    assert point.name == "B"


def test_a_commit_into_an_unread_catalog_costs_nothing(mixed):
    repo, _ = mixed
    repo.L.BoundaryPoint(name="B")

    with repo.measure() as work:
        repo.commit()

    assert "catalog" not in work.by_kind


def test_a_modification_adds_the_new_predicate_for_the_objects_type(mixed):
    repo, _ = mixed
    repo._predicates.named_any("r")
    line = repo.from_uri(LINE)
    assert f"{CIM}Conductor.x" in repo._predicates.used_on(f"{CIM}ACLineSegment")

    line.r = 0.5
    repo.commit()

    assert f"{CIM}Conductor.r" in repo._predicates.used_on(f"{CIM}ACLineSegment")


def test_invalidating_the_caches_rereads_the_catalog(mixed):
    repo, _ = mixed
    repo._predicates.named_any("name")

    repo.invalidate_caches(instances=False)
    with repo.measure() as work:
        repo._predicates.named_any("name")

    assert work.by_kind == {"catalog": 1}


# ======================================================
# mRID across namespaces
# ======================================================


def test_a_network_code_object_is_found_by_its_mrid_in_cu(mixed):
    repo, _ = mixed

    assert repo.from_mRID("CE-1").uri == CONTINGENCY_EQUIPMENT
    assert repo.from_mRID("CO-1").uri.endswith("Contingency_1")


def test_the_mrid_lookup_binds_every_namespaces_mrid_predicate(mixed):
    repo, store = mixed

    repo.from_mRID("CE-1")

    lookup = next(q for q in store.queries if "SELECT ?s" in q)
    assert f"<{CIM}IdentifiedObject.mRID>" in lookup
    assert f"<{CU}IdentifiedObject.mRID>" in lookup


def test_a_default_namespace_object_is_still_found_by_its_mrid(mixed):
    repo, _ = mixed

    assert repo.from_mRID("LINE-1").uri == LINE
    assert repo.from_mRID("BP-1").uri == BOUNDARY_POINT


def test_an_mrid_in_a_namespace_the_ontology_never_names_is_found():
    graph = bound_multi_namespace_graph()
    graph.add(
        (
            URIRef("http://grid/odd"),
            URIRef("http://other/ns#IdentifiedObject.mRID"),
            Literal("ODD-1"),
        )
    )
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    assert repo.from_mRID("ODD-1").uri == "http://grid/odd"


def test_the_mrid_lookup_scans_when_no_namespace_is_known():
    store = RecordingRDFStore(bound_multi_namespace_graph())
    repo = CIMRepository(store, namespace_mode="explicit")

    assert repo.from_mRID("LINE-1").uri == LINE
    lookup = next(q for q in store.queries if "SELECT ?s" in q)
    assert "VALUES" not in lookup


def test_the_catalog_lists_enumeration_values_and_types_of_the_data(mixed):
    repo, _ = mixed

    names = repo._predicates.data_namespaces()

    assert "LimitKind.highVoltage" in names[EU_DATA]
