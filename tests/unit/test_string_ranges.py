"""A plain literal whose ontology range is ``xsd:string`` is read as text.

CIM/XML states every value as a plain literal, so a number is told from a name
by its look. A name that looks like a number -- a station called ``"007"`` --
has to stay text where the ontology says the field is a string: read as ``7`` it
cannot even be loaded, since the field's type is ``str``.
"""

from __future__ import annotations

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import XSD

from lazycim import CIMRepository

from ..conftest import RecordingRDFStore
from ..fixtures.namespaces import CIM, EU, LINE, multi_namespace_graph

NAME = f"{CIM}IdentifiedObject.name"
DESCRIPTION = f"{CIM}IdentifiedObject.description"
SHORT_NAME = f"{EU}IdentifiedObject.shortName"
RESISTANCE = f"{CIM}Conductor.r"


def repository(**stated):
    """The multi-namespace model with `predicate: literal` stated on the line."""
    graph = multi_namespace_graph()
    for predicate, literal in stated.items():
        graph.set((URIRef(LINE), URIRef(predicate), literal))
    store = RecordingRDFStore(graph)
    return CIMRepository(store, default_namespace=CIM), store


@pytest.mark.parametrize("text", ["007", "1", "-3", "0.5", "1e3", "true", "False"])
def test_a_plain_string_that_looks_like_something_else_stays_a_string(text):
    repo, _ = repository(**{NAME: Literal(text)})

    assert repo.from_uri(LINE).name == text


def test_every_string_field_of_an_object_stays_a_string():
    repo, _ = repository(**{NAME: Literal("007"), DESCRIPTION: Literal("42")})

    line = repo.from_uri(LINE)

    assert (line.name, line.description) == ("007", "42")


def test_a_field_of_another_namespace_with_a_string_range_stays_a_string():
    repo, _ = repository(**{SHORT_NAME: Literal("12")})

    assert repo.from_uri(LINE).shortName == "12"


def test_a_plain_number_in_a_field_with_no_string_range_is_still_a_number():
    """``Conductor.r`` has a ``cims:dataType`` and no range: a quantity."""
    repo, _ = repository(**{RESISTANCE: Literal("0.05")})

    assert repo.from_uri(LINE).r == 0.05


def test_a_number_in_a_field_the_ontology_does_not_declare_is_still_read_by_its_look():
    unknown = f"{CIM}ACLineSegment.undeclared"
    repo, _ = repository(**{unknown: Literal("007")})

    assert repo.from_uri(LINE).undeclared == 7


def test_a_typed_integer_in_a_string_field_is_still_an_integer_by_its_datatype():
    """Only what the store left untyped is the ontology's to say."""
    repo, _ = repository(**{NAME: Literal("7", datatype=XSD.integer)})

    with pytest.raises(Exception, match="valid string"):
        repo.from_uri(LINE)


def test_a_language_tagged_string_is_text():
    repo, _ = repository(**{NAME: Literal("007", lang="en")})

    assert repo.from_uri(LINE).name == "007"


def test_a_string_that_looks_like_a_number_is_edited_and_replaced_exactly():
    repo, store = repository(**{NAME: Literal("007")})
    line = repo.from_uri(LINE)

    line.name = "008"
    repo.commit()

    assert list(store.graph.objects(URIRef(LINE), URIRef(NAME))) == [Literal("008")]
    assert repo.from_uri(LINE).name == "008"


def test_a_string_edited_from_a_number_like_one_to_text_leaves_one_value():
    repo, store = repository(**{NAME: Literal("1")})
    line = repo.from_uri(LINE)

    line.name = "one"
    repo.commit()

    assert list(store.graph.objects(URIRef(LINE), URIRef(NAME))) == [Literal("one")]


def test_the_stored_term_is_kept_for_the_edit_to_remove():
    repo, _ = repository(**{NAME: Literal("007")})

    line = repo.from_uri(LINE)

    assert line._terms[NAME][0].value == "007"
    assert line._terms[NAME][0].datatype is None


def test_a_string_field_with_a_number_like_value_survives_a_second_load():
    repo, _ = repository(**{NAME: Literal("007")})
    repo.from_uri(LINE)

    repo.invalidate_caches()

    assert repo.from_uri(LINE).name == "007"


def test_a_number_is_restored_from_the_term_that_read_as_it_not_one_that_merely_equals_it():
    """``True == 1``: a value read from "true" is not the text "1" beside it."""
    from lazycim._rdf import Term

    repo, _ = repository()
    repo.from_uri(LINE)  # reads the ontology, and so the range of the name
    values = {"name": True}

    repo._keep_strings(values, {NAME: (Term("1"), Term("true"))})

    assert values == {"name": "true"}
