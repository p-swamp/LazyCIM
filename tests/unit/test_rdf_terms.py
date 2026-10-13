"""Unit tests for RDF terms: what a store holds, what an edit writes, what a read means.

The Python value an object exposes is not the term the store holds, and every
bug here came from treating the two as one. These pin the shared rules that
reading, writing, GraphDB and the demo graph all use.
"""

import pytest
from rdflib import BNode, Literal, URIRef
from rdflib.namespace import XSD

from lazycim._rdf import (
    Term,
    decode,
    encode,
    lexical_form,
    to_binding,
    to_sparql,
    to_term,
)

DOUBLE = str(XSD.double)
INTEGER = str(XSD.integer)
STRING = str(XSD.string)


# ======================================================
# Bindings and terms
# ======================================================


def test_a_binding_carries_the_datatype_of_a_typed_literal():
    assert to_binding(Literal("0.05", datatype=XSD.double)) == {
        "type": "literal",
        "value": "0.05",
        "datatype": DOUBLE,
    }


def test_a_binding_carries_the_language_of_a_tagged_literal():
    assert to_binding(Literal("hei", lang="nb")) == {
        "type": "literal",
        "value": "hei",
        "xml:lang": "nb",
    }


def test_a_plain_literal_binding_has_neither():
    assert to_binding(Literal("0.05")) == {"type": "literal", "value": "0.05"}


@pytest.mark.parametrize(
    "term",
    [
        URIRef("urn:cim#_a"),
        BNode("b0"),
        Literal("0.05"),
        Literal("0.050", datatype=XSD.double, normalize=False),
        Literal("hei", lang="nb"),
    ],
    ids=["uri", "bnode", "plain", "typed-not-normalised", "language"],
)
def test_a_term_round_trips_through_a_binding_and_back_to_rdflib(term):
    back = Term.from_binding(to_binding(term)).to_rdflib()

    assert back == term
    assert str(back) == str(term)
    assert Term.from_rdflib(term) == Term.from_binding(to_binding(term))


def test_a_term_from_a_bare_value_has_no_kind():
    term = Term.from_binding("http://grid/a")

    assert term == Term("http://grid/a")
    assert term.kind is None
    assert isinstance(term.to_rdflib(), URIRef)
    assert isinstance(Term("plain").to_rdflib(), Literal)


def test_a_term_passes_through_from_binding():
    term = Term("1", "literal")

    assert Term.from_binding(term) is term


def test_an_old_style_typed_literal_binding_reads_as_a_literal():
    assert Term.from_binding({"type": "typed-literal", "value": "1"}).kind == "literal"


def test_to_term_accepts_a_term():
    assert to_term(Term("urn:x", "literal")) == Literal("urn:x")


@pytest.mark.parametrize(
    ("term", "reference"),
    [
        (Term("a", "uri"), True),
        (Term("a", "bnode"), True),
        (Term("a", "literal"), False),
        (Term("a"), False),
    ],
)
def test_is_reference(term, reference):
    assert term.is_reference is reference


# ======================================================
# to_sparql
# ======================================================


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "UNDEF"),
        (URIRef("http://grid/a"), "<http://grid/a>"),
        ("https://grid/a", "<https://grid/a>"),
        ("urn:uuid:1", "<urn:uuid:1>"),
        (BNode("b0"), "_:b0"),
        ("plain", '"plain"'),
        (Literal(0.5, datatype=XSD.double), Literal(0.5, datatype=XSD.double).n3()),
        (True, Literal(True).n3()),
        (Term("http://grid/a", "uri"), "<http://grid/a>"),
        (Term("http://grid/a", "literal"), '"http://grid/a"'),
    ],
)
def test_to_sparql(value, expected):
    assert to_sparql(value) == expected


# ======================================================
# encode: what an edit writes
# ======================================================


def test_a_plain_literal_stays_plain():
    term = encode(0.07, Term("0.050", "literal"))

    assert term == Literal("0.07")
    assert term.datatype is None


def test_a_typed_literal_keeps_its_datatype():
    term = encode(0.07, Term("0.05", "literal", DOUBLE))

    assert term.datatype == XSD.double
    assert str(term) == "0.07"


def test_an_integer_keeps_its_datatype():
    term = encode(3, Term("2", "literal", INTEGER))

    assert (str(term), term.datatype) == ("3", XSD.integer)


def test_a_plain_boolean_is_spelled_as_cim_xml_spells_it():
    assert str(encode(True, Term("false", "literal"))) == "true"
    assert lexical_form(False) == "false"
    assert lexical_form(7) == "7"


def test_a_language_tag_carries_over_to_a_string():
    term = encode("hallo", Term("hei", "literal", None, "nb"))

    assert (str(term), term.language) == ("hallo", "nb")


def test_a_typed_string_stays_typed_but_a_number_does_not_take_text():
    assert encode("b", Term("a", "literal", STRING)).datatype == XSD.string
    assert encode("abc", Term("1", "literal", DOUBLE)).datatype is None


def test_a_reference_stays_a_reference():
    assert encode("http://grid/b", Term("http://grid/a", "uri")) == URIRef(
        "http://grid/b"
    )


def test_a_url_over_a_stored_literal_stays_a_literal():
    stored = Term("https://y.org/", "literal")

    assert encode("https://x.org/", stored) == Literal("https://x.org/")


def test_an_xsd_range_types_a_new_value():
    term = encode(0.5, range_uri=str(XSD.float))

    assert (str(term), term.datatype) == ("0.5", XSD.float)


def test_a_data_type_attribute_is_written_plain():
    term = encode(0.5, is_attribute=True)

    assert term == Literal("0.5")
    assert term.datatype is None


def test_with_nothing_known_the_python_type_decides():
    assert encode(0.5).datatype == XSD.double
    assert encode(2).datatype == XSD.integer
    assert encode(True).datatype == XSD.boolean


def test_a_string_stays_plain_whatever_the_range():
    assert encode("a", range_uri=STRING).datatype is None
    assert encode("a", range_uri=DOUBLE).datatype is None


@pytest.mark.parametrize(
    ("kwargs", "expected"),
    [
        ({}, URIRef),
        ({"is_attribute": True}, Literal),
        ({"range_uri": STRING}, Literal),
    ],
    ids=["association", "attribute", "xsd-range"],
)
def test_a_url_is_an_iri_only_for_an_association(kwargs, expected):
    assert isinstance(encode("https://example.org/x", **kwargs), expected)


@pytest.mark.parametrize("term", [URIRef("urn:a"), Literal("x"), BNode("b")])
def test_an_rdflib_term_is_written_as_it_is(term):
    assert encode(term, Term("other", "literal")) is term


def test_a_term_is_written_as_what_it_stands_for():
    assert encode(Term("0.050", "literal", DOUBLE)) == Literal(
        "0.050", datatype=XSD.double, normalize=False
    )


# ======================================================
# decode: what a stored term reads as
# ======================================================


@pytest.mark.parametrize(
    ("term", "expected"),
    [
        (Term("0.05", "literal", DOUBLE), 0.05),
        (Term("0.05", "literal", str(XSD.decimal)), 0.05),
        (Term("7", "literal", INTEGER), 7),
        (Term("7", "literal", str(XSD.int)), 7),
        (Term("true", "literal", str(XSD.boolean)), True),
        (Term("0", "literal", str(XSD.boolean)), False),
        (Term("1", "literal", STRING), "1"),
        (Term("true", "literal", STRING), "true"),
        (Term("0.05", "literal"), 0.05),
        (Term("true", "literal"), True),
        (Term("12", "literal", None, "nb"), "12"),
        (Term("http://grid/a", "uri"), "http://grid/a"),
        (Term("2020-01-01", "literal", str(XSD.date)), "2020-01-01"),
        (Term("1.5", "literal", INTEGER), 1.5),
        (Term("maybe", "literal", str(XSD.boolean)), "maybe"),
    ],
)
def test_decode(term, expected):
    value = decode(term)

    assert value == expected
    assert type(value) is type(expected)


def test_a_plain_literal_with_an_xsd_string_range_is_not_coerced():
    assert decode(Term("12", "literal"), STRING) == "12"
