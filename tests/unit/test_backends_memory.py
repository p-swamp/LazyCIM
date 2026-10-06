"""Unit tests for the dependency-free in-memory backend.

This is the backend a plain ``pip install LazyCIM`` gets, so it is exercised
directly rather than through the test suite's own store.
"""

import sys

import pytest
from rdflib import BNode, Graph, Literal, URIRef

from lazycim._rdf import DEFAULT_PUBLIC_ID
from lazycim.backends.memory import InMemoryGraphBackend
from lazycim.config import MissingSettingError

CIM = "http://iec.ch/TC57/CIM100#"
RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
NAME = f"{CIM}IdentifiedObject.name"
CONDUCTING_EQUIPMENT = f"{CIM}Terminal.ConductingEquipment"


@pytest.fixture
def cimxml_file(tmp_path):
    """One small CIM/XML profile file on disk."""
    path = tmp_path / "grid_EQ.xml"
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="{CIM}">
    <cim:ACLineSegment rdf:ID="_line1">
        <cim:IdentifiedObject.mRID>LINE-1</cim:IdentifiedObject.mRID>
        <cim:IdentifiedObject.name>Line one</cim:IdentifiedObject.name>
    </cim:ACLineSegment>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def topology_file(tmp_path):
    """A second profile referring to the first by bare fragment."""
    path = tmp_path / "grid_TP.xml"
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="{CIM}">
    <cim:Terminal rdf:ID="_t1">
        <cim:Terminal.ConductingEquipment rdf:resource="#_line1"/>
    </cim:Terminal>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def xml_txt(tmp_path):
    """RDF/XML behind a suffix rdflib would read as Turtle, its fallback."""
    path = tmp_path / "grid.txt"
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="{CIM}">
    <cim:Thing rdf:ID="_a"><cim:IdentifiedObject.name>v</cim:IdentifiedObject.name></cim:Thing>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    return path


@pytest.fixture
def loaded(cimxml_file):
    return InMemoryGraphBackend("grid", files=[str(cimxml_file)])


# ======================================================
# Construction and loading
# ======================================================


def test_needs_no_optional_extras():
    """The whole point of this backend: usable with only core dependencies."""
    assert InMemoryGraphBackend("bare").graph is not None


def test_empty_backend_has_an_empty_graph():
    backend = InMemoryGraphBackend()

    assert backend.name == "memory"
    assert len(backend) == 0


def test_files_none_is_treated_as_no_files():
    assert len(InMemoryGraphBackend("grid", files=None)) == 0


def test_loading_a_cimxml_file_populates_the_graph(loaded):
    assert loaded.name == "grid"
    assert len(loaded) > 0
    assert [str(n) for n in loaded.graph.objects(None, URIRef(NAME))] == ["Line one"]


def test_load_is_chainable_and_merges_profiles(cimxml_file, topology_file):
    backend = (
        InMemoryGraphBackend("grid").load(str(cimxml_file)).load(str(topology_file))
    )

    line = URIRef(f"{DEFAULT_PUBLIC_ID}#_line1")
    assert set(backend.graph.objects(None, URIRef(CONDUCTING_EQUIPMENT))) == {line}


def test_an_existing_graph_can_be_wrapped():
    graph = Graph()
    graph.add((URIRef("urn:cim#_a"), URIRef(NAME), Literal("A")))

    backend = InMemoryGraphBackend("shared", graph=graph)

    assert backend.graph is graph
    assert len(backend) == 1


def test_repr_mentions_name_and_size(loaded):
    text = repr(loaded)

    assert "grid" in text
    assert str(len(loaded)) in text


# ======================================================
# execute
# ======================================================


def test_execute_returns_sparql_json(loaded):
    result = loaded.execute(f"SELECT ?s ?name WHERE {{ ?s <{NAME}> ?name }}")

    assert result["head"]["vars"] == ["s", "name"]
    bindings = result["results"]["bindings"]
    assert len(bindings) == 1
    assert bindings[0]["name"] == {"type": "literal", "value": "Line one"}
    assert bindings[0]["s"]["type"] == "uri"


def test_execute_tolerates_unbound_optionals(loaded):
    result = loaded.execute(
        f"""
        SELECT ?s ?name ?missing WHERE {{
            ?s <{NAME}> ?name .
            OPTIONAL {{ ?s <{CIM}IdentifiedObject.description> ?missing }}
        }}
        """
    )

    assert "missing" not in result["results"]["bindings"][0]


def test_execute_reports_blank_nodes():
    graph = Graph()
    graph.add((BNode("b0"), URIRef(NAME), Literal("anon")))
    backend = InMemoryGraphBackend("anon", graph=graph)

    result = backend.execute(f"SELECT ?s WHERE {{ ?s <{NAME}> ?name }}")

    assert result["results"]["bindings"][0]["s"]["type"] == "bnode"


# ======================================================
# Writes
# ======================================================


def test_add_triple_writes_a_literal(loaded):
    loaded.add_triple("urn:cim#_x", NAME, "New")

    assert (URIRef("urn:cim#_x"), URIRef(NAME), Literal("New")) in loaded.graph


def test_add_triple_writes_a_reference_for_uri_strings(loaded):
    loaded.add_triple("urn:cim#_t", CONDUCTING_EQUIPMENT, "urn:cim#_line1")

    obj = next(loaded.graph.objects(URIRef("urn:cim#_t"), URIRef(CONDUCTING_EQUIPMENT)))
    assert isinstance(obj, URIRef)


def test_add_triples_writes_a_batch(loaded):
    loaded.add_triples([("urn:cim#_a", NAME, "A"), ("urn:cim#_b", NAME, "B")])

    assert (URIRef("urn:cim#_a"), URIRef(NAME), Literal("A")) in loaded.graph
    assert (URIRef("urn:cim#_b"), URIRef(NAME), Literal("B")) in loaded.graph


def test_batch_write_methods_are_overridden_not_inherited():
    """The repository probes for these; inheriting the loop would hide the batch path."""
    assert "add_triples" in InMemoryGraphBackend.__dict__
    assert "remove_triples" in InMemoryGraphBackend.__dict__


def test_remove_triple_removes_an_exact_match(loaded):
    loaded.remove_triple("urn:cim#_line1", NAME, "Line one")

    assert list(loaded.graph.objects(None, URIRef(NAME))) == []


def test_remove_triple_with_a_predicate_leaves_the_other_predicates(loaded):
    loaded.remove_triple("urn:cim#_line1", NAME, None)

    line = URIRef("urn:cim#_line1")
    assert (line, URIRef(NAME), None) not in loaded.graph
    assert (line, URIRef(f"{CIM}IdentifiedObject.mRID"), None) in loaded.graph


def test_remove_triple_treats_none_as_a_wildcard(loaded):
    loaded.remove_triple("urn:cim#_line1", None, None)

    assert (URIRef("urn:cim#_line1"), None, None) not in loaded.graph


def test_remove_triples_treats_patterns_as_alternatives(loaded):
    loaded.add_triples([("urn:cim#_a", NAME, "A"), ("urn:cim#_b", NAME, "B")])

    loaded.remove_triples([("urn:cim#_a", None, None), ("urn:cim#_b", None, None)])

    assert (URIRef("urn:cim#_a"), None, None) not in loaded.graph
    assert (URIRef("urn:cim#_b"), None, None) not in loaded.graph
    assert (URIRef("urn:cim#_line1"), None, None) in loaded.graph


def test_from_env_defaults_to_the_memory_prefix(monkeypatch, cimxml_file):
    monkeypatch.setenv("MEMORY_FILES", str(cimxml_file))

    assert InMemoryGraphBackend.from_env().name == "memory"


def test_remove_triples_keeps_triples_differing_in_the_object(loaded):
    loaded.add_triples([("urn:cim#_a", NAME, "A"), ("urn:cim#_a", NAME, "B")])

    loaded.remove_triples([("urn:cim#_a", NAME, "A")])

    assert (URIRef("urn:cim#_a"), URIRef(NAME), Literal("B")) in loaded.graph


def test_remove_triples_removes_only_an_exact_pattern(loaded):
    mrid = f"{CIM}IdentifiedObject.mRID"
    loaded.add_triples([("urn:cim#_a", NAME, "A"), ("urn:cim#_a", mrid, "A")])

    loaded.remove_triples([("urn:cim#_a", NAME, "A")])

    assert (URIRef("urn:cim#_a"), URIRef(NAME), None) not in loaded.graph
    assert (URIRef("urn:cim#_a"), URIRef(mrid), Literal("A")) in loaded.graph


# ======================================================
# Parser format and base URI
# ======================================================


def test_the_constructor_passes_the_format_to_the_parser(xml_txt):
    backend = InMemoryGraphBackend("grid", files=[str(xml_txt)], format="xml")

    assert (URIRef(f"{DEFAULT_PUBLIC_ID}#_a"), None, None) in backend.graph


def test_load_takes_its_own_format_and_public_id(xml_txt):
    backend = InMemoryGraphBackend("grid")

    backend.load(xml_txt, format="xml", public_id="urn:other")

    assert (URIRef("urn:other#_a"), None, None) in backend.graph


# ======================================================
# serialize
# ======================================================


def test_serialize_returns_text_when_no_destination(loaded):
    assert "Line one" in loaded.serialize(format="turtle")


def test_serialize_round_trips_through_a_file(loaded, tmp_path):
    target = tmp_path / "out.xml"

    assert loaded.serialize(target) is None

    reloaded = InMemoryGraphBackend("again", files=[str(target)], format="xml")
    assert [str(n) for n in reloaded.graph.objects(None, URIRef(NAME))] == ["Line one"]


# ======================================================
# from_env
# ======================================================


def test_from_env_reads_prefixed_variables(monkeypatch, cimxml_file):
    monkeypatch.setenv("GRID_FILES", str(cimxml_file))

    assert len(InMemoryGraphBackend.from_env("grid")) > 0


def test_from_env_accepts_several_comma_separated_files(
    monkeypatch, cimxml_file, topology_file
):
    monkeypatch.setenv("GRID_FILES", f"{cimxml_file},{topology_file}")

    backend = InMemoryGraphBackend.from_env("grid")

    assert (URIRef(f"{DEFAULT_PUBLIC_ID}#_t1"), None, None) in backend.graph


def test_from_env_honours_a_custom_public_id(monkeypatch, cimxml_file):
    monkeypatch.setenv("GRID_FILES", str(cimxml_file))
    monkeypatch.setenv("GRID_PUBLIC_ID", "urn:example")

    backend = InMemoryGraphBackend.from_env("grid")

    assert (URIRef("urn:example#_line1"), None, None) in backend.graph


def test_from_env_overrides_win_over_the_environment(monkeypatch, cimxml_file):
    monkeypatch.setenv("GRID_FILES", "does-not-exist.xml")

    assert len(InMemoryGraphBackend.from_env("grid", files=[str(cimxml_file)])) > 0


def test_from_env_reads_the_format_and_names_the_backend(monkeypatch, xml_txt):
    monkeypatch.setenv("GRID_FILES", str(xml_txt))
    monkeypatch.setenv("GRID_FORMAT", "xml")

    backend = InMemoryGraphBackend.from_env("grid")

    assert backend.name == "grid"
    assert (URIRef(f"{DEFAULT_PUBLIC_ID}#_a"), None, None) in backend.graph


def test_from_env_format_and_public_id_overrides_win(monkeypatch, xml_txt):
    monkeypatch.setenv("GRID_FILES", str(xml_txt))
    monkeypatch.setenv("GRID_FORMAT", "turtle")
    monkeypatch.setenv("GRID_PUBLIC_ID", "urn:env")

    backend = InMemoryGraphBackend.from_env(
        "grid", format="xml", public_id="urn:override"
    )

    assert (URIRef("urn:override#_a"), None, None) in backend.graph


def test_from_env_requires_files(monkeypatch):
    monkeypatch.delenv("GRID_FILES", raising=False)

    with pytest.raises(MissingSettingError, match="GRID_FILES"):
        InMemoryGraphBackend.from_env("grid")


def test_show_config_lists_the_variables(capsys):
    InMemoryGraphBackend.show_config("grid")

    printed = capsys.readouterr().out
    assert "GRID_FILES" in printed
    assert "GRID_PUBLIC_ID" in printed


# ======================================================
# to_CIMGraph_backend
# ======================================================


def test_to_cimgraph_backend_explains_a_missing_package_exactly(monkeypatch, loaded):
    monkeypatch.setitem(sys.modules, "cimgraph", None)

    with pytest.raises(
        ImportError,
        match=r"^to_CIMGraph_backend\(\) requires the 'cimgraph' package\. "
        r"Install it with: pip install cim-graph$",
    ):
        loaded.to_CIMGraph_backend()


def test_to_cimgraph_backend_explains_a_missing_package(monkeypatch, loaded):
    """cimgraph is optional and undeclared, so the hint has to name the install."""
    monkeypatch.setitem(sys.modules, "cimgraph", None)

    with pytest.raises(ImportError, match="pip install cim-graph"):
        loaded.to_CIMGraph_backend()


def test_to_cimgraph_backend_wraps_the_graph(cimgraph_stub, loaded):
    connection = loaded.to_CIMGraph_backend()

    assert isinstance(connection, cimgraph_stub)
    assert connection.connection_obj is loaded.graph
