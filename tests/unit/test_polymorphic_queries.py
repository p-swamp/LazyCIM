"""A query for a class finds the instances of its subclasses too.

``L.ConductingEquipments`` is every conducting equipment, whatever concrete
class the data types it with. The hierarchy is read once from the ontology, a
reasoner's materialised ancestor types do not count anything twice, and
``polymorphic=False`` asks for the exact ``rdf:type`` as before.
"""

from __future__ import annotations

import pytest
from rdflib import URIRef

from lazycim import CIMRepository, L
from lazycim._ontology import Ontology
from lazycim.constants import RDF_TYPE, RDFS_SUBCLASS_OF

from ..conftest import RecordingRDFStore
from ..fixtures.namespaces import (
    BOUNDARY_POINT,
    CIM,
    EQUIPMENT,
    EU,
    EU_DATA,
    LIMIT_TYPE,
    LINE,
    LINE_2,
    bound_multi_namespace_graph,
)

pytestmark = pytest.mark.filterwarnings(
    "ignore::lazycim.namespaces.NamespaceAliasWarning",
)


def make(graph=None, **options):
    store = RecordingRDFStore(
        graph if graph is not None else bound_multi_namespace_graph()
    )
    options.setdefault("default_namespace", CIM)
    return CIMRepository(store, **options), store


def type_as(graph, subject: str, *classes: str) -> None:
    for cls in classes:
        graph.add((URIRef(subject), URIRef(RDF_TYPE), URIRef(cls)))


# ======================================================
# The hierarchy: Ontology.descendants
# ======================================================


class Hierarchy:
    """A fake store of subClassOf pairs, counting the queries it is asked."""

    def __init__(self, pairs: list[tuple[str, str]]) -> None:
        self.pairs = pairs
        self.queries: list[str] = []

    def __call__(self, query: str, **_kwargs) -> list[dict[str, str]]:
        self.queries.append(query)
        return [{"child": child, "parent": parent} for child, parent in self.pairs]


def test_descendants_are_the_class_and_everything_beneath_it():
    ontology = Ontology(Hierarchy([("B", "A"), ("C", "B"), ("D", "A"), ("X", "Y")]))

    assert ontology.descendants("A") == ("A", "B", "C", "D")
    assert ontology.descendants("B") == ("B", "C")
    assert ontology.descendants("C") == ("C",)


def test_a_class_the_ontology_does_not_know_is_its_own_only_descendant():
    assert Ontology(Hierarchy([("B", "A")])).descendants("Z") == ("Z",)


def test_the_whole_hierarchy_costs_one_query_whatever_is_asked():
    fake = Hierarchy([("B", "A"), ("C", "B")])
    ontology = Ontology(fake)

    ontology.descendants("A")
    ontology.descendants("B")
    ontology.descendants("Z")

    assert len(fake.queries) == 1
    assert RDFS_SUBCLASS_OF in fake.queries[0]


def test_clearing_the_ontology_reads_the_hierarchy_again():
    fake = Hierarchy([("B", "A")])
    ontology = Ontology(fake)
    ontology.descendants("A")

    ontology.clear()
    ontology.descendants("A")

    assert len(fake.queries) == 2


def test_a_cyclic_hierarchy_terminates_and_lists_each_class_once():
    ontology = Ontology(Hierarchy([("B", "A"), ("A", "B"), ("C", "B"), ("A", "A")]))

    assert ontology.descendants("A") == ("A", "B", "C")
    assert ontology.descendants("C") == ("C",)


def test_a_store_that_cannot_answer_has_no_hierarchy_and_is_asked_again():
    calls = []

    def failing(query, **_kwargs):
        calls.append(query)
        raise ValueError("no such thing")

    ontology = Ontology(failing)

    assert ontology.descendants("A") == ("A",)
    asked = len(calls)  # the whole schema, then the hierarchy alone
    assert ontology.descendants("A") == ("A",)
    assert asked == 2
    assert len(calls) == 2 * asked


def test_the_chain_of_a_class_is_unchanged_by_the_hierarchy():
    ontology = Ontology(Hierarchy([("B", "A")]))
    ontology.descendants("A")

    # chain() still walks up from one class; the hierarchy walks down.
    assert ontology.chain("B")[0] == "B"
    assert "A" in ontology.chain("B")


# ======================================================
# Counting
# ======================================================


def test_an_abstract_class_counts_its_subclasses():
    repo, _ = make()

    assert repo.query(L.ConductingEquipments).count() == 2


def test_a_class_counts_itself_and_every_subclass():
    repo, _ = make()

    # A plain Equipment and the two lines.
    assert repo.query(L.Equipments).count() == 3
    assert repo.query(L.ACLineSegments).count() == 2


def test_the_subclasses_of_another_namespace_are_counted_too():
    repo, _ = make()

    # eu:BoundaryPoint is a cim:PowerSystemResource.
    found = {obj.uri for obj in repo.query(L.PowerSystemResources).all()}

    assert found == {LINE, LINE_2, EQUIPMENT, BOUNDARY_POINT}


def test_polymorphic_false_asks_for_the_exact_type():
    repo, _ = make()

    assert repo.query(L.ConductingEquipments, polymorphic=False).count() == 0
    assert repo.query(L.Equipments, polymorphic=False).count() == 1
    assert repo.query(L.ACLineSegments, polymorphic=False).count() == 2


def test_polymorphic_true_is_the_default():
    repo, _ = make()

    assert repo.query(L.Equipments, polymorphic=True).count() == 3
    assert repo.query(L.Equipments).polymorphic is True


def test_the_flag_survives_filters_and_traversal():
    repo, _ = make()
    query = repo.query(L.ConductingEquipments, polymorphic=False).Terminals

    assert query.polymorphic is False
    assert query.count() == 0


def test_exists_first_and_all_follow_the_flag():
    repo, _ = make()

    assert repo.query(L.ConductingEquipments).exists()
    assert not repo.query(L.ConductingEquipments, polymorphic=False).exists()
    assert repo.query(L.ConductingEquipments).first().uri in {LINE, LINE_2}
    assert repo.query(L.ConductingEquipments, polymorphic=False).first() is None
    assert len(repo.query(L.ConductingEquipments).all()) == 2


def test_a_single_class_keeps_the_old_one_pattern_form():
    repo, _ = make()
    query = repo.query(L.ACLineSegments)

    assert query._compile_plan().patterns == (
        f"?root <{RDF_TYPE}> <{CIM}ACLineSegment> ."
    )


def test_the_hierarchy_is_read_once_for_any_number_of_queries():
    repo, store = make()
    repo.query(L.ConductingEquipments).count()
    store.reset_counts()

    repo.query(L.Equipments).count()
    repo.query(L.PowerSystemResources).count()

    assert not any("SELECT ?child ?parent" in q for q in store.queries)


def test_polymorphic_false_never_reads_the_hierarchy():
    repo, store = make()
    repo.query(L.ConductingEquipments, polymorphic=False).count()

    assert not any("SELECT ?child ?parent" in q for q in store.queries)


# ======================================================
# A reasoner that materialised the ancestor types
# ======================================================


@pytest.fixture
def materialised():
    """Every line also typed with each of its ancestors, as GraphDB does."""
    graph = bound_multi_namespace_graph()
    ancestors = [
        f"{CIM}Conductor",
        f"{CIM}ConductingEquipment",
        f"{CIM}Equipment",
        f"{CIM}PowerSystemResource",
        f"{CIM}IdentifiedObject",
    ]
    for line in (LINE, LINE_2):
        type_as(graph, line, *ancestors)
    return make(graph)


def test_ancestor_types_do_not_count_a_resource_twice(materialised):
    repo, _ = materialised

    assert repo.query(L.ConductingEquipments).count() == 2
    assert repo.query(L.Equipments).count() == 3


def test_ancestor_types_do_not_return_a_resource_twice(materialised):
    repo, _ = materialised

    found = [obj.uri for obj in repo.query(L.Equipments).all()]

    assert sorted(found) == sorted([LINE, LINE_2, EQUIPMENT])


def test_ancestor_types_do_not_repeat_a_traversal(materialised):
    repo, _ = materialised

    assert repo.query(L.PowerSystemResources).Terminals.count() == 1


# ======================================================
# A cyclic subClassOf in the store
# ======================================================


def test_a_cyclic_hierarchy_in_the_store_still_answers():
    graph = bound_multi_namespace_graph()
    graph.add(
        (
            URIRef(f"{CIM}Equipment"),
            URIRef(RDFS_SUBCLASS_OF),
            URIRef(f"{CIM}ACLineSegment"),
        )
    )
    repo, _ = make(graph)

    assert repo.query(L.ConductingEquipments).count() == 3
    assert repo.query(L.ACLineSegments).count() == 3


# ======================================================
# Roots named with a namespace, and in the data's namespace
# ======================================================


def test_a_class_named_with_its_namespace_counts_its_subclasses():
    repo, _ = make(namespaces={"eu": "http://iec.ch/TC57/CIM100-European#"})

    assert repo.query("eu:BoundaryPoint").count() == 1
    assert repo.query(f"{CIM}PowerSystemResource").count() == 4


def test_instances_of_the_data_namespace_of_a_class_are_found_through_the_class():
    repo, _ = make()

    assert repo.query(L.OperationalLimitTypes).count() == 1
    assert {o.uri for o in repo.query(L.OperationalLimitTypes).all()} == {LIMIT_TYPE}


def test_without_the_alias_the_data_namespace_is_not_the_ontologys():
    repo, _ = make(namespace_aliases="off")

    assert repo.query(L.OperationalLimitTypes).count() == 0


# ======================================================
# The names an alias gives each class of the family
# ======================================================


def test_the_exact_type_is_found_under_the_data_namespace_too():
    repo, _ = make()

    assert repo.query(L.OperationalLimitTypes, polymorphic=False).count() == 1


def test_a_subclass_typed_in_the_data_namespace_is_counted():
    graph = bound_multi_namespace_graph()
    type_as(graph, BOUNDARY_POINT, f"{EU_DATA}BoundaryPoint")
    graph.remove(
        (URIRef(BOUNDARY_POINT), URIRef(RDF_TYPE), URIRef(f"{EU}BoundaryPoint"))
    )
    repo, _ = make(graph)

    found = {obj.uri for obj in repo.query(L.PowerSystemResources).all()}

    assert BOUNDARY_POINT in found


def test_a_class_named_in_the_data_namespace_finds_the_subclasses_of_the_ontologys():
    graph = bound_multi_namespace_graph()
    special = "http://grid/Special_1"
    graph.add(
        (
            URIRef(f"{EU}SpecialPoint"),
            URIRef(RDFS_SUBCLASS_OF),
            URIRef(f"{EU}BoundaryPoint"),
        )
    )
    type_as(graph, special, f"{EU}SpecialPoint")
    repo, _ = make(graph)

    found = {obj.uri for obj in repo.query(f"{EU_DATA}BoundaryPoint").all()}

    assert found == {BOUNDARY_POINT, special}


def test_the_hierarchy_is_listed_with_the_class_first():
    ontology = Ontology(Hierarchy([("A", "Z"), ("B", "Z")]))

    assert ontology.descendants("Z") == ("Z", "A", "B")
