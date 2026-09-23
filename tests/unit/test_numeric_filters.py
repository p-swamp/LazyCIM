"""Numeric comparison filters over untyped CIM/XML literals.

CIM/XML carries no datatypes, so every value parses as a plain string literal.
A SPARQL engine comparing a plain literal against a number does not do what the
caller means: rdflib admits every row, so `F.nominalVoltage >= 500` used to
match 135. These pin the cast that makes the comparison numeric.
"""

import pytest
from rdflib import Graph, Literal, URIRef

from lazycim import CIMRepository, F, L
from lazycim.query import XSD_DOUBLE, _SparqlCompiler

from ..conftest import RecordingRDFStore

CIM = "http://iec.ch/TC57/CIM100#"
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
NOMINAL = f"{CIM}BaseVoltage.nominalVoltage"
NAME = f"{CIM}IdentifiedObject.name"

#: The three voltages Nordic44 actually declares.
VOLTAGES = (135, 300, 420)


def _graph(values=VOLTAGES, *, datatype=None) -> Graph:
    """A BaseVoltage per value, written as CIM/XML would write it."""
    graph = Graph()
    for value in values:
        uri = URIRef(f"urn:cim#_bv{value}")
        graph.add((uri, URIRef(RDF_TYPE), URIRef(f"{CIM}BaseVoltage")))
        graph.add((uri, URIRef(NAME), Literal(f"{value} kV")))
        graph.add((uri, URIRef(NOMINAL), Literal(str(value), datatype=datatype)))
    return graph


@pytest.fixture
def repo() -> CIMRepository:
    return CIMRepository(RecordingRDFStore(_graph()), default_namespace=CIM)


def _matched(repo, expression) -> list[int]:
    found = repo.query(L.BaseVoltages).where(expression).all()
    return sorted(int(obj.nominalVoltage) for obj in found)


# ======================================================
# The bug
# ======================================================


@pytest.mark.parametrize(
    ("threshold", "expected"),
    [(100, [135, 300, 420]), (200, [300, 420]), (300, [300, 420]), (500, [])],
)
def test_greater_or_equal_compares_numerically(repo, threshold, expected):
    assert _matched(repo, F.nominalVoltage >= threshold) == expected


@pytest.mark.parametrize(
    ("threshold", "expected"),
    [(100, []), (200, [135]), (400, [135, 300]), (500, [135, 300, 420])],
)
def test_less_than_compares_numerically(repo, threshold, expected):
    assert _matched(repo, F.nominalVoltage < threshold) == expected


def test_a_threshold_above_every_value_matches_nothing(repo):
    """The regression in its starkest form: this used to return all three."""
    assert _matched(repo, F.nominalVoltage >= 500) == []


def test_greater_than_excludes_the_boundary(repo):
    assert _matched(repo, F.nominalVoltage > 300) == [420]


def test_less_or_equal_includes_the_boundary(repo):
    assert _matched(repo, F.nominalVoltage <= 300) == [135, 300]


def test_a_float_threshold_works(repo):
    assert _matched(repo, F.nominalVoltage > 299.5) == [300, 420]


def test_lexical_ordering_is_not_used(repo):
    """Compared as strings, "135" > "1000" is true and "420" > "1000" is too."""
    assert _matched(repo, F.nominalVoltage > 1000) == []


# ======================================================
# What the cast must not break
# ======================================================


def test_equality_still_matches(repo):
    assert _matched(repo, F.nominalVoltage == 300) == [300]


def test_inequality_still_matches(repo):
    assert _matched(repo, F.nominalVoltage != 300) == [135, 420]


def test_typed_literals_still_compare_correctly():
    """A Turtle or GraphDB source does carry datatypes; the cast must be harmless."""
    xsd_integer = URIRef("http://www.w3.org/2001/XMLSchema#integer")
    repo = CIMRepository(
        RecordingRDFStore(_graph(datatype=xsd_integer)), default_namespace=CIM
    )

    assert _matched(repo, F.nominalVoltage >= 300) == [300, 420]
    assert _matched(repo, F.nominalVoltage >= 500) == []


def test_a_non_numeric_value_never_matches_a_numeric_comparison(repo):
    """Casting a name to a number fails; the row must drop out, not error."""
    assert repo.query(L.BaseVoltages).where(F.name >= 100).all() == []


def test_string_comparisons_are_left_alone(repo):
    """A string threshold means a string comparison, cast or no cast."""
    found = repo.query(L.BaseVoltages).where(F.name == "300 kV").all()

    assert [obj.name for obj in found] == ["300 kV"]


def test_string_operators_are_unaffected(repo):
    found = repo.query(L.BaseVoltages).where(F.name.contains("kV")).all()

    assert len(found) == 3


def test_boolean_matching_is_unaffected():
    """Booleans keep their lexical treatment; CIM/XML writes them as text."""
    graph = _graph()
    uri = URIRef("urn:cim#_bv300")
    graph.add((uri, URIRef(f"{CIM}Equipment.normallyInService"), Literal("true")))
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    found = repo.query(L.BaseVoltages).where(F.normallyInService == True).all()

    assert len(found) == 1


# ======================================================
# The emitted SPARQL
# ======================================================


@pytest.mark.parametrize("operator", [">", ">=", "<", "<=", "=", "!="])
def test_every_numeric_comparison_casts_the_variable(operator):
    """Equality needs it as much as ordering does.

    An untyped "300" is not equal to the number 300 in SPARQL either, so
    `F.nominalVoltage == 300` matched nothing before the cast.
    """
    emitted = _SparqlCompiler._comparison(_SparqlCompiler, "?v", operator, 300)

    assert emitted == f"{XSD_DOUBLE}(?v) {operator} 300"


def test_a_string_value_is_never_cast():
    emitted = _SparqlCompiler._comparison(_SparqlCompiler, "?v", ">", "abc")

    assert XSD_DOUBLE not in emitted


def test_a_boolean_is_never_cast():
    """bool is a subclass of int, so it has to be excluded explicitly."""
    emitted = _SparqlCompiler._comparison(_SparqlCompiler, "?v", "=", True)

    assert XSD_DOUBLE not in emitted


def test_the_cast_is_written_as_a_full_iri():
    """SPARQL 1.1 predefines no prefixes, so `xsd:double` is not portable.

    rdflib accepts the short form; a remote endpoint such as GraphDB is under
    no obligation to, and a rejected query is a broken filter.
    """
    assert XSD_DOUBLE.startswith("<http://www.w3.org/2001/XMLSchema#")
    assert "xsd:" not in _SparqlCompiler._comparison(_SparqlCompiler, "?v", ">", 1)
