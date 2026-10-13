"""The ontology says which fields are literal attributes and what range they declare."""

import pytest
from rdflib.namespace import XSD

from lazycim import CIMRepository

from ..conftest import RecordingRDFStore
from ..fixtures.namespaces import CIM, multi_namespace_graph


@pytest.fixture
def ontology():
    repo = CIMRepository(
        RecordingRDFStore(multi_namespace_graph()), default_namespace=CIM
    )
    # Reading a class's schema is what loads its properties.
    repo._ontology.ontology_schema("ACLineSegment", CIM)
    repo._ontology.ontology_schema("Terminal", CIM)
    return repo._ontology


def test_a_data_type_attribute_is_an_attribute(ontology):
    assert ontology.is_attribute(f"{CIM}Conductor.r")


def test_a_property_with_an_xsd_range_is_an_attribute(ontology):
    assert ontology.is_attribute(f"{CIM}IdentifiedObject.name")


def test_an_association_is_not_an_attribute(ontology):
    assert not ontology.is_attribute(f"{CIM}Terminal.ConductingEquipment")


def test_a_property_the_vocabulary_does_not_declare_is_not_an_attribute(ontology):
    assert not ontology.is_attribute(f"{CIM}Breaker.undeclared")


def test_the_declared_range_comes_with_the_domain(ontology):
    assert ontology.declared_range(f"{CIM}IdentifiedObject.name") == str(XSD.string)
    assert ontology.declared_range(f"{CIM}Conductor.r") is None
    assert ontology.declared_range(f"{CIM}Terminal.ConductingEquipment") == (
        f"{CIM}ConductingEquipment"
    )


def test_reading_the_data_type_costs_no_extra_query():
    store = RecordingRDFStore(multi_namespace_graph())
    repo = CIMRepository(store, default_namespace=CIM)
    chain = repo._ontology.chain(f"{CIM}ACLineSegment")
    store.reset_counts()

    repo._ontology.domain_properties(chain)

    # Read with the rest of the schema, once.
    assert store.query_count == 0


def test_clearing_forgets_what_was_read(ontology):
    ontology.clear()

    assert not ontology.is_attribute(f"{CIM}Conductor.r")
    assert ontology.declared_range(f"{CIM}IdentifiedObject.name") is None
