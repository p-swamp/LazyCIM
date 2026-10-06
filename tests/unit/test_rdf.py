"""Unit tests for the shared rdflib term and parsing helpers.

These rules used to live in three places at once -- the kgraphpy backend, the
test double, and the CIM/XML fixtures -- and had already drifted apart. Pinning
them here is what keeps the copies from reappearing.
"""

import pytest
from rdflib import BNode, Graph, Literal, URIRef

from lazycim._rdf import (
    DEFAULT_PUBLIC_ID,
    parse_into,
    result_to_sparql_json,
    to_binding,
    to_term,
)

CIM = "http://iec.ch/TC57/CIM100#"
RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"


# ======================================================
# to_term
# ======================================================


@pytest.mark.parametrize(
    "value",
    ["http://example.org/x", "https://example.org/x", "urn:uuid:1234", "urn:cim#_a"],
)
def test_strings_with_a_uri_scheme_become_references(value):
    term = to_term(value)

    assert isinstance(term, URIRef)
    assert str(term) == value


@pytest.mark.parametrize(
    "value", ["Line one", "", "ftp://example.org/x", "not a uri", "42"]
)
def test_other_strings_become_literals(value):
    assert isinstance(to_term(value), Literal)


@pytest.mark.parametrize("value", [42, 3.5, True, None])
def test_non_strings_become_literals(value):
    assert isinstance(to_term(value), Literal)


@pytest.mark.parametrize("term", [URIRef("urn:cim#_a"), Literal("x"), BNode("b0")])
def test_terms_pass_through_untouched(term):
    assert to_term(term) is term


# ======================================================
# to_binding
# ======================================================


def test_binding_types_are_distinguished():
    assert to_binding(URIRef("urn:cim#_a")) == {"type": "uri", "value": "urn:cim#_a"}
    assert to_binding(Literal("x")) == {"type": "literal", "value": "x"}

    binding = to_binding(BNode("b0"))
    assert binding["type"] == "bnode"
    assert binding["value"] == "b0"


# ======================================================
# result_to_sparql_json
# ======================================================


@pytest.fixture
def two_line_graph():
    graph = Graph()
    graph.add(
        (URIRef("urn:cim#_l1"), URIRef(f"{CIM}IdentifiedObject.name"), Literal("A"))
    )
    graph.add(
        (URIRef("urn:cim#_l2"), URIRef(f"{CIM}IdentifiedObject.name"), Literal("B"))
    )
    return graph


def test_result_carries_variables_and_bindings(two_line_graph):
    result = result_to_sparql_json(
        two_line_graph.query(
            f"SELECT ?s ?name WHERE {{ ?s <{CIM}IdentifiedObject.name> ?name }}"
        )
    )

    assert result["head"]["vars"] == ["s", "name"]
    names = sorted(b["name"]["value"] for b in result["results"]["bindings"])
    assert names == ["A", "B"]


def test_unbound_optional_variables_are_omitted(two_line_graph):
    """An OPTIONAL that matches nothing leaves its variable out of the binding.

    rdflib reports it as a padded None; the SPARQL results format says an
    unbound variable is absent, not null.
    """
    result = result_to_sparql_json(
        two_line_graph.query(
            f"""
            SELECT ?s ?name ?missing WHERE {{
                ?s <{CIM}IdentifiedObject.name> ?name .
                OPTIONAL {{ ?s <{CIM}IdentifiedObject.description> ?missing }}
            }}
            """
        )
    )

    assert result["head"]["vars"] == ["s", "name", "missing"]
    assert len(result["results"]["bindings"]) == 2
    for binding in result["results"]["bindings"]:
        assert "name" in binding
        assert "missing" not in binding


def test_a_union_branch_that_projects_fewer_variables_is_tolerated(two_line_graph):
    """A UNION can yield a row shorter than the variable list, unlike an OPTIONAL.

    This is why the zip is not strict: rdflib pads OPTIONAL rows but not these.
    """
    result = result_to_sparql_json(
        two_line_graph.query(
            f"""
            SELECT ?s ?name WHERE {{
                {{ ?s <{CIM}IdentifiedObject.name> ?name }}
                UNION
                {{ ?s <urn:absent> ?other }}
            }}
            """
        )
    )

    assert result["head"]["vars"] == ["s", "name"]
    assert len(result["results"]["bindings"]) == 2
    assert all("s" in binding for binding in result["results"]["bindings"])


def test_a_query_matching_nothing_yields_no_bindings(two_line_graph):
    result = result_to_sparql_json(
        two_line_graph.query("SELECT ?s WHERE { ?s <urn:nope> ?o }")
    )

    assert result["results"]["bindings"] == []


# ======================================================
# parse_into
# ======================================================


def _profile(path, body):
    path.write_text(
        f'<?xml version="1.0" encoding="UTF-8"?>\n'
        f'<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="{CIM}">\n{body}\n</rdf:RDF>\n',
        encoding="utf-8",
    )
    return path


@pytest.fixture
def split_profiles(tmp_path):
    """Two profile files describing the same resource, CGMES style.

    The EQ file declares ``_line1``; the TP file refers back to it by bare
    fragment. Only a shared base URI makes those the same resource.
    """
    equipment = _profile(
        tmp_path / "grid_EQ.xml",
        """    <cim:ACLineSegment rdf:ID="_line1">
        <cim:IdentifiedObject.name>Line one</cim:IdentifiedObject.name>
    </cim:ACLineSegment>""",
    )
    topology = _profile(
        tmp_path / "grid_TP.xml",
        """    <cim:Terminal rdf:ID="_t1">
        <cim:Terminal.ConductingEquipment rdf:resource="#_line1"/>
    </cim:Terminal>""",
    )
    return equipment, topology


def test_parsing_returns_the_same_graph_for_chaining(tmp_path, split_profiles):
    graph = Graph()

    assert parse_into(graph, [str(split_profiles[0])], format="xml") is graph


def test_cross_file_references_resolve_to_one_resource(split_profiles):
    graph = parse_into(Graph(), [str(path) for path in split_profiles], format="xml")

    line = URIRef(f"{DEFAULT_PUBLIC_ID}#_line1")

    # The EQ file declared it...
    assert (line, URIRef(f"{CIM}IdentifiedObject.name"), Literal("Line one")) in graph
    # ...and the TP file's reference points at that same URI, not a relative one.
    targets = set(graph.objects(None, URIRef(f"{CIM}Terminal.ConductingEquipment")))
    assert targets == {line}


def test_no_relative_fragment_references_survive(split_profiles):
    graph = parse_into(Graph(), [str(path) for path in split_profiles], format="xml")

    relative = [
        term
        for triple in graph
        for term in triple
        if isinstance(term, URIRef) and str(term).startswith("#")
    ]
    assert relative == []


def test_a_custom_public_id_is_honoured(split_profiles):
    graph = parse_into(
        Graph(),
        [str(path) for path in split_profiles],
        format="xml",
        public_id="urn:example",
    )

    assert (URIRef("urn:example#_line1"), None, None) in graph


def test_format_is_inferred_from_the_suffix_when_unset(tmp_path):
    turtle = tmp_path / "extra.ttl"
    turtle.write_text('<urn:cim#_a> <urn:p> "v" .\n', encoding="utf-8")

    graph = parse_into(Graph(), [str(turtle)])

    assert (URIRef("urn:cim#_a"), URIRef("urn:p"), Literal("v")) in graph


def test_an_explicit_format_overrides_the_suffix(tmp_path):
    """rdflib reads an unknown suffix as Turtle, so RDF/XML needs its format."""
    xml = tmp_path / "extra.txt"
    xml.write_text(
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#" '
        'xmlns:p="urn:p#"><rdf:Description rdf:about="urn:cim#_a">'
        "<p:v>v</p:v></rdf:Description></rdf:RDF>",
        encoding="utf-8",
    )

    graph = parse_into(Graph(), [str(xml)], format="xml")

    assert (URIRef("urn:cim#_a"), URIRef("urn:p#v"), Literal("v")) in graph


def test_parsing_accumulates_across_calls(split_profiles):
    graph = Graph()

    parse_into(graph, [str(split_profiles[0])], format="xml")
    first = len(graph)
    parse_into(graph, [str(split_profiles[1])], format="xml")

    assert len(graph) > first
