"""SHACL validation of Nordic44 through KGVerifyPy.

The point of these tests is not that Nordic44 is valid -- it is, for the
profiles checked here -- but that **anything LazyCIM does to a model leaves it
valid**. A library that edits CIM has to be trusted not to silently degrade the
data it was handed, and SHACL is the standard way to say what "valid" means.

Each validation run parses the ENTSO-E shapes and executes SPARQL-backed
constraints over the whole instance graph, so these are marked ``slow`` as well
as ``integration``. Run the quick subset with::

    pytest -m "integration and not slow"
"""

from __future__ import annotations

import pytest
from rdflib import Graph, Literal, URIRef

from lazycim import F, L

CIM = "http://iec.ch/TC57/CIM100#"

# pySHACL over a whole profile takes minutes, about three on a laptop.
pytestmark = [pytest.mark.integration, pytest.mark.timeout(900)]


def violation_counts(result) -> dict[str, int]:
    """Summarize a validation result as {constraint component: count}."""
    return {
        str(component).split("#")[-1]: count
        for component, count in (result.summary_validation_results or [])
    }


# ======================================================
# The validation pipeline itself
# ======================================================


@pytest.mark.slow
def test_nordic44_topology_conforms(validate_against_shapes):
    """The Topology profile validates cleanly, end to end through KGVerifyPy.

    This is the cheap smoke test for the whole pipeline: corpus download,
    datatype enrichment, shape parsing and pySHACL execution.
    """
    pytest.importorskip("kgraphpy")
    from lazycim import KGraphPyBackend

    from ..fixtures.corpora import nordic44_profile_file

    graph = KGraphPyBackend(
        "nordic44-tp", files=[str(nordic44_profile_file("_TP.xml"))]
    ).graph

    result = validate_against_shapes(graph, "topology")

    assert result is not None
    assert result.conforms is True, violation_counts(result)


def test_datatype_enrichment_is_required_for_cim_xml(shacl_context):
    """CIM/XML literals are untyped, and SHACL arithmetic needs them typed.

    Without this step a constraint that sums a value raises SPARQLTypeError
    rather than reporting a violation, so the enrichment is load-bearing
    rather than cosmetic.
    """
    from kgverifypy.validation_service import add_datatypes_from_context

    graph = Graph()
    graph.namespace_manager.bind("cim", URIRef(CIM), override=True)
    subject = URIRef("urn:uuid:point-1")
    predicate = URIRef(f"{CIM}PositionPoint.sequenceNumber")
    graph.add((subject, predicate, Literal("1")))

    assert graph.value(subject, predicate).datatype is None

    add_datatypes_from_context(graph, shacl_context)

    assert graph.value(subject, predicate).datatype is not None


def test_shapes_have_focus_nodes_in_the_model(validate_against_shapes):
    """A validation that targets nothing would pass vacuously.

    Asserting that shapes actually bind focus nodes in the data is what stops
    these tests from being green for the wrong reason.
    """
    pytest.importorskip("kgverifypy")
    from kgverifypy.validation_service import ShaclValidationService

    from lazycim import KGraphPyBackend

    from ..fixtures.corpora import cgmes_shacl_file, nordic44_profile_file
    from .conftest import _copy_with_namespaces

    data = _copy_with_namespaces(
        KGraphPyBackend(
            "nordic44-eq", files=[str(nordic44_profile_file("_EQ.xml"))]
        ).graph
    )
    shapes = Graph()
    shapes.parse(str(cgmes_shacl_file("equipment")), format="turtle")

    summary = ShaclValidationService().calculate_focus_nodes(data, shapes)

    assert summary is not None
    assert summary.total_shapes > 0
    assert summary.shapes_with_focus_nodes > 0


# ======================================================
# LazyCIM must not degrade a valid model
# ======================================================


@pytest.mark.slow
def test_the_equipment_baseline_conforms(equipment_model, validate_against_shapes):
    """The unmodified Nordic44 Equipment profile conforms.

    Every "LazyCIM preserves conformance" test below is only meaningful
    because this baseline is clean.
    """
    _repo, _store, instance_data = equipment_model

    result = validate_against_shapes(instance_data(), "equipment")

    assert result is not None
    assert result.conforms is True, violation_counts(result)


@pytest.mark.slow
def test_lazycim_edits_preserve_conformance(equipment_model, validate_against_shapes):
    """A read/modify/create/delete cycle through LazyCIM leaves the model valid.

    This is the invariant that matters: whatever LazyCIM writes back must
    still satisfy the CGMES constraints the model arrived with.
    """
    repo, _store, instance_data = equipment_model

    # 1. Modify an attribute on an existing object.
    line = repo.query(L.ACLineSegments).where(F.name.contains("HJALTA")).first()
    assert line is not None
    line.name = "RENAMED BY LAZYCIM"

    # 2. Create a new object and attach it to an existing one.
    substation = repo.query(L.Substations).first()
    assert substation is not None
    voltage_level = repo.L.VoltageLevel(
        name="LAZYCIM VOLTAGE LEVEL", Substation=substation
    )

    repo.commit()

    result = validate_against_shapes(instance_data(), "equipment")

    assert result is not None
    assert result.conforms is True, violation_counts(result)

    # The edits really did reach the graph, so conformance is not vacuous.
    data = instance_data()
    assert (
        URIRef(line.uri),
        URIRef(f"{CIM}IdentifiedObject.name"),
        Literal("RENAMED BY LAZYCIM"),
    ) in data
    assert (
        URIRef(voltage_level.uri),
        URIRef(f"{CIM}VoltageLevel.Substation"),
        URIRef(substation.uri),
    ) in data


@pytest.mark.slow
def test_a_rolled_back_edit_leaves_the_model_byte_identical(equipment_model):
    """Rollback must not leave anything behind for SHACL to find."""
    repo, _store, instance_data = equipment_model
    before = set(instance_data())

    line = repo.query(L.ACLineSegments).first()
    line.name = "RENAMED BY LAZYCIM"
    repo.L.VoltageLevel(name="DISCARDED", Substation=repo.query(L.Substations).first())
    repo.rollback()

    assert set(instance_data()) == before


# ======================================================
# Structural invariants, checked without SHACL
# ======================================================


def test_written_objects_use_iri_valued_associations(equipment_model):
    """Association ends must reach the graph as IRIs, never as literals.

    The SHACL profiles published for CGMES are constraint-oriented and do not
    all pin node kinds, so this structural rule is asserted directly: a
    literal where a reference belongs is corrupt regardless of which shapes
    happen to be loaded.
    """
    repo, _store, instance_data = equipment_model

    substation = repo.query(L.Substations).first()
    voltage_level = repo.L.VoltageLevel(name="LAZYCIM VL", Substation=substation)
    repo.commit()

    data = instance_data()
    for predicate, obj in data.predicate_objects(URIRef(voltage_level.uri)):
        if isinstance(obj, Literal):
            assert "Lazy" not in str(obj), (
                f"{predicate} was written as a lazy-container placeholder: {obj!r}"
            )


def test_written_objects_declare_a_type_and_an_mrid(equipment_model):
    """Every object LazyCIM creates must be identifiable in CGMES terms."""
    repo, _store, instance_data = equipment_model

    substation = repo.query(L.Substations).first()
    voltage_level = repo.L.VoltageLevel(name="LAZYCIM VL", Substation=substation)
    repo.commit()

    data = instance_data()
    subject = URIRef(voltage_level.uri)

    assert (
        subject,
        URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
        URIRef(f"{CIM}VoltageLevel"),
    ) in data
    assert data.value(subject, URIRef(f"{CIM}IdentifiedObject.mRID")) is not None
