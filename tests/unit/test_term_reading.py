"""Reading keeps the RDF terms the store holds, not only the coerced values."""

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import XSD

from lazycim import CIMRepository
from lazycim._rdf import Term

from ..conftest import RecordingRDFStore
from ..fixtures.namespaces import CIM, LINE, LOCATION, URL, multi_namespace_graph


@pytest.fixture
def repo():
    return CIMRepository(
        RecordingRDFStore(multi_namespace_graph()), default_namespace=CIM
    )


class _ScriptedStore:
    def __init__(self, payload):
        self.payload = payload

    def execute(self, query):
        return self.payload


# ======================================================
# _query(terms=True)
# ======================================================


def test_query_can_return_terms_instead_of_strings():
    repo = CIMRepository(
        _ScriptedStore(
            {
                "results": {
                    "bindings": [
                        {
                            "s": {"type": "uri", "value": "http://grid/a"},
                            "o": {
                                "type": "literal",
                                "value": "0.05",
                                "datatype": str(XSD.double),
                            },
                            "l": {"type": "literal", "value": "hei", "xml:lang": "nb"},
                            "bare": 42,
                        }
                    ]
                }
            }
        )
    )

    (row,) = repo._query("SELECT * WHERE { ?s ?p ?o }", terms=True)

    assert row["s"] == Term("http://grid/a", "uri")
    assert row["o"] == Term("0.05", "literal", str(XSD.double))
    assert row["l"] == Term("hei", "literal", None, "nb")
    assert row["bare"] == Term("42")


def test_query_returns_strings_unless_asked_for_terms():
    repo = CIMRepository(
        _ScriptedStore(
            {
                "results": {
                    "bindings": [
                        {
                            "o": {
                                "type": "literal",
                                "value": "0.05",
                                "datatype": str(XSD.double),
                            }
                        }
                    ]
                }
            }
        )
    )

    assert repo._query("SELECT ?o WHERE { ?s ?p ?o }") == [{"o": "0.05"}]


def test_a_backend_of_plain_rows_gives_terms_of_unknown_kind():
    repo = CIMRepository(_ScriptedStore([{"s": "http://grid/a"}]))

    assert repo._query("SELECT ?s WHERE { ?s ?p ?o }", terms=True) == [
        {"s": Term("http://grid/a")}
    ]


# ======================================================
# What an object keeps
# ======================================================


def test_an_object_keeps_the_terms_its_store_holds(repo):
    line = repo.from_uri(LINE)

    assert line._terms[f"{CIM}Conductor.r"] == (Term("0.05", "literal"),)
    assert line._terms[f"{CIM}Conductor.x"] == (
        Term("0.145", "literal", str(XSD.double)),
    )
    assert line._terms[f"{CIM}IdentifiedObject.name"] == (Term("Line 1", "literal"),)


def test_a_reference_is_kept_as_a_uri_term(repo):
    graph = repo.db.graph
    graph.add(
        (URIRef(LINE), URIRef(f"{CIM}PowerSystemResource.Location"), URIRef(LOCATION))
    )
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    line = repo.from_uri(LINE)

    assert line._terms[f"{CIM}PowerSystemResource.Location"] == (Term(LOCATION, "uri"),)


def test_the_type_is_not_kept_as_a_term(repo):
    assert all(
        not predicate.endswith("#type") for predicate in repo.from_uri(LINE)._terms
    )


def test_an_object_without_a_store_has_no_terms(repo):
    assert repo.L.Location(name="Site")._terms == {}


# ======================================================
# Typed values read by their datatype
# ======================================================


def test_a_url_literal_reads_back_as_a_string(repo):
    assert repo.from_uri(LOCATION).description == URL


def test_a_typed_double_reads_as_a_float(repo):
    assert repo.from_uri(LINE).x == pytest.approx(0.145)


def test_an_xsd_string_that_looks_like_a_number_stays_text():
    graph = multi_namespace_graph()
    graph.set(
        (
            URIRef(LINE),
            URIRef(f"{CIM}IdentifiedObject.name"),
            Literal("007", datatype=XSD.string),
        )
    )
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    assert repo.from_uri(LINE).name == "007"


def test_a_plain_number_is_still_coerced(repo):
    assert repo.from_uri(LINE).r == 0.05
