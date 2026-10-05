"""Unit tests for SPARQL term serialization."""

import pytest
from rdflib import Graph, Literal, URIRef

from lazycim import CIMRepository, F, L
from lazycim.constants import RDF_TYPE
from lazycim.sparql import iri, literal, values_block

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import CIM, graph_from_triples

NAME = f"{CIM}IdentifiedObject.name"
MRID = f"{CIM}IdentifiedObject.mRID"


def query_matches(graph: Graph, value: str) -> int:
    """Run a FILTER over `value` through the escaping helper and count matches."""
    sparql = (
        f"SELECT ?s WHERE {{ ?s <{NAME}> ?n . FILTER(STR(?n) = {literal(value)}) }}"
    )
    return len(list(graph.query(sparql)))


# ======================================================
# literal
# ======================================================


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, "true"),
        (False, "false"),
        (42, "42"),
        (-7, "-7"),
        (3.5, "3.5"),
        ("plain", '"plain"'),
        ("", '""'),
    ],
)
def test_literal_renders_scalars(value, expected):
    assert literal(value) == expected


def test_booleans_are_not_rendered_as_integers():
    """`bool` is an `int` subclass, so the order of the checks matters."""
    assert literal(True) == "true"
    assert literal(0) == "0"


@pytest.mark.parametrize("value", [None, [1], {"a": 1}, object()])
def test_literal_rejects_unsupported_types(value):
    with pytest.raises(TypeError, match="Unsupported CIM filter literal"):
        literal(value)


@pytest.mark.parametrize(
    "value",
    [
        'a"b',
        "a\\b",
        "a\nb",
        "a\rb",
        "a\tb",
        'quote " and backslash \\ together',
        "'single'",
        "Ås",
        "中文",
    ],
)
def test_escaped_literals_round_trip_through_a_real_query(value):
    """Whatever the helper emits must parse, and must match exactly that value."""
    graph = Graph()
    graph.add((URIRef("http://grid/a"), URIRef(NAME), Literal(value)))
    graph.add((URIRef("http://grid/b"), URIRef(NAME), Literal("something else")))

    assert query_matches(graph, value) == 1


def test_a_literal_cannot_terminate_the_enclosing_string():
    """A crafted value must stay one literal rather than becoming syntax."""
    injected = 'x" . ?a ?b ?c . #'

    rendered = literal(injected)

    graph = Graph()
    graph.add((URIRef("http://grid/a"), URIRef(NAME), Literal(injected)))
    # It parses, and it matches the value itself rather than acting as a pattern.
    assert query_matches(graph, injected) == 1
    assert rendered.count('"') == 2 + rendered.count('\\"')


def test_control_characters_are_rejected():
    with pytest.raises(ValueError, match="control character"):
        literal("a\x00b")


# ======================================================
# iri
# ======================================================


@pytest.mark.parametrize(
    "value",
    [
        "http://grid/a",
        "https://grid/a#fragment",
        "urn:uuid:1234",
        "file:///models/grid.xml",
    ],
)
def test_iri_wraps_a_valid_reference(value):
    assert iri(value) == f"<{value}>"


@pytest.mark.parametrize(
    "value",
    [
        "http://grid/a b",
        "http://grid/<a>",
        'http://grid/"a"',
        "http://grid/{a}",
        "http://grid/a|b",
        "http://grid/a^b",
        "http://grid/a`b",
        "http://grid/a\\b",
        "http://grid/a\nb",
        "http://grid/a\x00b",
    ],
)
def test_iri_rejects_characters_sparql_forbids(value):
    """Silently emitting a broken IRI would corrupt the query, so it raises."""
    with pytest.raises(ValueError, match="not a valid IRI"):
        iri(value)


def test_iri_rejects_a_non_string():
    with pytest.raises(TypeError, match="IRI must be a string"):
        iri(42)


# ======================================================
# values_block
# ======================================================


def test_values_block_renders_every_term():
    block = values_block("?s", ["http://grid/a", "http://grid/b"])

    assert block == "VALUES ?s { <http://grid/a> <http://grid/b> }"


def test_values_block_validates_each_term():
    with pytest.raises(ValueError, match="not a valid IRI"):
        values_block("?s", ["http://grid/a", "http://grid/ b"])


def test_an_empty_values_block_matches_nothing():
    """An empty VALUES is legal SPARQL and binds no rows."""
    assert values_block("?s", []) == "VALUES ?s { }"


# ======================================================
# The bugs this module fixes
# ======================================================


def test_an_mrid_containing_a_quote_can_be_looked_up():
    """`_uri_from_mrid` interpolated the mRID straight into the query text.

    A quote therefore ended the literal and produced a ParseException rather
    than a lookup.
    """
    awkward = 'ID"WITH-QUOTE'
    graph = graph_from_triples(
        [
            ("http://grid/a", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/a", MRID, awkward),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert repo._uri_from_mrid(awkward) == "http://grid/a"
    assert repo.from_mRID(awkward).uri == "http://grid/a"


def test_an_mrid_containing_a_backslash_can_be_looked_up():
    awkward = "ID\\WITH-BACKSLASH"
    graph = graph_from_triples(
        [
            ("http://grid/a", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/a", MRID, awkward),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert repo._uri_from_mrid(awkward) == "http://grid/a"


def test_mrid_lookup_binds_the_predicate_when_the_namespace_is_known():
    """An unbounded `?s ?p ?val` scan is the slowest possible way to find an mRID.

    With a namespace configured the lookup is restricted to the known mRID
    predicates instead.
    """
    graph = graph_from_triples(
        [
            ("http://grid/a", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/a", MRID, "LINE-1"),
        ]
    )
    store = RecordingRDFStore(graph)
    repo = CIMRepository(store, default_namespace=CIM)
    repo._predicates.named(CIM, "mRID")
    store.reset_counts()

    assert repo._uri_from_mrid("LINE-1") == "http://grid/a"

    lookups = [q for q in store.queries if "SELECT ?s" in q]
    assert lookups
    assert any(MRID in q for q in lookups), lookups


def test_a_filter_value_containing_a_quote_still_matches():
    graph = graph_from_triples(
        [
            ("http://grid/a", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/a", NAME, 'LINE "A"'),
            ("http://grid/b", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/b", NAME, "LINE B"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    results = repo.query(L.ACLineSegments).where(F.name == 'LINE "A"').all()

    assert [line.uri for line in results] == ["http://grid/a"]


def test_a_filter_value_containing_non_ascii_still_matches():
    graph = graph_from_triples(
        [
            ("http://grid/a", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/a", NAME, "HJÄLTA Ås"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    results = repo.query(L.ACLineSegments).where(F.name.contains("Ås")).all()

    assert [line.uri for line in results] == ["http://grid/a"]


def test_the_compiler_uses_the_shared_literal_helper():
    """One escaping implementation, so a fix cannot reach only half the queries."""
    from lazycim.query import _SparqlCompiler

    assert _SparqlCompiler._literal('a"b') == literal('a"b')
