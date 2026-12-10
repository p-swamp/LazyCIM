from rdflib import Literal, URIRef
from rdflib.namespace import XSD

from lazycim import GraphLayout
from lazycim.constants import RDF_TYPE
from lazycim.history import (
    ChangeSet,
    ObjectChange,
    fallback_identity,
    object_changes,
    quad,
)

CIM = "http://iec.ch/TC57/CIM100#"
EQ, SSH = "cgmes:model:EQ", "cgmes:model:SSH"
LAYOUT = GraphLayout(model={"EQ": EQ, "SSH": SSH})
BRK, NEW, GONE = "urn:uuid:brk", "urn:uuid:new", "urn:uuid:gone"
OPEN, NAME = f"{CIM}Switch.open", f"{CIM}IdentifiedObject.name"
PHASES, REF = f"{CIM}Terminal.phases", f"{CIM}Terminal.ConductingEquipment"
BOOLEAN = f"{CIM}Boolean"


def describe_from(table):
    calls = []

    def describe(iris):
        calls.append(set(iris))
        return {iri: table[iri] for iri in iris if iri in table}

    return describe, calls


IDS = {BRK: ("brk", "Breaker"), NEW: ("new", "Terminal"), GONE: ("gone", "Breaker")}


def test_a_modified_attribute_is_one_change_with_decoded_values():
    cs = ChangeSet.from_quads(
        [quad(BRK, OPEN, Literal("true"), SSH)],
        [quad(BRK, OPEN, Literal("false"), SSH)],
        LAYOUT,
    )
    describe, calls = describe_from(IDS)

    changes = object_changes(cs, describe, range_of=lambda p: BOOLEAN)

    assert changes == (
        ObjectChange("modify", "brk", "Breaker", "SSH", "Switch.open", True, False),
    )
    assert len(calls) == 1


def test_a_created_object_is_one_change_with_its_fields_and_profile_by_precedence():
    added = [
        quad(NEW, RDF_TYPE, f"{CIM}Terminal", EQ),
        quad(NEW, RDF_TYPE, f"{CIM}Terminal", SSH),
        quad(NEW, NAME, Literal("T"), EQ),
        quad(NEW, REF, URIRef(BRK), EQ),
        quad(NEW, PHASES, URIRef(f"{CIM}PhaseCode.ABC"), EQ),
    ]
    describe, _ = describe_from(IDS)

    (change,) = object_changes(
        ChangeSet.from_quads(added, [], LAYOUT),
        describe,
        is_enumeration=lambda p: p == PHASES,
    )

    assert change == ObjectChange(
        "create",
        "new",
        "Terminal",
        "EQ",
        fields={
            "IdentifiedObject.name": "T",
            "Terminal.ConductingEquipment": {"ref": "brk"},
            "Terminal.phases": {"enum": "PhaseCode.ABC"},
        },
    )


def test_a_deleted_object_and_the_reference_to_it_order_creates_modifies_deletes():
    removed = [
        quad(GONE, RDF_TYPE, f"{CIM}Breaker", EQ),
        quad(GONE, NAME, Literal("G"), EQ),
        quad(NEW, REF, URIRef(GONE), EQ),
    ]
    describe, _ = describe_from(IDS)

    changes = object_changes(ChangeSet.from_quads([], removed, LAYOUT), describe)

    assert [(c.kind, c.mrid, c.attribute) for c in changes] == [
        ("modify", "new", "Terminal.ConductingEquipment"),
        ("delete", "gone", None),
    ]
    assert changes[0].old == {"ref": "gone"} and changes[0].value is None
    assert changes[1].fields == {"IdentifiedObject.name": "G"}


def test_several_values_are_a_sorted_list():
    added = [quad(BRK, NAME, Literal("b"), EQ), quad(BRK, NAME, Literal("a"), EQ)]
    describe, _ = describe_from(IDS)

    (change,) = object_changes(ChangeSet.from_quads(added, [], LAYOUT), describe)

    assert change.value == ["a", "b"]


def test_an_unknown_subject_falls_back_to_its_iri():
    describe, _ = describe_from({})
    cs = ChangeSet.from_quads([quad("urn:cim#_x1", NAME, Literal("x"), EQ)], [], LAYOUT)

    (change,) = object_changes(cs, describe)

    assert (change.mrid, change.cim_class) == ("x1", "Unknown")
    assert fallback_identity("urn:uuid:abc") == ("abc", "Unknown")
    assert fallback_identity("http://grid/model#_42") == ("42", "Unknown")


def test_a_typed_literal_is_decoded_by_its_datatype():
    cs = ChangeSet.from_quads(
        [quad(BRK, NAME, Literal("0.050", datatype=XSD.double, normalize=False), EQ)],
        [],
        LAYOUT,
    )
    describe, _ = describe_from(IDS)

    assert object_changes(cs, describe)[0].value == 0.05
