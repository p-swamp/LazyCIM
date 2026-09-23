"""Unit tests for the kgraphpy-backed RDFLib backend.

This is the backend LazyCIM actually ships for file-based models, so it is
exercised directly rather than through the test suite's own store.
"""

import pytest
from rdflib import BNode, Literal, URIRef

from lazycim.config import MissingSettingError

kgraphpy = pytest.importorskip(
    "kgraphpy", reason="RdflibGraphBackend requires the 'kgraphpy' extra"
)

from lazycim.backends.rdflib import RdflibGraphBackend

CIM = "http://iec.ch/TC57/CIM100#"
RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"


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


# ======================================================
# Construction
# ======================================================


def test_empty_backend_has_an_empty_graph():
    backend = RdflibGraphBackend()

    assert backend.name == "CIM"
    assert len(backend.graph) == 0


def test_files_none_is_treated_as_no_files():
    assert len(RdflibGraphBackend("CIM", files=None).graph) == 0


def test_loading_a_cimxml_file_populates_the_graph(cimxml_file):
    backend = RdflibGraphBackend("grid", files=[str(cimxml_file)])

    assert backend.name == "grid"
    assert len(backend.graph) > 0

    names = list(backend.graph.objects(None, URIRef(f"{CIM}IdentifiedObject.name")))
    assert [str(name) for name in names] == ["Line one"]


def test_loading_merges_namespace_bindings(cimxml_file):
    backend = RdflibGraphBackend("grid", files=[str(cimxml_file)])

    bound = {str(uri) for _prefix, uri in backend.graph.namespace_manager.namespaces()}
    assert CIM in bound


# ======================================================
# execute
# ======================================================


def test_execute_returns_sparql_json(cimxml_file):
    backend = RdflibGraphBackend("grid", files=[str(cimxml_file)])

    result = backend.execute(
        f"SELECT ?s ?name WHERE {{ ?s <{CIM}IdentifiedObject.name> ?name }}"
    )

    assert result["head"]["vars"] == ["s", "name"]
    bindings = result["results"]["bindings"]
    assert len(bindings) == 1
    assert bindings[0]["name"] == {"type": "literal", "value": "Line one"}
    assert bindings[0]["s"]["type"] == "uri"


def test_execute_omits_unbound_variables():
    """An OPTIONAL that does not match must leave its variable out of the row."""
    backend = RdflibGraphBackend()
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")

    result = backend.execute(
        f"""
        SELECT ?s ?missing WHERE {{
            ?s <{CIM}IdentifiedObject.name> ?name .
            OPTIONAL {{ ?s <{CIM}IdentifiedObject.mRID> ?missing }}
        }}
        """
    )

    row = result["results"]["bindings"][0]
    assert "s" in row
    assert "missing" not in row


def test_execute_returns_no_bindings_for_an_unmatched_pattern():
    backend = RdflibGraphBackend()

    result = backend.execute("SELECT ?s WHERE { ?s <http://grid/nope> ?o }")

    assert result["results"]["bindings"] == []


# ======================================================
# Writes
# ======================================================


def test_add_triple_writes_a_literal():
    backend = RdflibGraphBackend()

    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")

    assert (
        URIRef("http://grid/a"),
        URIRef(f"{CIM}IdentifiedObject.name"),
        Literal("A"),
    ) in backend.graph


def test_add_triple_writes_a_reference():
    backend = RdflibGraphBackend()

    backend.add_triple("http://grid/a", f"{CIM}Terminal.ConnectivityNode", "urn:uuid:1")

    assert (
        URIRef("http://grid/a"),
        URIRef(f"{CIM}Terminal.ConnectivityNode"),
        URIRef("urn:uuid:1"),
    ) in backend.graph


def test_remove_triple_removes_an_exact_match():
    backend = RdflibGraphBackend()
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")

    backend.remove_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")

    assert len(backend.graph) == 0


def test_remove_triple_treats_none_as_a_wildcard():
    backend = RdflibGraphBackend()
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.mRID", "A-1")
    backend.add_triple("http://grid/b", f"{CIM}IdentifiedObject.name", "B")

    backend.remove_triple("http://grid/a", None, None)

    assert len(backend.graph) == 1


def test_remove_triple_can_wildcard_the_subject():
    backend = RdflibGraphBackend()
    backend.add_triple("http://grid/a", f"{CIM}Terminal.ConnectivityNode", "urn:uuid:1")
    backend.add_triple("http://grid/b", f"{CIM}Terminal.ConnectivityNode", "urn:uuid:1")

    backend.remove_triple(None, None, "urn:uuid:1")

    assert len(backend.graph) == 0


# ======================================================
# _to_rdflib_term
# ======================================================


@pytest.mark.parametrize(
    "value",
    ["http://grid/a", "https://grid/a", "urn:uuid:1234"],
)
def test_to_rdflib_term_renders_references(value):
    assert RdflibGraphBackend._to_rdflib_term(value) == URIRef(value)


@pytest.mark.parametrize("value", ["plain", 42, 3.5, True])
def test_to_rdflib_term_renders_plain_values_as_literals(value):
    assert RdflibGraphBackend._to_rdflib_term(value) == Literal(value)


@pytest.mark.parametrize("term", [URIRef("http://grid/a"), Literal("x"), BNode("b0")])
def test_to_rdflib_term_passes_rdflib_terms_through(term):
    assert RdflibGraphBackend._to_rdflib_term(term) is term


# ======================================================
# _convert_term
# ======================================================


def test_convert_term_renders_each_node_kind():
    backend = RdflibGraphBackend()

    assert backend._convert_term(URIRef("http://grid/a")) == {
        "type": "uri",
        "value": "http://grid/a",
    }
    assert backend._convert_term(Literal("x")) == {"type": "literal", "value": "x"}
    assert backend._convert_term(BNode("b0")) == {"type": "bnode", "value": "b0"}


def test_convert_term_returns_none_for_an_unknown_node():
    assert RdflibGraphBackend()._convert_term(object()) is None


# ======================================================
# from_env
# ======================================================


def test_from_env_loads_the_declared_files(monkeypatch, cimxml_file):
    monkeypatch.setenv("GRID_CIM_FILES", str(cimxml_file))

    backend = RdflibGraphBackend.from_env("grid")

    assert backend.name == "grid"
    assert len(backend.graph) > 0


def test_from_env_accepts_a_comma_separated_list(monkeypatch, cimxml_file, tmp_path):
    second = tmp_path / "grid_GL.xml"
    second.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="{CIM}">
    <cim:Location rdf:ID="_loc1">
        <cim:IdentifiedObject.name>Location one</cim:IdentifiedObject.name>
    </cim:Location>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("GRID_CIM_FILES", f"{cimxml_file},{second}")

    backend = RdflibGraphBackend.from_env("grid")

    names = {
        str(name)
        for name in backend.graph.objects(None, URIRef(f"{CIM}IdentifiedObject.name"))
    }
    assert names == {"Line one", "Location one"}


def test_from_env_overrides_take_precedence(monkeypatch, cimxml_file):
    monkeypatch.setenv("GRID_CIM_FILES", "does-not-exist.xml")

    backend = RdflibGraphBackend.from_env("grid", files=[str(cimxml_file)])

    assert len(backend.graph) > 0


def test_from_env_requires_the_files_setting(monkeypatch):
    monkeypatch.delenv("GRID_CIM_FILES", raising=False)

    with pytest.raises(MissingSettingError, match="GRID_CIM_FILES"):
        RdflibGraphBackend.from_env("grid")


def test_env_settings_are_declared():
    assert [setting.setting for setting in RdflibGraphBackend.env_settings] == [
        "CIM_FILES"
    ]
    assert RdflibGraphBackend.env_settings[0].required is True


def test_show_config_lists_the_files_variable(capsys):
    RdflibGraphBackend.show_config("grid")

    assert "GRID_CIM_FILES" in capsys.readouterr().out


# ======================================================
# CIMGraph interop
# ======================================================


def test_to_cimgraph_backend_wraps_the_graph():
    pytest.importorskip(
        "cimgraph", reason="CIMGraph interop needs the cimgraph package"
    )
    backend = RdflibGraphBackend()

    connection = backend.to_CIMGraph_backend()

    assert connection.connection_obj is backend.graph
