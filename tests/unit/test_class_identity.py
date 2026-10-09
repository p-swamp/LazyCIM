"""A class is its IRI: two namespaces may share a local name without sharing a model."""

from __future__ import annotations

import warnings

import pytest
from rdflib import Graph

from lazycim import (
    AmbiguousNameError,
    AmbiguousNameWarning,
    CIMRepository,
    DynamicModelFactory,
    L,
)
from lazycim._ontology import Ontology

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import add_property, add_subclass_chain
from ..fixtures.namespaces import (
    BOUNDARY_POINT,
    CIM,
    CU,
    CU_EQUIPMENT,
    EQUIPMENT,
    EU,
    NODE,
    bound_multi_namespace_graph,
)

# The synthetic graph states ``eu:`` under a second IRI, as Nordic44 does, so the
# first look at the namespaces says so once (by design, never silently). These
# tests are about something else; test_namespace_aliases.py is about the alias.
pytestmark = pytest.mark.filterwarnings(
    "ignore::lazycim.namespaces.NamespaceAliasWarning"
)


def bound_store():
    """The multi-namespace model, with the prefixes a CIM/XML file would bind."""
    return RecordingRDFStore(bound_multi_namespace_graph())


@pytest.fixture
def mixed():
    return CIMRepository(bound_store(), default_namespace=CIM)


# ======================================================
# The model factory
# ======================================================


def test_two_classes_with_one_local_name_get_a_model_each():
    factory = DynamicModelFactory()

    cim = factory.get_or_create("Equipment", {"a": str}, class_iri=f"{CIM}Equipment")
    cu = factory.get_or_create("Equipment", {"b": str}, class_iri=f"{CU}Equipment")

    assert cim is not cu
    assert "a" in cim.model_fields
    assert "a" not in cu.model_fields
    assert cim.__name__ == cu.__name__ == "Equipment"
    assert (cim._class_iri, cu._class_iri) == (f"{CIM}Equipment", f"{CU}Equipment")


def test_a_model_is_found_again_by_its_iri():
    factory = DynamicModelFactory()
    model = factory.get_or_create("Equipment", {"a": str}, class_iri=f"{CIM}Equipment")

    assert factory.get_or_create("Equipment", {}, class_iri=f"{CIM}Equipment") is model
    assert factory.cache[f"{CIM}Equipment"] is model


def test_a_model_made_from_a_bare_name_has_no_iri_and_is_found_by_the_name():
    factory = DynamicModelFactory()
    model = factory.get_or_create("Equipment", {"a": str})

    assert model._class_iri is None
    assert factory.get_or_create("Equipment", {}) is model
    assert factory.cache["Equipment"] is model


def test_a_unique_local_name_still_finds_the_model_of_its_iri():
    factory = DynamicModelFactory()
    model = factory.get_or_create("Line", {"r": float}, class_iri=f"{CIM}Line")

    assert factory.cache["Line"] is model
    assert factory.known_fields["Line"] == {"r": float}
    assert factory.ontology_only_field_names["Line"] == set()


def test_a_local_name_two_classes_share_is_not_a_guess():
    factory = DynamicModelFactory()
    factory.get_or_create("Equipment", {}, class_iri=f"{CIM}Equipment")
    factory.get_or_create("Equipment", {}, class_iri=f"{CU}Equipment")

    with pytest.raises(KeyError, match="more than one class") as error:
        factory.cache["Equipment"]

    assert f"{CIM}Equipment" in str(error.value)
    assert f"{CU}Equipment" in str(error.value)


def test_an_unknown_class_is_a_key_error():
    with pytest.raises(KeyError):
        DynamicModelFactory().cache["Nothing"]


def test_the_ontology_fields_of_a_class_are_stamped_under_its_iri():
    factory = DynamicModelFactory()
    factory.get_or_create_ontology_only(
        "Equipment", {"name": str}, class_iri=f"{CU}Equipment"
    )
    other = factory.get_or_create("Equipment", {"x": str}, class_iri=f"{CIM}Equipment")

    assert factory.ontology_fields[f"{CU}Equipment"] == {"name", "mRID"}
    assert factory.cache[f"{CU}Equipment"]._ontology_fields == {"name", "mRID"}
    assert other._ontology_fields == frozenset()


def test_widening_a_model_keeps_its_iri():
    factory = DynamicModelFactory()
    factory.get_or_create("Line", {"r": int}, class_iri=f"{CIM}Line")

    widened = factory.get_or_create("Line", {"r": float}, class_iri=f"{CIM}Line")

    assert widened._class_iri == f"{CIM}Line"
    assert widened.model_fields["r"].annotation == (float | None)


def test_loaded_objects_of_the_two_equipment_classes_have_their_own_models(mixed):
    cim = mixed.from_uri(EQUIPMENT)
    cu = mixed.from_uri(CU_EQUIPMENT)

    assert type(cim) is not type(cu)
    assert type(cim)._class_iri == f"{CIM}Equipment"
    assert type(cu)._class_iri == f"{CU}Equipment"
    assert (cim._type_iri(), cu._type_iri()) == (f"{CIM}Equipment", f"{CU}Equipment")
    assert type(cim).__name__ == type(cu).__name__ == "Equipment"


def test_an_object_of_a_made_up_model_has_no_type_iri():
    model = DynamicModelFactory().get_or_create("X", {})

    assert model()._type_iri() is None


# ======================================================
# Which class a name means
# ======================================================


def test_a_full_iri_is_its_own_class(mixed):
    assert mixed._class_iri_for(f"{EU}BoundaryPoint") == f"{EU}BoundaryPoint"


def test_a_qualified_name_is_expanded(mixed):
    assert mixed._class_iri_for("eu:BoundaryPoint") == f"{EU}BoundaryPoint"


def test_a_qualified_name_with_an_unknown_prefix_is_a_key_error(mixed):
    with pytest.raises(KeyError, match="Unknown namespace prefix 'zz'"):
        mixed._class_iri_for("zz:Thing")


def test_a_local_name_found_in_one_namespace_means_that_class(mixed):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert mixed._class_iri_for("BoundaryPoint") == f"{EU}BoundaryPoint"


def test_a_local_name_found_in_the_default_namespace_means_that_class(mixed):
    assert mixed._class_iri_for("ACLineSegment") == f"{CIM}ACLineSegment"


def test_a_local_name_no_ontology_declares_is_in_the_default_namespace(mixed):
    assert mixed._class_iri_for("Gadget") == f"{CIM}Gadget"


def test_a_local_name_no_ontology_declares_has_no_class_without_a_default():
    repo = CIMRepository(RecordingRDFStore(Graph()))

    assert repo._class_iri_for("Gadget") is None
    assert repo._class_iri_for("") is None
    assert repo._class_iri_for(None) is None


def test_a_local_name_two_namespaces_declare_is_the_default_ones_with_a_warning(mixed):
    with pytest.warns(AmbiguousNameWarning) as caught:
        iri = mixed._class_iri_for("Equipment")

    assert iri == f"{CIM}Equipment"
    assert "cu:Equipment" in str(caught[0].message)


def test_that_name_is_settled_by_the_search_order_when_there_is_one():
    repo = CIMRepository(
        bound_store(),
        default_namespace=CIM,
        search_order=["cu"],
        ambiguity="order",
    )

    assert repo._class_iri_for("Equipment") == f"{CU}Equipment"


def test_that_name_is_an_error_in_strict_mode():
    repo = CIMRepository(
        bound_store(),
        default_namespace=CIM,
        ambiguity="strict",
    )

    with pytest.raises(AmbiguousNameError):
        repo._class_iri_for("Equipment")
    assert repo._class_iri_for("cu:Equipment") == f"{CU}Equipment"


def test_an_explicit_repository_does_not_read_the_ontology_for_a_class():
    store = bound_store()
    repo = CIMRepository(store, default_namespace=CIM, namespace_mode="explicit")

    assert repo._class_iri_for("BoundaryPoint") == f"{CIM}BoundaryPoint"
    assert store.query_count == 0


# ======================================================
# The ontology of a class
# ======================================================


def test_the_ontology_of_a_class_is_read_by_its_iri(mixed):
    schema = mixed._ontology.ontology_schema_for(f"{EU}BoundaryPoint")

    assert schema["name"][1] == f"{CIM}IdentifiedObject.name"


def test_the_ontology_of_two_classes_with_one_local_name_differ(mixed):
    cim = mixed._ontology.ontology_schema_for(f"{CIM}Equipment")
    cu = mixed._ontology.ontology_schema_for(f"{CU}Equipment")

    assert cim["name"][1] == f"{CIM}IdentifiedObject.name"
    assert cu["name"][1] == f"{CU}IdentifiedObject.name"


def test_the_old_signature_is_the_same_lookup(mixed):
    assert mixed._ontology.ontology_schema(
        "Equipment", CU
    ) is mixed._ontology.ontology_schema_for(f"{CU}Equipment")


def undeclared_mrid_ontology(*chain: str, namespace_of_class: str):
    """An ontology whose classes declare no mRID property of their own."""
    graph = Graph()
    add_subclass_chain(graph, list(chain))
    add_property(graph, f"{namespace_of_class}Thing.size", chain[0])
    store = RecordingRDFStore(graph)
    repo = CIMRepository(store, default_namespace=CIM)
    return repo._ontology


def test_the_mrid_of_a_class_is_the_one_of_its_identified_object_ancestor():
    ontology = undeclared_mrid_ontology(
        f"{EU}Thing", f"{CU}Base", f"{CU}IdentifiedObject", namespace_of_class=EU
    )

    assert ontology.ontology_schema_for(f"{EU}Thing")["mRID"] == (
        str,
        f"{CU}IdentifiedObject.mRID",
    )


def test_the_mrid_of_a_slash_namespace_is_found_too():
    base = "http://example.org/cim/"
    ontology = undeclared_mrid_ontology(
        f"{EU}Thing", f"{base}IdentifiedObject", namespace_of_class=EU
    )

    assert ontology.ontology_schema_for(f"{EU}Thing")["mRID"][1] == (
        f"{base}IdentifiedObject.mRID"
    )


def test_the_mrid_of_a_class_with_no_identified_object_ancestor_is_in_its_own_namespace():
    ontology = undeclared_mrid_ontology(
        f"{EU}Thing", f"{EU}Base", namespace_of_class=EU
    )

    assert ontology.ontology_schema_for(f"{EU}Thing")["mRID"][1] == (
        f"{EU}IdentifiedObject.mRID"
    )


def test_a_declared_mrid_wins_over_the_fallback(mixed):
    assert mixed._ontology.ontology_schema_for(f"{CU}Equipment")["mRID"][1] == (
        f"{CU}IdentifiedObject.mRID"
    )


def test_an_ontology_object_stands_alone():
    assert Ontology(lambda *a, **k: []).ontology_schema_for(f"{CIM}X")["mRID"] == (
        str,
        f"{CIM}IdentifiedObject.mRID",
    )


# ======================================================
# Extensions and the context they receive
# ======================================================


def test_a_context_names_the_class_it_stands_for_by_its_iri(mixed):
    seen = []
    mixed.extend(L.BoundaryPoints, see=lambda ctx: seen.append(ctx))

    mixed.from_uri(NODE).BoundaryPoints.see()

    assert seen[0].target_class == "BoundaryPoint"
    assert seen[0].target_class_iri == f"{EU}BoundaryPoint"


def test_a_query_names_the_class_it_stands_for_by_its_iri(mixed):
    seen = []
    mixed.extend(L.BoundaryPoints, see=lambda ctx: seen.append(ctx))

    mixed.query(L.BoundaryPoints, namespace=EU).see()

    assert seen[0].target_class_iri == f"{EU}BoundaryPoint"


def test_a_query_over_a_hop_names_the_class_the_ontology_ranges_over(mixed):
    seen = []
    mixed.extend(L.ConductingEquipments, see=lambda ctx: seen.append(ctx))

    mixed.query(L.Terminals, namespace=CIM).ConductingEquipment.see()

    assert seen[0].target_class == "ConductingEquipment"
    assert seen[0].target_class_iri == f"{CIM}ConductingEquipment"


def test_a_method_on_a_class_beats_the_one_on_its_ancestor(mixed):
    mixed.extend(L.PowerSystemResources, who=lambda ctx: "ancestor")
    mixed.extend(L.BoundaryPoints, who=lambda ctx: "own")

    assert mixed.from_uri(NODE).BoundaryPoints.who() == "own"


def test_a_method_registered_for_a_namespace_reaches_only_that_one(mixed):
    mixed._extensions.register(L.Equipments, {"who": lambda ctx: ctx.target_class_iri})
    registry = mixed._extensions
    only_cu = registry._by_class.pop((None, "Equipment"))
    registry._by_class[(CU, "Equipment")] = only_cu
    registry.clear_cache()

    assert registry.lookup("Equipment", "who", f"{CU}Equipment") is not None
    assert registry.lookup("Equipment", "who", f"{CIM}Equipment") is None


def test_the_class_a_method_is_missing_from_is_named_by_its_local_name(mixed):
    mixed.extend(L.BoundaryPoints, who=lambda ctx: 1)

    error = mixed._extensions.missing("who", "Terminal")

    assert str(error) == (
        "'who' is registered for BoundaryPoint collections, not for a "
        "collection of Terminal."
    )


def test_an_object_is_built_from_the_ontology_of_the_class_iri_it_is_given(mixed):
    from lazycim.extensions import CollectionContext

    context = CollectionContext(
        mixed, "Equipment", None, None, target_class_iri=f"{CU}Equipment"
    )

    equipment = context.new(name="E")

    assert type(equipment)._class_iri == f"{CU}Equipment"
    assert equipment.name == "E"


def test_an_object_is_built_without_a_class_iri_in_the_namespace_the_name_means(mixed):
    from lazycim.extensions import CollectionContext

    equipment = CollectionContext(mixed, "BoundaryPoint", None, None).new(name="B")

    assert type(equipment)._class_iri == f"{EU}BoundaryPoint"


def test_the_boundary_point_of_the_data_is_an_eu_object(mixed):
    assert mixed.from_uri(BOUNDARY_POINT)._type_iri() == f"{EU}BoundaryPoint"
