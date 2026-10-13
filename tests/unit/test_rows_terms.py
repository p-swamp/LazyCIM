"""Forward rows that carry RDF terms: the kind of term decides reference or literal."""

from lazycim._rdf import Term
from lazycim._rows import forward_fields
from lazycim.constants import RDF_TYPE

from ..fixtures.graphs import CIM

DOUBLE = "http://www.w3.org/2001/XMLSchema#double"
STRING = "http://www.w3.org/2001/XMLSchema#string"


def test_a_literal_that_looks_like_a_url_is_a_literal():
    fields = forward_fields(
        [
            {
                "p": f"{CIM}IdentifiedObject.description",
                "o": Term("https://x.org/", "literal"),
            }
        ]
    )

    assert fields.literals == {"description": "https://x.org/"}
    assert fields.references == {}


def test_a_uri_term_is_a_reference_even_without_a_known_scheme():
    fields = forward_fields([{"p": f"{CIM}A.b", "o": Term("mailto:a@b", "uri")}])

    assert fields.references == {"b": ["mailto:a@b"]}
    assert fields.literals == {}


def test_a_blank_node_is_not_followed_as_a_reference():
    fields = forward_fields([{"p": f"{CIM}A.b", "o": Term("b0", "bnode")}])

    assert fields.references == {}
    assert fields.literals == {"b": "b0"}


def test_a_term_without_a_kind_is_judged_by_its_look():
    fields = forward_fields(
        [
            {"p": f"{CIM}A.link", "o": Term("http://grid/x")},
            {"p": f"{CIM}A.text", "o": Term("hello")},
        ]
    )

    assert fields.references == {"link": ["http://grid/x"]}
    assert fields.literals == {"text": "hello"}


def test_a_typed_literal_is_decoded_by_its_datatype():
    fields = forward_fields(
        [
            {"p": f"{CIM}A.r", "o": Term("0.050", "literal", DOUBLE)},
            {"p": f"{CIM}A.n", "o": Term("1", "literal", STRING)},
        ]
    )

    assert fields.literals == {"r": 0.05, "n": "1"}


def test_the_terms_are_kept_per_predicate_without_the_type():
    first = Term("0.05", "literal")
    second = Term("0.050", "literal", DOUBLE)
    fields = forward_fields(
        [
            {"p": RDF_TYPE, "o": Term(f"{CIM}ACLineSegment", "uri")},
            {"p": f"{CIM}Conductor.r", "o": first},
            {"p": f"{CIM}Conductor.r", "o": second},
        ]
    )

    assert fields.rdf_types == [f"{CIM}ACLineSegment"]
    assert fields.terms == {f"{CIM}Conductor.r": (first, second)}
