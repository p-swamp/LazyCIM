"""Unit tests for instance loading, schema discovery and debug output.

These are the code paths the SPARQL batching work rewrites, so they are
pinned here in detail before that work starts.
"""

from typing import Any

import pytest
from rdflib import Literal, URIRef

from lazycim import CIMRepository
from lazycim.constants import RDF_TYPE
from lazycim.lazy import LazyList, LazyObject
from lazycim.repository import debug_object

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import (
    CIM,
    XSD_STRING,
    add_property,
    add_sample_ontology,
    add_subclass_chain,
    graph_from_triples,
    sample_cim_graph,
)

LINE_URI = "http://grid/Line_1"
LOC_URI = "http://grid/Loc_1"


class _FailingStore(RecordingRDFStore):
    """A store that raises for queries matching a marker, and answers the rest."""

    def __init__(self, graph, marker: str, error: Exception) -> None:
        super().__init__(graph)
        self.marker = marker
        self.error = error

    def execute(self, query: str) -> Any:
        if self.marker in " ".join(query.split()):
            raise self.error
        return super().execute(query)


# ======================================================
# Forward and reverse loading
# ======================================================


def test_a_single_reference_becomes_a_lazy_object():
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    assert isinstance(repo.from_uri(LINE_URI).Location, LazyObject)


def test_repeated_references_become_a_lazy_list():
    """Two triples with the same predicate collapse into one collection."""
    graph = graph_from_triples(
        [
            ("http://grid/island", RDF_TYPE, f"{CIM}TopologicalIsland"),
            ("http://grid/island", f"{CIM}Island.Nodes", "http://grid/a"),
            ("http://grid/island", f"{CIM}Island.Nodes", "http://grid/b"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    nodes = repo.from_uri("http://grid/island").Nodes

    assert isinstance(nodes, LazyList)
    assert {node.uri for node in nodes} == {"http://grid/a", "http://grid/b"}


def test_reverse_links_are_named_from_the_predicate_owner():
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    # Terminal.ConductingEquipment -> the owner class is Terminal.
    assert len(repo.from_uri(LINE_URI).Terminals) == 2
    # PositionPoint.Location -> the owner class is PositionPoint.
    assert len(repo.from_uri(LOC_URI).PositionPoints) == 2


def test_a_reverse_collection_is_attached_to_its_owner():
    """So that `add()` knows which resource and field it is extending."""
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    terminals = repo.from_uri(LINE_URI).Terminals

    assert terminals._owner_uri == LINE_URI
    assert terminals._field_name == "Terminals"
    assert all(terminal.ConductingEquipment.uri == LINE_URI for terminal in terminals)


@pytest.mark.parametrize(
    ("source_type", "predicate", "field"),
    [
        (None, "http://example.org/model/Terminal.Node", "Terminals"),
        (
            "http://example.org/model/Breaker",
            "http://example.org/model/feeds",
            "Breakers",
        ),
        (f"{CIM}Breaker", f"{CIM}feeds", "Breakers"),
    ],
    ids=["slash-dotted-predicate", "slash-typed-subject", "hash-typed-subject"],
)
def test_reverse_links_read_local_names_after_either_separator(
    source_type, predicate, field
):
    triples = [
        ("http://grid/target", RDF_TYPE, f"{CIM}ConnectivityNode"),
        ("http://grid/source", predicate, "http://grid/target"),
    ]
    if source_type:
        triples.append(("http://grid/source", RDF_TYPE, source_type))
    repo = CIMRepository(RecordingRDFStore(graph_from_triples(triples)))

    assert len(getattr(repo.from_uri("http://grid/target"), field)) == 1


def test_instances_of_a_class_are_not_a_reverse_collection_of_it():
    """rdf:type points at the class resource, but is not a relationship."""
    graph = graph_from_triples(
        [
            (f"{CIM}Terminal", f"{CIM}IdentifiedObject.mRID", "TERMINAL-CLASS"),
            ("http://grid/t1", RDF_TYPE, f"{CIM}Terminal"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert repo.from_uri(f"{CIM}Terminal").model_dump() == {"mRID": "TERMINAL-CLASS"}


def test_reverse_links_fall_back_to_the_subject_type():
    """A predicate with no 'Owner.field' shape is named from the subject's type."""
    graph = graph_from_triples(
        [
            ("http://grid/target", RDF_TYPE, f"{CIM}ConnectivityNode"),
            ("http://grid/source", RDF_TYPE, f"{CIM}Terminal"),
            # No dot in the local name, so the owner cannot be read off it.
            ("http://grid/source", "http://grid/links", "http://grid/target"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert len(repo.from_uri("http://grid/target").Terminals) == 1


def test_reverse_links_fall_back_to_the_predicate_name_without_a_type():
    """With neither a dotted predicate nor a typed subject, the predicate names it."""
    graph = graph_from_triples(
        [
            ("http://grid/target", RDF_TYPE, f"{CIM}ConnectivityNode"),
            ("http://grid/source", "http://grid/links", "http://grid/target"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    # "links" is pluralized as a bare class name, giving "linkses".
    assert len(repo.from_uri("http://grid/target").linkses) == 1


def test_duplicate_reverse_links_are_recorded_once():
    graph = graph_from_triples(
        [
            ("http://grid/line", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/t1", RDF_TYPE, f"{CIM}Terminal"),
            (
                "http://grid/t1",
                f"{CIM}Terminal.ConductingEquipment",
                "http://grid/line",
            ),
            ("http://grid/t1", f"{CIM}Terminal.AlternateEquipment", "http://grid/line"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert len(repo.from_uri("http://grid/line").Terminals) == 1


def test_a_forward_field_is_not_overwritten_by_a_reverse_collection():
    """A discovered forward value wins over a same-named reverse link."""
    graph = graph_from_triples(
        [
            ("http://grid/a", RDF_TYPE, f"{CIM}ConnectivityNode"),
            ("http://grid/a", f"{CIM}Node.Terminals", "http://grid/marker"),
            ("http://grid/t1", RDF_TYPE, f"{CIM}Terminal"),
            ("http://grid/t1", f"{CIM}Terminal.Node", "http://grid/a"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    node = repo.from_uri("http://grid/a")

    assert isinstance(node.Terminals, LazyObject)
    assert node.Terminals._target_uri == "http://grid/marker"


# ======================================================
# Materialization
# ======================================================


def test_a_loaded_object_is_bound_to_its_resource():
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    line = repo.from_uri(LINE_URI)

    assert line.repo is repo
    assert line._rdf_type == f"{CIM}ACLineSegment"
    assert repo.object_cache[LINE_URI] is line
    assert repo.object_cache["LINE-NIDAROS-STJORDAL"] is line


def test_loading_an_object_traces_its_queries_and_materialization(captured_logs):
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    repo.from_uri(LINE_URI)

    traces = captured_logs.messages("TRACE")
    assert f"Materialized {LINE_URI} as ACLineSegment" in traces
    # Each query is logged with its kind, then its text on the following lines.
    executed = [message.partition("\n") for message in traces if "query:" in message]
    assert [heading for heading, _, _ in executed] == [
        "Executing instance query:",
        "Executing instance query:",
        "Executing ontology query:",
        "Executing ontology query:",
    ]
    assert "SELECT ?s ?p ?o" in executed[0][2]


def test_an_untyped_resource_asks_the_ontology_nothing():
    """There is no class to look up, even when a namespace is configured."""
    graph = graph_from_triples([("http://grid/orphan", f"{CIM}Thing.value", "1")])
    add_sample_ontology(graph)
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    with repo.measure() as work:
        orphan = repo.from_uri("http://grid/orphan")

    assert type(orphan).__name__ == "DynamicCIMObject"
    assert work.by_kind == {"instance": 2}


def test_a_class_is_named_after_its_type_in_a_slash_namespace():
    graph = graph_from_triples(
        [("http://grid/b", RDF_TYPE, "http://example.org/model/Breaker")]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert type(repo.from_uri("http://grid/b")).__name__ == "Breaker"


def test_discovered_fields_are_typed_from_their_values():
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    repo.from_uri(LINE_URI)

    known = repo.models.known_fields["ACLineSegment"]
    assert known["name"] is str
    assert known["r"] is float
    assert known["Terminals"] is Any


def test_fields_the_ontology_declares_are_not_reported_as_discovered(captured_logs):
    graph = graph_from_triples(
        [
            ("http://grid/l", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/l", f"{CIM}IdentifiedObject.name", "L"),
            ("http://grid/l", f"{CIM}Conductor.r", "0.5"),
        ]
    )
    add_sample_ontology(graph)
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    repo.from_uri("http://grid/l")

    assert captured_logs.messages("WARNING") == []


def test_a_namespaced_repository_stamps_the_ontology_fields_on_the_class():
    """Writes are validated against exactly these, so discovered ones must not leak."""
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    line = repo.from_uri(LINE_URI)

    expected = frozenset({"mRID", "name", "r", "x"})
    assert type(line)._ontology_fields == expected
    assert repo.models.ontology_fields["ACLineSegment"] == expected


@pytest.mark.parametrize("with_ontology", [False, True])
def test_a_discovered_field_widens_on_a_later_object_of_the_class(with_ontology):
    """A field found on one object must stay discovered for the next one.

    It used to be written into the cached ontology schema, so the second
    object treated it as declared, refused to widen it, and failed to load.
    """
    graph = graph_from_triples(
        [
            ("http://grid/a", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/a", f"{CIM}Conductor.extra", "3"),
            ("http://grid/b", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/b", f"{CIM}Conductor.extra", "3.7"),
        ]
    )
    if with_ontology:
        add_sample_ontology(graph)
    repo = CIMRepository(RecordingRDFStore(graph))
    repo.from_uri("http://grid/a")

    assert repo.from_uri("http://grid/b").extra == 3.7
    assert "extra" not in repo.schema_cache[f"{CIM}ACLineSegment"]


def test_a_failing_reverse_query_leaves_forward_fields_intact():
    """Backends that reject the reverse pattern must not break loading."""
    store = _FailingStore(sample_cim_graph(), "?s ?p ?target", ValueError("no"))
    repo = CIMRepository(store)

    line = repo.from_uri(LINE_URI)

    assert line.mRID == "LINE-NIDAROS-STJORDAL"
    with pytest.raises(AttributeError):
        line.Terminals


def test_objects_are_cached_by_uri_and_mrid():
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    line = repo.from_uri(LINE_URI)

    assert repo.object_cache[LINE_URI] is line
    assert repo.object_cache["LINE-NIDAROS-STJORDAL"] is line
    assert repo.from_uri(LINE_URI) is line


# ======================================================
# Schema discovery
# ======================================================


def test_schema_discovery_survives_a_failing_ontology_query(captured_logs):
    """An ontology-less store still yields a usable, discovery-built model."""
    store = _FailingStore(
        sample_cim_graph(), "SELECT ?cls ?property ?range", ValueError("no ontology")
    )
    repo = CIMRepository(store)

    line = repo.from_uri(LINE_URI)

    assert line.mRID == "LINE-NIDAROS-STJORDAL"
    assert line.r == 0.052
    assert (
        f"No ontology schema for {CIM}ACLineSegment: no ontology"
        in captured_logs.messages("TRACE")
    )


def test_inheritance_discovery_survives_a_failing_query():
    store = _FailingStore(sample_cim_graph(), "SELECT ?parent", ValueError("no rdfs"))
    repo = CIMRepository(store)

    assert repo._ontology.chain(f"{CIM}ACLineSegment") == [f"{CIM}ACLineSegment"]


def test_the_ontology_schema_is_cached_per_class():
    graph = sample_cim_graph()
    add_subclass_chain(graph, [f"{CIM}ACLineSegment", f"{CIM}IdentifiedObject"])
    add_property(
        graph, f"{CIM}IdentifiedObject.name", f"{CIM}IdentifiedObject", XSD_STRING
    )
    store = RecordingRDFStore(graph)
    repo = CIMRepository(store, default_namespace=CIM)

    first = repo._ontology.ontology_schema("ACLineSegment", CIM)
    store.reset_counts()
    second = repo._ontology.ontology_schema("ACLineSegment", CIM)

    assert second is first
    assert store.query_count == 0


def test_the_discovered_schema_is_cached_per_rdf_type():
    store = RecordingRDFStore(sample_cim_graph())
    repo = CIMRepository(store)

    first = repo._ontology.schema(f"{CIM}ACLineSegment")
    store.reset_counts()
    second = repo._ontology.schema(f"{CIM}ACLineSegment")

    assert second is first
    assert store.query_count == 0


def test_the_predicate_catalog_is_cached_per_namespace():
    store = RecordingRDFStore(sample_cim_graph())
    repo = CIMRepository(store)

    repo._predicates.named(CIM, "name")
    store.reset_counts()
    repo._predicates.named(CIM, "mRID")

    assert store.query_count == 0


def test_invalidating_caches_rereads_the_predicate_catalog():
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))
    repo._predicates.named(CIM, "name")

    repo.invalidate_caches(instances=False)
    with repo.measure() as work:
        repo._predicates.named(CIM, "name")

    assert work.by_kind == {"catalog": 1}


def test_the_predicate_catalog_is_one_catalog_query():
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    with repo.measure() as work:
        repo._predicates.named(CIM, "name")
        repo._predicates.owned_by(CIM, "Terminal")

    assert work.by_kind == {"catalog": 1}


def test_predicates_are_grouped_by_local_name_across_owners():
    graph = graph_from_triples(
        [
            ("http://grid/a", f"{CIM}Terminal.name", "A"),
            ("http://grid/b", f"{CIM}IdentifiedObject.name", "B"),
            ("http://grid/b", f"{CIM}IdentifiedObject.mRID", "B"),
            ("http://grid/c", "http://other/ns#Thing.name", "C"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert repo._predicates.named(CIM, "name") == (
        f"{CIM}IdentifiedObject.name",
        f"{CIM}Terminal.name",
    )
    assert repo._predicates.named(CIM, "unknown") == ()


def test_collection_predicates_can_be_filtered_by_target_class():
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    everything = repo._predicates.owned_by(CIM, "Terminal")
    targeted = repo._predicates.owned_by(CIM, "Terminal", "ConnectivityNode")

    assert f"{CIM}Terminal.ConnectivityNode" in everything
    assert targeted == (f"{CIM}Terminal.ConnectivityNode",)
    # The target is the whole name after the dot, not any suffix of it.
    assert repo._predicates.owned_by(CIM, "Terminal", "Node") == ()


def test_collection_predicates_ignore_predicates_without_an_owner():
    """A predicate with no dot has no owning class, so it joins no collection."""
    graph = graph_from_triples(
        [
            ("http://grid/a", RDF_TYPE, f"{CIM}Terminal"),
            ("http://grid/a", f"{CIM}undotted", "value"),
            ("http://grid/a", f"{CIM}Terminal.name", "A"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert repo._predicates.owned_by(CIM, "Terminal") == (f"{CIM}Terminal.name",)
    assert repo._predicates.owned_by(CIM, "undotted") == ()


def test_collection_predicates_survive_an_undotted_predicate_of_the_same_name():
    """`cim:A` sorts before `cim:Terminal.A` and must not hide it."""
    graph = graph_from_triples(
        [
            ("http://grid/a", f"{CIM}A", "x"),
            ("http://grid/a", f"{CIM}Terminal.A", "y"),
            ("http://grid/a", f"{CIM}Terminal.Nested.b", "z"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert repo._predicates.owned_by(CIM, "Terminal") == (
        f"{CIM}Terminal.A",
        f"{CIM}Terminal.Nested.b",
    )


# ======================================================
# debug_object
# ======================================================


def test_debug_object_prints_an_unloaded_lazy_object(capsys):
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    debug_object(LazyObject(repo, LOC_URI))

    output = capsys.readouterr().out
    assert "[LAZY]" in output
    assert "Location" in output


def test_debug_object_prints_a_loaded_lazy_object(capsys):
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))
    proxy = LazyObject(repo, LOC_URI)
    proxy.load()

    debug_object(proxy)

    assert "[LOADED]" in capsys.readouterr().out


def test_debug_object_prints_a_lazy_list(capsys):
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    debug_object(LazyList(repo, ["http://grid/Term_1", "http://grid/Term_2"]))

    output = capsys.readouterr().out
    assert "LazyList count=2" in output
    assert "[0]" in output
    assert "[1]" in output


def test_debug_object_marks_a_partly_loaded_list(capsys):
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))
    line = repo.from_uri(LINE_URI)
    line.Terminals[0]

    debug_object(line)

    assert "LAZY_LIST (1/2)" in capsys.readouterr().out


def test_debug_object_expands_a_fully_loaded_list(capsys):
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))
    line = repo.from_uri(LINE_URI)
    line.Terminals.load()

    debug_object(line)

    output = capsys.readouterr().out
    assert "LOADED (2/2)" in output
    assert "[0]" in output


def test_debug_object_reports_unknown_provenance_without_an_ontology(capsys):
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    debug_object(repo.from_uri(LINE_URI))

    assert "UNKNOWN" in capsys.readouterr().out


def test_debug_object_skips_private_fields(capsys):
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    debug_object(repo.from_uri(LINE_URI))

    for line in capsys.readouterr().out.splitlines():
        assert not line.startswith("_")


# ======================================================
# Literal handling on load
# ======================================================


def test_numeric_literals_are_coerced_on_load():
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()))

    point = repo.from_uri("http://grid/Point_1")

    assert point.xPosition == 10.45
    assert point.sequenceNumber == 1
    assert isinstance(point.sequenceNumber, int)


def test_boolean_literals_are_coerced_on_load():
    graph = graph_from_triples([("http://grid/s", RDF_TYPE, f"{CIM}Switch")])
    graph.add(
        (URIRef("http://grid/s"), URIRef(f"{CIM}Switch.normalOpen"), Literal("true"))
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    assert repo.from_uri("http://grid/s").normalOpen is True
