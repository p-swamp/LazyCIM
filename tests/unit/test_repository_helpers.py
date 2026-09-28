"""Unit tests for CIMRepository's helpers, error paths and result handling."""

from typing import Any

import pytest

from lazycim import CIMRepository, L
from lazycim.constants import RDF_TYPE
from lazycim.lazy import LazyList, LazyObject
from lazycim.models import DynamicCIMObject

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import (
    CIM,
    XSD_FLOAT,
    add_property,
    add_sample_ontology,
    add_subclass_chain,
    graph_from_triples,
    sample_cim_graph,
)

LINE_URI = "http://grid/Line_1"


@pytest.fixture
def repo() -> CIMRepository:
    return CIMRepository(RecordingRDFStore(sample_cim_graph()))


# ======================================================
# Namespace and name helpers
# ======================================================


@pytest.mark.parametrize(
    ("namespace", "expected"),
    [
        (None, None),
        ("http://iec.ch/TC57/CIM100#", "http://iec.ch/TC57/CIM100#"),
        ("http://example.org/cim/", "http://example.org/cim/"),
        ("http://iec.ch/TC57/CIM100", "http://iec.ch/TC57/CIM100#"),
    ],
)
def test_normalize_namespace(namespace, expected):
    """A namespace without a terminator gets '#', matching CIM convention."""
    assert CIMRepository._normalize_namespace(namespace) == expected


@pytest.mark.parametrize(
    ("uri", "expected"),
    [
        (f"{CIM}IdentifiedObject.mRID", "mRID"),
        (f"{CIM}Terminal", "Terminal"),
        ("http://example.org/cim/Conductor.r", "r"),
        ("http://example.org/cim/Conductor", "Conductor"),
    ],
)
def test_cim_property_name(uri, expected):
    assert CIMRepository._cim_property_name(uri) == expected


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Terminal", "Terminals"),
        ("Bus", "Buses"),
        ("Box", "Boxes"),
        ("Branch", "Branches"),
        ("Bush", "Bushes"),
        ("Battery", "Batteries"),
        ("Day", "Days"),
        ("Key", "Keys"),
        ("Toy", "Toys"),
        ("Buy", "Buys"),
    ],
)
def test_pluralize(name, expected):
    assert CIMRepository._pluralize(name) == expected


# ======================================================
# Value coercion
# ======================================================


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("http://grid/a", True),
        ("https://grid/a", True),
        ("urn:uuid:1234", True),
        ("file:///models/grid.xml", True),
        ("ftp://grid/a", True),
        ("plain text", False),
        ("not:a:scheme", False),
        (42, False),
        (None, False),
    ],
)
def test_looks_like_uri(value, expected):
    """Any RFC 3986 scheme counts, not just http, so file:// backends work."""
    assert CIMRepository._looks_like_uri(value) is expected


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        ("true", True),
        ("TRUE", True),
        ("false", False),
        ("False", False),
        ("42", 42),
        ("-7", -7),
        ("3.5", 3.5),
        ("1e5", 100000.0),
        ("1E5", 100000.0),
        ("not a number", "not a number"),
        ("", ""),
        (42, 42),
        (None, None),
    ],
)
def test_coerce_literal(value, expected):
    assert CIMRepository._coerce_literal(value) == expected


def test_python_type_maps_xsd_datatypes(repo):
    assert repo._python_type(XSD_FLOAT) is float
    assert repo._python_type("http://www.w3.org/2001/XMLSchema#string") is str
    assert repo._python_type("http://grid/unknown") is Any
    assert repo._python_type(None) is Any


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (True, bool),
        (42, int),
        (3.5, float),
        ("text", str),
        ([1, 2], list),
        ({"a": 1}, dict),
        (object(), Any),
    ],
)
def test_infer_python_type(value, expected):
    assert CIMRepository._infer_python_type(value) is expected


def test_infer_python_type_treats_lazy_containers_as_any(repo):
    assert CIMRepository._infer_python_type(LazyObject(repo, LINE_URI)) is Any
    assert CIMRepository._infer_python_type(LazyList(repo, [LINE_URI])) is Any


def test_triple_value_reduces_references_to_uris(repo):
    line = repo.from_uri(LINE_URI)

    assert CIMRepository._triple_value(line) == LINE_URI
    assert CIMRepository._triple_value(LazyObject(repo, LINE_URI)) == LINE_URI
    assert CIMRepository._triple_value("plain") == "plain"


# ======================================================
# Result normalization
# ======================================================


class _ScriptedStore:
    """A store returning a fixed payload, to drive `_query`'s result handling."""

    def __init__(self, payload: Any) -> None:
        self.payload = payload

    def execute(self, query: str) -> Any:
        if isinstance(self.payload, Exception):
            raise self.payload
        return self.payload


def test_query_passes_a_list_result_through_untouched():
    """Backends may hand back already-normalized rows."""
    rows = [{"s": "http://grid/a"}]
    repo = CIMRepository(_ScriptedStore(rows))

    assert repo._query("SELECT ?s WHERE { ?s ?p ?o }") is rows


def test_query_unwraps_sparql_json_bindings():
    repo = CIMRepository(
        _ScriptedStore(
            {
                "results": {
                    "bindings": [{"s": {"type": "uri", "value": "http://grid/a"}}]
                }
            }
        )
    )

    assert repo._query("SELECT ?s WHERE { ?s ?p ?o }") == [{"s": "http://grid/a"}]


def test_query_stringifies_bindings_that_are_not_term_dicts():
    """A backend that hands back bare values must not crash the normalizer."""
    repo = CIMRepository(_ScriptedStore({"results": {"bindings": [{"s": 42}]}}))

    assert repo._query("SELECT ?s WHERE { ?s ?p ?o }") == [{"s": "42"}]


def test_query_handles_a_payload_without_results():
    repo = CIMRepository(_ScriptedStore({}))

    assert repo._query("SELECT ?s WHERE { ?s ?p ?o }") == []


# ======================================================
# Lookup failures
# ======================================================


def test_from_mrid_raises_when_nothing_matches(repo):
    with pytest.raises(ValueError, match="Could not find object with mRID=NOPE"):
        repo.from_mRID("NOPE")


def test_from_mrid_uses_the_cache_on_the_second_call(
    repo,
):
    first = repo.from_mRID("LINE-NIDAROS-STJORDAL")

    assert repo.from_mRID("LINE-NIDAROS-STJORDAL") is first


def test_uri_from_mrid_falls_back_to_a_string_comparison():
    """A typed literal does not match the plain-literal pattern, so STR() is tried."""
    graph = graph_from_triples(
        [(LINE_URI, RDF_TYPE, f"{CIM}ACLineSegment")],
    )
    from rdflib import Literal, URIRef

    graph.add(
        (
            URIRef(LINE_URI),
            URIRef(f"{CIM}IdentifiedObject.mRID"),
            Literal(12345),  # xsd:integer, not a plain string literal
        )
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert repo._uri_from_mrid("12345") == LINE_URI


def test_object_without_an_rdf_type_falls_back_to_the_generic_model():
    graph = graph_from_triples(
        [("http://grid/orphan", f"{CIM}IdentifiedObject.mRID", "ORPHAN")]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    orphan = repo.from_uri("http://grid/orphan")

    assert type(orphan).__name__ == "DynamicCIMObject"
    assert orphan.mRID == "ORPHAN"


def test_most_specific_type_falls_back_when_no_candidate_dominates(repo):
    """Unrelated types share no chain, so the first candidate is kept."""
    candidates = [f"{CIM}Terminal", f"{CIM}Location"]

    assert repo._most_specific_type(candidates) == f"{CIM}Terminal"


def test_generic_owl_types_are_ignored_when_a_cim_type_exists():
    graph = graph_from_triples(
        [
            (LINE_URI, RDF_TYPE, "http://www.w3.org/2002/07/owl#Thing"),
            (LINE_URI, RDF_TYPE, f"{CIM}ACLineSegment"),
            (LINE_URI, f"{CIM}IdentifiedObject.mRID", "LINE-1"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert type(repo.from_uri(LINE_URI)).__name__ == "ACLineSegment"


# ======================================================
# Tracking guards
# ======================================================


def test_query_requires_a_class_token(repo):
    with pytest.raises(TypeError, match="expects a CIM class token"):
        repo.query("ACLineSegment")


def test_query_accepts_a_class_token(repo):
    assert repo.query(L.ACLineSegments).root_class == "ACLineSegment"


def test_add_requires_a_uri(repo):
    with pytest.raises(ValueError, match="without a URI"):
        repo.add(DynamicCIMObject(mRID="M1"))


def test_delete_requires_a_uri(repo):
    with pytest.raises(ValueError, match="without a URI"):
        repo.delete(DynamicCIMObject(mRID="M1"))


def test_add_tracks_an_externally_built_object(repo):
    obj = DynamicCIMObject(mRID="M1")
    obj._uri = "urn:uuid:M1"

    assert repo.add(obj) is obj
    assert repo.status().created == [obj]
    assert repo.object_cache["urn:uuid:M1"] is obj
    assert repo.object_cache["M1"] is obj


def test_create_object_requires_a_namespace(repo):
    with pytest.raises(ValueError, match="no default_namespace"):
        repo.L.Analog(name="A")


def test_resolve_child_predicate_requires_a_namespace(repo):
    line = repo.from_uri(LINE_URI)

    with pytest.raises(ValueError, match="no default_namespace to resolve"):
        repo._resolve_child_predicate("Terminal", "Terminals", line)


def test_warns_when_ontology_is_present_but_no_default_namespace(recwarn):
    """Ontology is loaded and resolvable, but nothing tells the repo its namespace."""
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    repo = CIMRepository(RecordingRDFStore(graph))

    repo.from_uri(LINE_URI)

    assert any(
        issubclass(w.category, UserWarning) and "default_namespace" in str(w.message)
        for w in recwarn.list
    )


def test_no_warning_when_default_namespace_is_set(recwarn):
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    repo.from_uri(LINE_URI)

    assert not recwarn.list


def test_no_warning_when_no_ontology_is_loaded(recwarn):
    """Pure-discovery mode is a supported, intentional configuration."""
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    repo.from_uri(LINE_URI)

    assert not recwarn.list


def test_resolve_child_predicate_rejects_an_ambiguous_relationship():
    """Two fields on the child ranging over the owner cannot be disambiguated."""
    graph = graph_from_triples(
        [("http://grid/cn-1", RDF_TYPE, f"{CIM}ConnectivityNode")]
    )
    add_subclass_chain(graph, [f"{CIM}ConnectivityNode", f"{CIM}IdentifiedObject"])
    add_subclass_chain(graph, [f"{CIM}Analog", f"{CIM}IdentifiedObject"])
    add_property(
        graph, f"{CIM}Analog.PrimaryNode", f"{CIM}Analog", f"{CIM}ConnectivityNode"
    )
    add_property(
        graph, f"{CIM}Analog.BackupNode", f"{CIM}Analog", f"{CIM}ConnectivityNode"
    )
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)
    node = repo.from_uri("http://grid/cn-1")

    with pytest.raises(ValueError, match="found 2 candidate"):
        repo._resolve_child_predicate("Analog", "Analogs", node, "ConnectivityNode")


def test_resolve_empty_collection_returns_none_for_private_names(repo):
    assert repo._resolve_empty_collection("Terminal", LINE_URI, "_private") is None


def test_resolve_empty_collection_returns_none_without_a_namespace(repo):
    assert repo._resolve_empty_collection("Terminal", LINE_URI, "Analogs") is None


def test_range_matches_is_false_for_an_undeclared_range(repo):
    assert repo._range_matches(None, f"{CIM}Terminal") is False


# ======================================================
# Change tracking
# ======================================================


def test_setting_a_field_back_to_its_original_clears_the_change(repo):
    line = repo.from_uri(LINE_URI)
    original = line.name

    line.name = "CHANGED"
    assert repo.status().has_changes is True

    line.name = original

    assert repo.status().has_changes is False
    assert repo.status().modified == {}


def test_successive_changes_keep_the_original_old_value(repo):
    line = repo.from_uri(LINE_URI)
    original = line.name

    line.name = "FIRST"
    line.name = "SECOND"

    old, new = repo.status().modified[LINE_URI]["name"]
    assert (old, new) == (original, "SECOND")


def test_setting_a_field_to_its_current_value_is_not_a_change(repo):
    line = repo.from_uri(LINE_URI)

    line.name = line.name

    assert repo.status().has_changes is False


def test_changes_to_a_pending_creation_are_not_tracked_separately():
    graph = graph_from_triples([])
    add_subclass_chain(graph, [f"{CIM}Analog", f"{CIM}IdentifiedObject"])
    add_property(
        graph,
        f"{CIM}IdentifiedObject.name",
        f"{CIM}IdentifiedObject",
        "http://x#string",
    )
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    analog = repo.L.Analog(name="A")
    analog.name = "B"

    assert repo.status().modified == {}
    assert repo.status().created == [analog]


def test_rollback_skips_objects_that_left_the_cache(repo):
    """An evicted object cannot be restored, but rollback must still complete."""
    line = repo.from_uri(LINE_URI)
    line.name = "CHANGED"
    repo.object_cache.pop(LINE_URI)
    repo.object_cache.pop(line.mRID, None)

    repo.rollback()

    assert repo.status().has_changes is False
