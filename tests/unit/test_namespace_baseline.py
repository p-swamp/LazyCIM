"""What LazyCIM does today on a model that mixes namespaces.

LazyCIM names a class or a field by its local name and a single default
namespace. These tests run that against ``tests/fixtures/namespaces.py``: a
``cim:`` model with a European extension in ``eu:`` (and the same extension
stated under the IRI Nordic44 data uses), and a Network Code in ``nc:`` and
``cu:``.

Two kinds of test, so the namespace work can move in small, safe steps:

* green *pins* record what already works, and must stay green throughout;
* strict *xfails* record what is wrong, each naming the change that fixes it.
  A fix that does not flip its test, or a test that flips early, fails the run.
"""

from __future__ import annotations

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import XSD

from lazycim import CIMRepository, F, L

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import RDF_TYPE
from ..fixtures.namespaces import (
    BOUNDARY_POINT,
    CIM,
    CONTINGENCY,
    CONTINGENCY_EQUIPMENT,
    CU,
    CU_EQUIPMENT,
    EQUIPMENT,
    EU,
    EU_DATA,
    LINE,
    LINE_2,
    LOCATION,
    NC,
    NODE,
    URL,
    multi_namespace_graph,
)


@pytest.fixture
def mixed():
    """A repository and its store over the multi-namespace model, ``cim:`` default."""
    store = RecordingRDFStore(multi_namespace_graph())
    return CIMRepository(store, default_namespace=CIM), store


def values(store, subject: str, predicate: str) -> set:
    return set(store.graph.objects(URIRef(subject), URIRef(predicate)))


def triples_of(store, subject: str) -> set[tuple[str, object]]:
    return {(str(p), o) for p, o in store.graph.predicate_objects(URIRef(subject))}


# ======================================================
# Golden query text: the root pattern and the collection hop
#
# Captured before anything moves, with ACLineSegment as the root: its
# collection hop finds no `Terminal.ACLineSegment` predicate in the catalog,
# so it is the one that falls back to matching local names.
# ======================================================

ABBREVIATIONS = {
    CIM: "cim:",
    RDF_TYPE: "rdf:type",
}


def plan_text(query) -> str:
    text = " ".join(query._compile_plan().patterns.split())
    for iri, short in ABBREVIATIONS.items():
        text = text.replace(iri, short)
    return text


ROOT = "?root <rdf:type> <cim:ACLineSegment> ."
UNNAMESPACED_ROOT = (
    '?root <rdf:type> ?root_type_1 . FILTER( STRENDS(STR(?root_type_1), "#ACLineSegment") '
    '|| STRENDS(STR(?root_type_1), "/ACLineSegment") )'
)
TERMINALS_HOP = (
    '?node_1 a ?type_3 . ?node_1 ?predicate_2 ?root . FILTER(STRENDS(STR(?type_3), "Terminal")) '
    'FILTER(CONTAINS(STR(?predicate_2), "Terminal."))'
)


def test_the_root_pattern_types_a_namespaced_root_exactly(mixed):
    repo, _ = mixed

    assert plan_text(repo.query(L.ACLineSegments)) == ROOT


def test_the_root_pattern_without_a_namespace_matches_the_local_name():
    repo = CIMRepository(RecordingRDFStore(multi_namespace_graph()))

    assert plan_text(repo.query(L.ACLineSegments)) == UNNAMESPACED_ROOT


def test_a_collection_hop_from_a_line_matches_terminals_by_name(mixed):
    repo, _ = mixed

    assert (
        plan_text(repo.query(L.ACLineSegments).Terminals) == f"{ROOT} {TERMINALS_HOP}"
    )


def test_a_two_hop_path_from_a_line_binds_the_second_hop_by_predicate(mixed):
    repo, _ = mixed

    query = repo.query(L.ACLineSegments).where(
        F.Terminals.ConductingEquipment.name == "x"
    )

    assert plan_text(query) == (
        f"{ROOT} {TERMINALS_HOP} "
        "VALUES ?predicate_5 { <cim:ACDCTerminal.ConductingEquipment> "
        "<cim:Terminal.ConductingEquipment> } ?node_1 ?predicate_5 ?node_4 . "
        "VALUES ?property_6 { <cim:IdentifiedObject.name> <cim:Terminal.name> } "
        '?node_4 ?property_6 ?value_7 . FILTER(?value_7 = "x")'
    )


def test_a_filter_after_a_collection_hop_binds_every_name_predicate(mixed):
    repo, _ = mixed

    query = repo.query(L.ACLineSegments).Terminals.where(F.name == "x")

    assert plan_text(query) == (
        f"{ROOT} {TERMINALS_HOP} "
        "VALUES ?property_4 { <cim:IdentifiedObject.name> <cim:Terminal.name> } "
        '?node_1 ?property_4 ?value_5 . FILTER(?value_5 = "x")'
    )


def test_two_collection_hops_in_a_row_each_match_by_name(mixed):
    repo, _ = mixed

    query = repo.query(L.ConnectivityNodes).BoundaryPoints.Terminals

    assert plan_text(query) == (
        "?root <rdf:type> <cim:ConnectivityNode> . "
        "?node_1 a ?type_3 . ?node_1 ?predicate_2 ?root . "
        'FILTER(STRENDS(STR(?type_3), "BoundaryPoint")) '
        'FILTER(CONTAINS(STR(?predicate_2), "BoundaryPoint.")) '
        "?node_4 a ?type_6 . ?node_4 ?predicate_5 ?node_1 . "
        'FILTER(STRENDS(STR(?type_6), "Terminal")) '
        'FILTER(CONTAINS(STR(?predicate_5), "Terminal."))'
    )


def test_a_field_named_in_no_namespace_of_the_default_matches_by_suffix(mixed):
    """``shortName`` is stated in ``eu:``, which the ``cim:`` catalog does not list."""
    repo, _ = mixed

    query = repo.query(L.ACLineSegments).where(F.shortName == "L1")

    assert plan_text(query) == (
        f"{ROOT} ?root ?property_1 ?value_2 . "
        'FILTER(STRENDS(STR(?property_1), ".shortName")) FILTER(?value_2 = "L1")'
    )


# ======================================================
# What works in the default namespace, and must keep working
# ======================================================


def test_a_loaded_object_is_typed_in_the_namespace_it_was_stated_in(mixed):
    repo, _ = mixed

    assert repo.from_uri(LINE)._rdf_type == f"{CIM}ACLineSegment"
    assert repo.from_uri(BOUNDARY_POINT)._rdf_type == f"{EU}BoundaryPoint"
    assert repo.from_uri(CONTINGENCY)._rdf_type == f"{NC}Contingency"
    assert repo.from_uri(CONTINGENCY_EQUIPMENT)._rdf_type == f"{CU}ContingencyEquipment"


def test_a_default_namespace_field_reads_by_its_short_name(mixed):
    repo, _ = mixed

    assert repo.from_uri(LINE).name == "Line 1"


def test_a_field_stated_in_another_namespace_reads_by_its_short_name(mixed):
    repo, _ = mixed

    assert repo.from_uri(LINE).shortName == "L1"
    # Under the IRI Nordic44's data uses for the extension, not the RDFS's.
    assert repo.from_uri(LINE_2).shortName == "L2"


def test_a_filter_on_a_field_of_another_namespace_finds_it(mixed):
    repo, _ = mixed

    found = repo.query(L.ACLineSegments).where(F.shortName == "L1").all()
    assert [o.name for o in found] == ["Line 1"]
    found = repo.query(L.ACLineSegments).where(F.shortName == "L2").all()
    assert [o.name for o in found] == ["Line 2"]


def test_a_filter_on_a_name_two_predicates_share_matches_either(mixed):
    """``IdentifiedObject.name`` and ``Terminal.name`` are both ``name``."""
    repo, _ = mixed

    by_identity = repo.query(L.Terminals).where(F.name == "Terminal 1").count()
    by_terminal = repo.query(L.Terminals).where(F.name == "T1 (Terminal.name)").count()

    assert (by_identity, by_terminal) == (1, 1)


def test_a_bare_class_name_is_not_a_query(mixed):
    repo, _ = mixed

    with pytest.raises(
        TypeError, match=r"^query\(\) expects a CIM class token from L\.$"
    ):
        repo.query("ACLineSegment")


def test_a_collection_index_must_be_an_integer(mixed):
    repo, _ = mixed

    with pytest.raises(TypeError, match="relationship indexes must be integers"):
        repo.query(L.ACLineSegments).where(F.Terminals["0"].name == "x")


def test_a_class_is_queried_in_a_namespace_given_explicitly(mixed):
    repo, _ = mixed

    assert repo.query(L.BoundaryPoints, namespace=EU).count() == 1
    assert repo.query(L.OperationalLimitTypes, namespace=EU_DATA).count() == 1
    assert repo.query(L.Equipments, namespace=CU).count() == 1
    assert repo.query(L.Equipments).count() == 1


def test_a_default_namespace_object_is_found_by_its_mrid(mixed):
    repo, _ = mixed

    assert repo.from_mRID("LINE-1").uri == LINE
    # The mRID of an eu: object is stated in cim:, so it is found too.
    assert repo.from_mRID("BP-1").uri == BOUNDARY_POINT


def test_an_object_created_in_the_default_namespace_writes_exact_triples(mixed):
    repo, store = mixed

    line = repo.L.ACLineSegment(mRID="NEW-1", name="New", r=0.1)
    repo.commit()

    assert triples_of(store, line.uri) == {
        (RDF_TYPE, URIRef(f"{CIM}ACLineSegment")),
        (f"{CIM}IdentifiedObject.mRID", Literal("NEW-1")),
        (f"{CIM}IdentifiedObject.name", Literal("New")),
        (f"{CIM}Conductor.r", Literal(0.1)),
    }


def test_an_object_created_in_another_namespace_is_typed_in_it(mixed):
    repo, store = mixed

    point = repo.L.BoundaryPoint(namespace=EU, name="B", fromEndName="South")
    element = repo.L.ContingencyEquipment(namespace=CU, name="E")
    repo.commit()

    assert (str(RDF_TYPE), URIRef(f"{EU}BoundaryPoint")) in triples_of(store, point.uri)
    assert (f"{EU}BoundaryPoint.fromEndName", Literal("South")) in triples_of(
        store, point.uri
    )
    assert (str(RDF_TYPE), URIRef(f"{CU}ContingencyEquipment")) in triples_of(
        store, element.uri
    )
    assert (f"{CU}IdentifiedObject.name", Literal("E")) in triples_of(
        store, element.uri
    )


def test_a_new_object_can_point_at_a_loaded_one_in_another_namespace(mixed):
    repo, store = mixed

    point = repo.L.BoundaryPoint(
        namespace=EU, name="B", ConnectivityNode=repo.from_uri(NODE)
    )
    repo.commit()

    assert (f"{EU}BoundaryPoint.ConnectivityNode", URIRef(NODE)) in triples_of(
        store, point.uri
    )


def test_editing_a_default_namespace_name_leaves_one_value(mixed):
    repo, store = mixed

    repo.from_uri(LINE).name = "Renamed"
    repo.commit()

    assert values(store, LINE, f"{CIM}IdentifiedObject.name") == {Literal("Renamed")}


def test_editing_a_field_of_an_eu_object_writes_the_eu_predicate(mixed):
    repo, store = mixed

    repo.from_uri(BOUNDARY_POINT).fromEndName = "South"
    repo.commit()

    assert values(store, BOUNDARY_POINT, f"{EU}BoundaryPoint.fromEndName") == {
        Literal("South")
    }


def test_editing_a_network_code_name_writes_the_cu_predicate(mixed):
    """Ported from the export tests, which pin it through a profile write-back."""
    repo, store = mixed

    repo.from_uri(CONTINGENCY_EQUIPMENT).name = "LINE-1 out, reviewed"
    repo.commit()

    assert values(store, CONTINGENCY_EQUIPMENT, f"{CU}IdentifiedObject.name") == {
        Literal("LINE-1 out, reviewed")
    }
    assert not values(store, CONTINGENCY_EQUIPMENT, f"{CIM}IdentifiedObject.name")


def test_editing_an_nc_namespace_object_keeps_its_type(mixed):
    repo, store = mixed

    repo.from_uri(CONTINGENCY).name = "Renamed"
    repo.commit()

    assert values(store, CONTINGENCY, RDF_TYPE) == {URIRef(f"{NC}Contingency")}
    assert values(store, CONTINGENCY, f"{CU}IdentifiedObject.name") == {
        Literal("Renamed")
    }


# ------------------------------------------------------
# `_namespace_of`: the namespace an object's rdf:type names it in
# ------------------------------------------------------


@pytest.mark.parametrize(
    ("rdf_type", "class_name", "expected"),
    [
        (f"{NC}Contingency", "Contingency", NC),
        (f"{EU}BoundaryPoint", "BoundaryPoint", EU),
        (f"{CU}Equipment", "Equipment", CU),
        # No type known: the default namespace is the only thing left to say.
        (None, "ACLineSegment", CIM),
        # A type that does not end in the class name is not read as a namespace.
        (f"{NC}Contingency", "Other", CIM),
    ],
)
def test_namespace_of_strips_the_class_name_from_the_type(
    mixed, rdf_type, class_name, expected
):
    repo, _ = mixed

    assert repo._namespace_of(rdf_type, class_name) == expected


# ------------------------------------------------------
# Typed literals: what an edit removes, and what it leaves
# ------------------------------------------------------


def store_with_resistance(lexical: str, datatype, *, normalize: bool = True):
    graph = multi_namespace_graph()
    predicate = URIRef(f"{CIM}Conductor.r")
    graph.set(
        (
            URIRef(LINE),
            predicate,
            Literal(lexical, datatype=datatype, normalize=normalize),
        )
    )
    return CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)


def edit_resistance(repo: CIMRepository) -> set:
    repo.from_uri(LINE).r = 0.07
    repo.commit()
    return values(repo.db, LINE, f"{CIM}Conductor.r")


@pytest.mark.parametrize(
    ("lexical", "datatype"),
    [
        ("0.05", None),
        ("0.05", XSD.double),
        ("1", XSD.integer),
    ],
    ids=["plain", "double", "integer"],
)
def test_an_edit_removes_a_value_whose_literal_matches_the_python_one(
    lexical, datatype
):
    repo = store_with_resistance(lexical, datatype)

    remaining = edit_resistance(repo)

    assert len(remaining) == 1
    assert {str(term) for term in remaining} == {"0.07"}


@pytest.mark.parametrize(
    ("lexical", "datatype", "normalize"),
    [
        ("0.050", None, True),
        ("0.05", XSD.float, True),
        ("0.050", XSD.double, False),
        ("0.05", XSD.decimal, True),
    ],
    ids=["plain-noncanonical", "float", "double-noncanonical", "decimal"],
)
@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR B: an edit removes the Python value's own spelling "
    "(typed double, or str()), so a stored term spelled any other way stays",
)
def test_an_edit_removes_the_exact_term_that_was_stored(lexical, datatype, normalize):
    repo = store_with_resistance(lexical, datatype, normalize=normalize)

    assert len(edit_resistance(repo)) == 1


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR B: a cims:dataType attribute is plain in CIM/XML, but "
    "an edit writes it as a typed xsd:double",
)
def test_an_edited_unit_attribute_stays_a_plain_literal(mixed):
    repo, store = mixed

    repo.from_uri(LINE).r = 0.07
    repo.commit()

    assert values(store, LINE, f"{CIM}Conductor.r") == {Literal("0.07")}


def test_two_edits_in_a_row_leave_one_value(mixed):
    repo, store = mixed
    line = repo.from_uri(LINE)

    line.r = 0.07
    repo.commit()
    line.r = 0.08
    repo.commit()

    assert [float(term) for term in values(store, LINE, f"{CIM}Conductor.r")] == [0.08]


# ======================================================
# URIs and literals: a URL is not always a reference
# ======================================================


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR B: a row's term type is dropped, so a literal that "
    "looks like a URL is read as a reference and fails validation",
)
def test_a_url_literal_reads_back_as_a_string(mixed):
    repo, _ = mixed

    assert repo.from_uri(LOCATION).description == URL


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR B: a URL written to a literal attribute becomes an IRI",
)
def test_a_url_written_to_a_literal_attribute_stays_a_literal(mixed):
    repo, store = mixed

    # A new object: the stored Location of the fixture cannot be loaded yet.
    location = repo.L.Location(name="Site", description="https://example.org/other")
    repo.commit()

    assert values(store, location.uri, f"{CIM}IdentifiedObject.description") == {
        Literal("https://example.org/other")
    }


def test_a_url_written_to_an_association_becomes_an_iri(mixed):
    repo, store = mixed

    location = repo.L.Location(name="Site")
    repo.from_uri(LINE).Location = location
    repo.commit()

    assert values(store, LINE, f"{CIM}PowerSystemResource.Location") == {
        URIRef(location.uri)
    }


# ======================================================
# Classes of another namespace: identity and the write path
# ======================================================


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR C: a class not in the default namespace is not found "
    "without naming the namespace",
)
def test_an_eu_class_is_queried_without_naming_its_namespace(mixed):
    repo, _ = mixed

    assert repo.query(L.BoundaryPoints).count() == 1


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR C: an object is created in the default namespace "
    "unless one is named, so an eu: class has no ontology fields there",
)
def test_an_eu_object_is_created_without_naming_its_namespace(mixed):
    repo, store = mixed

    point = repo.L.BoundaryPoint(name="B")
    repo.commit()

    assert values(store, point.uri, RDF_TYPE) == {URIRef(f"{EU}BoundaryPoint")}


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR C: the reverse collection of a new object is resolved "
    "in the default namespace, where eu:BoundaryPoint is unknown",
)
def test_a_new_object_has_the_reverse_collection_of_an_eu_class(mixed):
    repo, _ = mixed

    node = repo.L.ConnectivityNode(name="N")

    assert node.BoundaryPoints is not None


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR C: the link back to the owner is resolved in the "
    "default namespace, where eu:BoundaryPoint has no ontology",
)
def test_an_eu_object_is_added_to_a_reverse_collection(mixed):
    repo, store = mixed
    node = repo.from_uri(NODE)

    point = node.BoundaryPoints.add(repo.L.BoundaryPoint(namespace=EU, name="B"))
    repo.commit()

    assert values(store, point.uri, f"{EU}BoundaryPoint.ConnectivityNode") == {
        URIRef(NODE)
    }


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR C: model caches are keyed by local name, so cim:Equipment "
    "and cu:Equipment share one model and one set of fields",
)
def test_equipment_of_two_namespaces_has_two_models(mixed):
    repo, _ = mixed
    cu_equipment = repo.from_uri(CU_EQUIPMENT)
    cim_equipment = repo.from_uri(EQUIPMENT)

    assert "ContingencyEquipments" in type(cu_equipment).model_fields
    assert "ContingencyEquipments" not in type(cim_equipment).model_fields


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR C: the extension lookup walks the inheritance chain "
    "of the default namespace's class, which an eu: class has none of",
)
def test_an_extension_on_a_cim_class_reaches_an_eu_subclass(mixed):
    repo, _ = mixed
    repo.extend(L.PowerSystemResources, name_of=lambda ctx: ctx.target_class)

    assert repo.from_uri(NODE).BoundaryPoints.name_of() == "BoundaryPoint"


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR C: ctx.new builds the object from the default "
    "namespace's ontology, where an eu: class has no fields",
)
def test_an_extension_builds_an_object_of_an_eu_class(mixed):
    repo, _ = mixed
    repo.extend(L.BoundaryPoints, make=lambda ctx: ctx.new(name="B"))

    assert repo.from_uri(NODE).BoundaryPoints.make().name == "B"


# ======================================================
# Lookup and the catalog
# ======================================================


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR D: the mRID lookup covers the default namespace only, "
    "and a Network Code object states its mRID in cu:",
)
def test_a_network_code_object_is_found_by_its_mrid(mixed):
    repo, _ = mixed

    assert repo.from_mRID("CE-1").uri == CONTINGENCY_EQUIPMENT


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR D: a collection is matched by the end of its class "
    "name, so ACDCTerminal is taken for Terminal",
)
def test_a_collection_hop_excludes_the_terminals_parent_class(mixed):
    repo, _ = mixed

    terminals = repo.query(L.ACLineSegments).Terminals

    assert [t.mRID for t in terminals.all()] == ["TERM-1"]


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR D: the catalog lists the default namespace's "
    "predicates only, so a field of eu: is matched by its suffix",
)
def test_a_filter_binds_the_predicates_of_every_namespace(mixed):
    repo, _ = mixed

    plan = repo.query(L.ACLineSegments).where(F.shortName == "L1")._compile_plan()

    assert f"<{EU}IdentifiedObject.shortName>" in plan.patterns


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR D: no alias is detected between the eu: namespace the "
    "ontology declares and the one Nordic44's data states",
)
def test_a_data_namespace_is_aliased_to_its_ontology_namespace(mixed):
    repo, _ = mixed

    aliases = {a.data_uri: a.canonical_uri for a in repo.namespaces.aliases}

    assert aliases == {EU_DATA: EU}


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR D: a field is reached by its short name only; there "
    "is no qualified key",
)
def test_a_field_is_read_by_a_qualified_key(mixed):
    repo, _ = mixed

    assert repo.from_uri(LINE)["eu:IdentifiedObject.shortName"] == "L1"


# ======================================================
# Abstract classes
# ======================================================


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR E: a query matches the exact rdf:type, so an abstract "
    "class has no instances",
)
def test_an_abstract_class_counts_its_subclasses(mixed):
    repo, _ = mixed

    assert repo.query(L.ConductingEquipments).count() == 2
