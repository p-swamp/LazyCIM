"""Creating, linking, editing and querying across namespaces.

``tests/unit/test_namespace_baseline.py`` pins the cases that were broken and the
ones that must not move; these cover the choices a repository now makes for a
class that its default namespace does not declare, and the settings that steer
them.
"""

from __future__ import annotations

import warnings

import pytest
from rdflib import Graph, Literal, URIRef

from lazycim import (
    AmbiguousNameError,
    AmbiguousNameWarning,
    CIMRepository,
    L,
    NamespaceWarning,
)
from lazycim.lazy import LazyList

from ..conftest import RecordingRDFStore, reported_outside_lazycim
from ..fixtures.graphs import RDF_TYPE, add_property, add_subclass_chain
from ..fixtures.namespaces import (
    BOUNDARY_POINT,
    CIM,
    CONTINGENCY_EQUIPMENT,
    CU,
    CU_EQUIPMENT,
    EQUIPMENT,
    EU,
    LINE,
    NODE,
    bound_multi_namespace_graph,
)


def make(**options):
    store = RecordingRDFStore(bound_multi_namespace_graph())
    options.setdefault("default_namespace", CIM)
    return CIMRepository(store, **options), store


def objects(store, subject, predicate):
    return set(store.graph.objects(URIRef(subject), URIRef(predicate)))


# ======================================================
# Creating an object
# ======================================================


def test_a_class_only_another_namespace_declares_is_created_there():
    repo, store = make()

    point = repo.L.BoundaryPoint(name="B", fromEndName="South")
    repo.commit()

    assert objects(store, point.uri, RDF_TYPE) == {URIRef(f"{EU}BoundaryPoint")}
    assert objects(store, point.uri, f"{EU}BoundaryPoint.fromEndName") == {
        Literal("South")
    }
    assert type(point)._class_iri == f"{EU}BoundaryPoint"


def test_a_class_the_default_namespace_declares_is_created_there_without_a_word():
    repo, store = make()

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        line = repo.L.ACLineSegment(name="N")
    repo.commit()

    assert objects(store, line.uri, RDF_TYPE) == {URIRef(f"{CIM}ACLineSegment")}


def test_a_name_two_namespaces_declare_is_created_in_the_default_one_with_a_warning():
    repo, store = make()

    with pytest.warns(AmbiguousNameWarning) as caught:
        equipment = repo.L.Equipment(name="E")
    repo.commit()

    assert objects(store, equipment.uri, RDF_TYPE) == {URIRef(f"{CIM}Equipment")}
    assert "cu:Equipment" in str(caught[0].message)
    assert reported_outside_lazycim(caught[0])


def test_a_default_namespace_that_sorts_last_is_still_the_pick():
    # The pick is the default, not whichever candidate sorts first.
    repo, store = make(default_namespace=CU)

    with pytest.warns(AmbiguousNameWarning):
        equipment = repo.L.Equipment(name="E")
    repo.commit()

    assert objects(store, equipment.uri, RDF_TYPE) == {URIRef(f"{CU}Equipment")}


def test_the_warning_is_given_once_for_a_name():
    repo, _ = make()

    with pytest.warns(AmbiguousNameWarning):
        repo.L.Equipment(name="E")
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        repo.L.Equipment(name="F")


def test_a_search_order_settles_the_name():
    repo, store = make(search_order=["cu"], ambiguity="order")

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        equipment = repo.L.Equipment(name="E")
    repo.commit()

    assert objects(store, equipment.uri, RDF_TYPE) == {URIRef(f"{CU}Equipment")}


def test_a_search_order_settles_the_name_with_a_warning_by_default():
    repo, _ = make(search_order=["cu"])

    with pytest.warns(AmbiguousNameWarning):
        equipment = repo.L.Equipment(name="E")

    assert type(equipment)._class_iri == f"{CU}Equipment"


def test_strict_mode_refuses_to_guess():
    repo, _ = make(ambiguity="strict")

    with pytest.raises(AmbiguousNameError) as error:
        repo.L.Equipment(name="E")

    assert set(error.value.candidates) == {f"{CIM}Equipment", f"{CU}Equipment"}
    assert repo._created == {}


@pytest.mark.parametrize("namespace", [CU, "cu", CU.rstrip("#")])
def test_naming_the_namespace_settles_the_name_whatever_the_policy(namespace):
    repo, store = make(ambiguity="strict")

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        equipment = repo.L.Equipment(namespace=namespace, name="E")
    repo.commit()

    assert objects(store, equipment.uri, RDF_TYPE) == {URIRef(f"{CU}Equipment")}


def test_a_prefix_names_the_namespace_without_discovery_in_explicit_mode():
    repo, store = make(namespace_mode="explicit", namespaces={"eu": EU})

    point = repo.L.BoundaryPoint(namespace="eu", name="B")

    assert type(point)._class_iri == f"{EU}BoundaryPoint"
    assert store.query_count > 0  # the ontology of the class, not discovery
    assert not any("subClassOf" in q and "UNION" in q for q in store.queries)


def test_a_class_nothing_declares_is_created_in_the_default_namespace_and_refused():
    repo, _ = make()

    with pytest.raises(TypeError, match="Gadget has no ontology field"):
        repo.L.Gadget(colour="red")


def test_a_repository_without_a_default_creates_what_the_ontology_declares():
    repo, store = make(default_namespace=None)

    point = repo.L.BoundaryPoint(name="B")
    repo.commit()

    assert objects(store, point.uri, RDF_TYPE) == {URIRef(f"{EU}BoundaryPoint")}


def test_a_repository_without_a_default_cannot_create_what_nothing_declares():
    repo, _ = make(default_namespace=None)

    with pytest.raises(ValueError, match="no default_namespace"):
        repo.L.Gadget(name="G")


def test_an_explicit_repository_without_a_default_cannot_create_without_a_namespace():
    repo, _ = make(default_namespace=None, namespace_mode="explicit")

    with pytest.raises(ValueError, match="no default_namespace"):
        repo.L.BoundaryPoint(name="B")


# ======================================================
# Linking objects
# ======================================================


def test_an_object_is_created_in_a_collection_of_another_namespace():
    repo, store = make()
    node = repo.from_uri(NODE)

    point = node.BoundaryPoints.create(repo.L.BoundaryPoint, name="B2")
    repo.commit()

    assert objects(store, point.uri, RDF_TYPE) == {URIRef(f"{EU}BoundaryPoint")}
    assert objects(store, point.uri, f"{EU}BoundaryPoint.ConnectivityNode") == {
        URIRef(NODE)
    }
    assert isinstance(node.BoundaryPoints, LazyList)
    assert point.uri in node.BoundaryPoints._uris


def test_a_new_object_of_a_default_class_gets_a_collection_of_another_namespace():
    repo, store = make()
    node = repo.L.ConnectivityNode(name="N")

    point = node.BoundaryPoints.create(repo.L.BoundaryPoint, name="B")
    repo.commit()

    assert objects(store, point.uri, f"{EU}BoundaryPoint.ConnectivityNode") == {
        URIRef(node.uri)
    }


def test_the_collection_of_a_class_exists_in_its_own_namespace_only():
    repo, _ = make()
    cu_equipment = repo.from_uri(CU_EQUIPMENT)
    cim_equipment = repo.from_uri(EQUIPMENT)

    assert isinstance(cu_equipment.ContingencyEquipments, LazyList)
    with pytest.raises(AttributeError):
        cim_equipment.ContingencyEquipments


def test_a_cu_range_does_not_accept_a_cim_owner_and_says_so():
    repo, _ = make()
    cim_equipment = repo.from_uri(EQUIPMENT)

    with pytest.raises(ValueError) as error:
        repo._resolve_child_predicate(
            f"{CU}ContingencyEquipment", "ContingencyEquipments", cim_equipment
        )

    assert str(error.value) == (
        "Cannot resolve a unique relationship field on ContingencyEquipment for "
        "'ContingencyEquipments' (found 0 candidate(s))."
    )


def test_a_cu_range_accepts_a_cu_owner():
    repo, _ = make()
    cu_equipment = repo.from_uri(CU_EQUIPMENT)

    assert (
        repo._resolve_child_predicate(
            f"{CU}ContingencyEquipment", "ContingencyEquipments", cu_equipment
        )
        == "Equipment"
    )


def test_adding_to_a_collection_of_the_wrong_owner_is_that_error():
    repo, _ = make()
    element = repo.L.ContingencyEquipment(namespace=CU, name="E")
    collection = LazyList(
        repo,
        [],
        owner_uri=repo.from_uri(EQUIPMENT).uri,
        field_name="ContingencyEquipments",
    )

    with pytest.raises(ValueError, match=r"found 0 candidate\(s\)"):
        collection.add(element)


def test_the_owner_of_a_relationship_may_be_named_by_its_local_name():
    repo, _ = make()
    node = repo.from_uri(NODE)

    assert (
        repo._resolve_child_predicate("BoundaryPoint", "BoundaryPoints", node)
        == "ConnectivityNode"
    )
    assert (
        repo._resolve_child_predicate(
            "BoundaryPoint", "BoundaryPoints", node, "ConnectivityNode"
        )
        == "ConnectivityNode"
    )


# ======================================================
# Editing
# ======================================================


def test_a_field_of_another_namespace_is_written_by_its_short_name_without_a_word():
    graph = bound_multi_namespace_graph()
    add_property(
        graph, f"{EU}IdentifiedObject.energyIdentCodeEic", f"{CIM}IdentifiedObject"
    )
    store = RecordingRDFStore(graph)
    repo = CIMRepository(store, default_namespace=CIM)
    line = repo.from_uri(LINE)

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        line.energyIdentCodeEic = "10X-TEST"
        repo.commit()

    assert objects(store, LINE, f"{EU}IdentifiedObject.energyIdentCodeEic") == {
        Literal("10X-TEST")
    }
    assert repo.from_uri(LINE).energyIdentCodeEic == "10X-TEST"


def test_an_edit_follows_the_class_of_the_object_not_its_local_name():
    # cu:Equipment shares its local name with the default namespace's Equipment.
    repo, store = make()

    equipment = repo.from_uri(CU_EQUIPMENT)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        equipment.name = "renamed"
    repo.commit()

    assert objects(store, CU_EQUIPMENT, f"{CU}IdentifiedObject.name") == {
        Literal("renamed")
    }
    assert objects(store, CU_EQUIPMENT, f"{CIM}IdentifiedObject.name") == set()


def test_a_repository_without_a_default_edits_what_it_loaded():
    repo, store = make(default_namespace=None)
    line = repo.from_uri(LINE)

    line.name = "Renamed"
    repo.commit()

    assert objects(store, LINE, f"{CIM}IdentifiedObject.name") == {Literal("Renamed")}


def test_a_repository_without_a_default_stamps_the_ontology_fields_it_loaded():
    repo, _ = make(default_namespace=None)

    line = repo.from_uri(LINE)

    assert "r" in type(line)._ontology_fields
    with pytest.raises(AttributeError, match="no ontology field 'bogus'"):
        line.bogus = 1


def test_an_explicit_repository_without_a_default_edits_nothing():
    repo, store = make(default_namespace=None, namespace_mode="explicit")
    with pytest.warns(UserWarning, match="no default_namespace set"):
        line = repo.from_uri(LINE)
    line.name = "Renamed"
    store.reset_counts()

    repo.commit()

    assert store.write_calls == 0


def test_an_explicit_repository_with_a_default_stamps_as_before():
    repo, _ = make(namespace_mode="explicit")

    line = repo.from_uri(LINE)

    assert "r" in type(line)._ontology_fields


def test_a_loaded_object_of_a_class_with_no_ontology_stays_editable_without_a_default():
    graph = Graph()
    graph.add((URIRef("http://x/a"), URIRef(RDF_TYPE), URIRef("http://x/ns#Thing")))
    graph.add((URIRef("http://x/a"), URIRef("http://x/ns#Thing.size"), Literal(1)))
    repo = CIMRepository(RecordingRDFStore(graph))

    thing = repo.from_uri("http://x/a")
    thing.size = 2

    assert type(thing)._ontology_fields == frozenset()


def test_the_mrid_of_a_created_object_is_written_in_a_slash_namespace():
    base = "http://example.org/cim/"
    graph = Graph()
    add_subclass_chain(graph, [f"{base}Thing", f"{base}IdentifiedObject"])
    add_property(graph, f"{base}IdentifiedObject.mRID", f"{base}IdentifiedObject")
    add_property(graph, f"{base}IdentifiedObject.name", f"{base}IdentifiedObject")
    store = RecordingRDFStore(graph)
    repo = CIMRepository(store, default_namespace=base)

    thing = repo.L.Thing(mRID="T-1", name="T")
    repo.commit()

    assert objects(store, thing.uri, f"{base}IdentifiedObject.mRID") == {Literal("T-1")}
    assert objects(store, thing.uri, RDF_TYPE) == {URIRef(f"{base}Thing")}


def test_a_created_object_of_a_class_that_is_no_identified_object_has_no_mrid():
    base = "http://example.org/cim/"
    graph = Graph()
    add_property(graph, f"{base}Point.x", f"{base}Point")
    add_property(graph, f"{base}IdentifiedObject.mRID", f"{base}IdentifiedObject")
    store = RecordingRDFStore(graph)
    repo = CIMRepository(store, default_namespace=base)

    point = repo.L.Point(x=1)
    repo.commit()

    assert objects(store, point.uri, f"{base}IdentifiedObject.mRID") == set()


# ======================================================
# Querying a class by its short name
# ======================================================


def test_building_a_query_reads_nothing():
    repo, store = make()

    query = repo.query(L.BoundaryPoints)

    assert store.query_count == 0
    assert query.root_namespace == CIM


def test_a_class_only_another_namespace_declares_is_found_by_its_short_name():
    repo, _ = make()

    points = repo.query(L.BoundaryPoints).all()

    assert [p.uri for p in points] == [BOUNDARY_POINT]


def test_naming_the_namespace_skips_the_lookup():
    repo, store = make()

    repo.query(L.BoundaryPoints, namespace=EU).count()

    assert not any("UNION" in query for query in store.queries)


def test_a_query_over_the_default_namespace_is_unchanged():
    repo, _ = make()

    plan = repo.query(L.ACLineSegments)._compile_plan()

    assert plan.patterns.strip() == f"?root <{RDF_TYPE}> <{CIM}ACLineSegment> ."


def test_a_name_two_namespaces_declare_queries_the_default_one_with_a_warning():
    repo, _ = make()

    with pytest.warns(AmbiguousNameWarning):
        equipment = repo.query(L.Equipments).all()

    assert [e.uri for e in equipment] == [EQUIPMENT]


def test_a_search_order_settles_the_class_of_a_query():
    repo, _ = make(search_order=["cu"], ambiguity="order")

    assert [e.uri for e in repo.query(L.Equipments).all()] == [CU_EQUIPMENT]


def test_strict_mode_refuses_to_query_a_name_it_cannot_settle():
    repo, _ = make(ambiguity="strict")
    query = repo.query(L.Equipments)

    with pytest.raises(AmbiguousNameError):
        query.count()
    assert [e.uri for e in repo.query(L.Equipments, namespace=CU).all()] == [
        CU_EQUIPMENT
    ]


def test_a_query_without_a_default_matches_the_class_in_any_namespace():
    repo, _ = make(default_namespace=None)

    plan = repo.query(L.Equipments)._compile_plan()

    assert "STRENDS" in plan.patterns
    assert {e.uri for e in repo.query(L.Equipments).all()} == {EQUIPMENT, CU_EQUIPMENT}


def test_an_explicit_repository_queries_the_default_namespace_only():
    repo, store = make(namespace_mode="explicit")

    assert repo.query(L.BoundaryPoints).count() == 0
    assert not any("UNION" in query for query in store.queries)


def test_a_collection_of_a_loaded_object_keeps_its_own_class():
    repo, _ = make()
    cu_equipment = repo.from_uri(CU_EQUIPMENT)

    elements = cu_equipment.ContingencyEquipments

    assert [e.uri for e in elements] == [CONTINGENCY_EQUIPMENT]


def test_a_namespace_warning_is_a_user_warning_not_a_deprecation():
    repo, _ = make(search_order=["nope"])

    with pytest.warns(NamespaceWarning, match="'nope'") as caught:
        repo.namespaces

    assert not issubclass(caught[0].category, DeprecationWarning)


# ======================================================
# What stays as it was when a class is unknown
# ======================================================


def test_a_relationship_to_a_class_nothing_declares_is_unresolvable_without_a_default():
    repo, _ = make(default_namespace=None)
    node = repo.from_uri(NODE)

    with pytest.raises(ValueError, match="no default_namespace to resolve"):
        repo._resolve_child_predicate("Gadget", "Gadgets", node)


def test_a_collection_of_an_unknown_class_is_no_collection_without_a_default():
    repo, _ = make(default_namespace=None)

    assert repo._resolve_empty_collection("Gadget", NODE, "BoundaryPoints") is None


def test_an_object_that_states_no_type_is_not_written_without_a_default():
    graph = Graph()
    graph.add((URIRef("http://x/a"), URIRef("http://x/ns#Thing.size"), Literal(1)))
    store = RecordingRDFStore(graph)
    repo = CIMRepository(store)
    thing = repo.from_uri("http://x/a")
    thing.size = 2
    store.reset_counts()

    repo.commit()

    assert store.write_calls == 0


def test_the_class_of_a_query_is_known_only_when_it_has_a_namespace():
    repo, _ = make(default_namespace=None)

    assert repo.query(L.BoundaryPoints)._root_class_iri() is None
    assert repo.query(L.BoundaryPoints, namespace=EU)._root_class_iri() == (
        f"{EU}BoundaryPoint"
    )
    assert repo.query(L.BoundaryPoints)._root_class_namespace() is None


def test_a_query_over_resources_has_no_class():
    from lazycim.query import CIMQuery

    repo, _ = make()

    assert CIMQuery(repo, (LINE,))._root_class_iri() is None
    assert CIMQuery(repo, (LINE,))._root_class_namespace() is None


def test_the_resolution_of_a_collection_is_remembered_per_class_not_per_local_name():
    repo, _ = make()
    cu_equipment = repo.L.Equipment(namespace=CU, name="cu")
    cim_equipment = repo.L.Equipment(namespace=CIM, name="cim")

    assert isinstance(cu_equipment.ContingencyEquipments, LazyList)
    with pytest.raises(AttributeError):
        cim_equipment.ContingencyEquipments

    assert set(repo._empty_collection_cache) == {
        (f"{CU}Equipment", "ContingencyEquipments"),
        (f"{CIM}Equipment", "ContingencyEquipments"),
    }


def test_a_mrid_is_not_the_link_to_an_owner_even_when_it_ranges_over_one():
    graph = bound_multi_namespace_graph()
    graph.set(
        (
            URIRef(f"{CU}IdentifiedObject.mRID"),
            URIRef("http://www.w3.org/2000/01/rdf-schema#range"),
            URIRef(f"{CU}Equipment"),
        )
    )
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    predicate = repo._resolve_collection_predicate(
        f"{CU}Equipment", "ContingencyEquipments"
    )

    assert predicate == f"{CU}ContingencyEquipment.Equipment"
