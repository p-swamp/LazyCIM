"""Unit tests for SPARQL term serialization."""

import pytest
from rdflib import Graph, Literal, URIRef

from lazycim import CIMRepository, F, L
from lazycim.constants import RDF_TYPE
from lazycim.sparql import has_dataset_clause, iri, literal, values_block, with_dataset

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


@pytest.mark.parametrize(
    ("value", "type_name"),
    [(None, "NoneType"), ([1], "list"), ({"a": 1}, "dict"), (object(), "object")],
)
def test_literal_rejects_unsupported_types(value, type_name):
    with pytest.raises(
        TypeError, match=f"^Unsupported CIM filter literal: {type_name}$"
    ):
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


@pytest.mark.parametrize("character", ["\x00", "\x1f", "\x7f"])
def test_control_characters_are_rejected(character):
    with pytest.raises(ValueError) as raised:
        literal(f"a{character}b")

    assert str(raised.value) == (
        f"{f'a{character}b'!r} contains control character {character!r}, "
        "which has no SPARQL escape."
    )


@pytest.mark.parametrize("character", [" ", "~", "\x80"])
def test_the_characters_around_the_control_ranges_are_kept(character):
    assert literal(f"a{character}b") == f'"a{character}b"'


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


def test_iri_accepts_the_first_printable_character():
    """0x21 is the first character IRIREF allows; 0x20 and below are not."""
    assert iri("http://grid/a!b") == "<http://grid/a!b>"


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
    with pytest.raises(ValueError, match="not a valid IRI") as raised:
        iri(value)

    assert str(raised.value).endswith("which SPARQL does not allow between < and >.")


def test_iri_rejects_a_non_string():
    with pytest.raises(TypeError, match=r"^A SPARQL IRI must be a string, got int$"):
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


def test_mrid_lookup_fixes_the_value_so_an_index_serves_it():
    """An unbounded `?s ?p ?val` scan is the slowest possible way to find an mRID.

    The lookup states the mRID itself, which an index serves whatever the
    predicate, and keeps the predicates whose local name is ``mRID``.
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

    [lookup] = [q for q in store.queries if "SELECT ?s" in q]
    assert '?s ?p "LINE-1" .' in lookup
    assert 'STRENDS(STR(?p), ".mRID")' in lookup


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


# ======================================================
# Dataset clauses
# ======================================================

DATASET = "FROM <cgmes:model:EQ>\n"


@pytest.mark.parametrize(
    ("query", "expected"),
    [
        (
            "SELECT ?s WHERE { ?s ?p ?o }",
            "SELECT ?s FROM <cgmes:model:EQ>\nWHERE { ?s ?p ?o }",
        ),
        (
            "SELECT ?s { ?s ?p ?o }",
            "SELECT ?s FROM <cgmes:model:EQ>\n{ ?s ?p ?o }",
        ),
        (
            "ASK { ?s ?p ?o }",
            "ASK FROM <cgmes:model:EQ>\n{ ?s ?p ?o }",
        ),
        (
            "SELECT (COUNT(*) AS ?n) where { ?s ?p ?o }",
            "SELECT (COUNT(*) AS ?n) FROM <cgmes:model:EQ>\nwhere { ?s ?p ?o }",
        ),
    ],
)
def test_a_dataset_clause_goes_before_the_where_clause(query, expected):
    assert with_dataset(query, DATASET) == expected


def test_a_dataset_clause_goes_before_the_outer_where_not_a_subquery():
    query = "SELECT ?n WHERE { { SELECT ?n WHERE { ?n ?p ?o } } }"

    assert with_dataset(query, DATASET).startswith(
        "SELECT ?n FROM <cgmes:model:EQ>\nWHERE { {"
    )


@pytest.mark.parametrize(
    "prologue",
    [
        "PREFIX where: <http://example.org/where#>\n",
        "PREFIX ex: <http://example.org/{where}#>\n",
        "# a comment that says where and {\n",
    ],
)
def test_words_and_braces_in_a_prologue_are_not_the_where_clause(prologue):
    query = f"{prologue}SELECT ?s WHERE {{ ?s ?p ?o }}"

    assert with_dataset(query, DATASET) == (
        f"{prologue}SELECT ?s FROM <cgmes:model:EQ>\nWHERE {{ ?s ?p ?o }}"
    )


def test_a_variable_named_like_the_keyword_is_not_the_where_clause():
    query = "SELECT ?where WHERE { ?where ?p ?o }"

    assert with_dataset(query, DATASET) == (
        "SELECT ?where FROM <cgmes:model:EQ>\nWHERE { ?where ?p ?o }"
    )


def test_no_dataset_leaves_the_query_as_it_is():
    query = "SELECT ?s WHERE { ?s ?p ?o }"

    assert with_dataset(query, "") is query


@pytest.mark.parametrize(
    "query",
    [
        "SELECT ?s FROM <urn:g> WHERE { ?s ?p ?o }",
        "SELECT ?s from named <urn:g> { GRAPH ?g { ?s ?p ?o } }",
        "ASK FROM <urn:g> { ?s ?p ?o }",
    ],
)
def test_a_dataset_clause_is_found_before_the_where_clause(query):
    assert has_dataset_clause(query) is True


@pytest.mark.parametrize(
    "query",
    [
        "SELECT ?from WHERE { ?from ?p ?o }",
        "SELECT ?s WHERE { ?s <urn:p> ?o FILTER(?o = 'FROM') }",
        "PREFIX from: <urn:from#> SELECT ?s WHERE { ?s from:p ?o }",
        "# FROM <urn:g>\nSELECT ?s WHERE { ?s ?p ?o }",
        'SELECT ?s WHERE { ?s ?p "FROM <urn:g>" }',
        "SELECT ?s WHERE { { SELECT ?s FROM <urn:g> WHERE { ?s ?p ?o } } }",
    ],
)
def test_from_in_a_name_string_comment_or_the_where_clause_is_no_dataset_clause(
    query,
):
    assert has_dataset_clause(query) is False
