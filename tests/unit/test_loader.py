"""Public behavior tests for loading CIM objects out of a graph."""

from loguru import logger
from rdflib import Graph, Literal, URIRef

from lazycim.cim_loader import (
    CIMRepository,
    DynamicCIMObject,
    LazyList,
    LazyObject,
    debug_object,
)

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import (
    CIM,
    RDF_TYPE,
    XSD_STRING,
    add_property,
    add_subclass_chain,
    graph_from_cimxml_files,
    graph_from_triples,
)


def test_missing_ontology_model_generation(sample_repository):
    """Without an ontology, models are generated from the discovered attributes."""
    repo, _ = sample_repository

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")

    assert line is not None
    assert isinstance(line, DynamicCIMObject)
    assert line.__class__.__name__ == "ACLineSegment"
    assert line.mRID == "LINE-NIDAROS-STJORDAL"
    assert line.name == "LINE-NIDAROS-STJORDAL"
    assert line.r == 0.052
    assert line.x == 0.145


def test_lazy_loading_only_on_access(sample_repository):
    """Linked objects load only when one of their attributes is accessed."""
    repo, store = sample_repository

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")

    # Location is a LazyObject and is not loaded yet.
    assert isinstance(line.Location, LazyObject)
    assert line.Location._cached is None

    queries_before = store.query_count

    loc_name = line.Location.name

    assert loc_name == "Line1_Location"
    assert line.Location._cached is not None
    assert store.query_count > queries_before


def test_reverse_relationships_terminals_and_positions(sample_repository):
    """Reverse relationships resolve into canonical plural collections."""
    repo, _ = sample_repository

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")

    assert isinstance(line.Terminals, LazyList)
    assert len(line.Terminals) == 2

    terminal_names = sorted(terminal.name for terminal in line.Terminals)
    assert terminal_names == ["Line1_T1", "Line1_T2"]

    terminal = line.Terminals[0]
    assert terminal.ConductingEquipment.name == "LINE-NIDAROS-STJORDAL"
    assert terminal.ConnectivityNode.name in {"NIDAROS_BUS", "STJORDAL_BUS"}

    location = line.Location
    assert len(location.PositionPoints) == 2
    positions = sorted(point.xPosition for point in location.PositionPoints)
    assert positions == [10.45, 10.89]


def test_case_insensitivity_and_aliases(sample_repository):
    """Attributes resolve case-insensitively and through singular/plural aliases."""
    repo, _ = sample_repository

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")

    assert line.mrid == "LINE-NIDAROS-STJORDAL"
    assert line.location.name == "Line1_Location"
    assert len(line.Terminal) == 2

    points = line.Location.points
    assert len(points) == 2
    assert sorted(point.x for point in points) == [10.45, 10.89]
    assert sorted(point.y for point in points) == [63.42, 63.48]
    assert sorted(point.seq for point in points) == [1, 2]


def test_ontology_schema_discovery(sample_repository_with_ontology):
    """Declared RDFS domain/range drive the generated model fields."""
    repo, _ = sample_repository_with_ontology

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")

    assert line.name == "LINE-NIDAROS-STJORDAL"
    assert line.r == 0.052
    assert line.x == 0.145
    assert "r" in line.__class__.model_fields
    assert "name" in line.__class__.model_fields


def test_circular_reference_and_caching(sample_repository):
    """Circular references resolve through the cache without infinite recursion."""
    repo, _ = sample_repository

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")
    terminal = line.Terminals[0]

    assert terminal.ConductingEquipment == line
    assert terminal.ConductingEquipment.load() is line
    assert terminal.ConductingEquipment.Terminals[0] is terminal


def test_lazy_list_slicing_and_calling(sample_repository):
    """LazyList supports slicing, explicit resolution and debug printing."""
    repo, _ = sample_repository

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")
    terminals = line.Terminals

    sliced = terminals[0:1]
    assert len(sliced) == 1
    assert sliced[0].name in {"Line1_T1", "Line1_T2"}

    resolved = terminals()
    assert isinstance(resolved, list)
    assert len(resolved) == 2

    debug_object(line)


def test_no_duplicate_reverse_keys_in_model_dump(sample_repository):
    """Reverse relationships appear once, under their canonical plural name."""
    repo, _ = sample_repository

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")
    dump = line.model_dump()

    assert "Terminals" in dump
    assert "Terminal" not in dump

    # Attribute access still works for both spellings.
    assert line.Terminals is not None
    assert line.Terminal is not None


def test_rdflib_split_xml_files_merge_same_fragment_resources(tmp_path):
    """RDF/XML files split by profile still resolve the same CIM fragment."""
    rdf = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
    eq_file = tmp_path / "grid_EQ.xml"
    gl_file = tmp_path / "grid_GL.xml"

    eq_file.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{rdf}" xmlns:cim="{CIM}">
    <cim:ACLineSegment rdf:ID="_line1">
        <cim:IdentifiedObject.mRID>LINE-1</cim:IdentifiedObject.mRID>
        <cim:IdentifiedObject.name>Line in EQ</cim:IdentifiedObject.name>
    </cim:ACLineSegment>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    gl_file.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{rdf}" xmlns:cim="{CIM}">
    <cim:ACLineSegment rdf:about="#_line1">
        <cim:PowerSystemResource.Location rdf:resource="#_loc1" />
    </cim:ACLineSegment>
    <cim:Location rdf:ID="_loc1">
        <cim:IdentifiedObject.name>Location in GL</cim:IdentifiedObject.name>
    </cim:Location>
</rdf:RDF>
""",
        encoding="utf-8",
    )

    graph = graph_from_cimxml_files([str(eq_file), str(gl_file)])
    repo = CIMRepository(RecordingRDFStore(graph))

    line = repo.from_mRID("LINE-1")

    assert line.name == "Line in EQ"
    assert isinstance(line.Location, LazyObject)
    assert line.Location.name == "Location in GL"


def _reasoner_inheritance_graph() -> Graph:
    """A CIM hierarchy as a GraphDB reasoner would materialize it."""
    graph = Graph()
    add_subclass_chain(
        graph,
        [
            f"{CIM}ACLineSegment",
            f"{CIM}Conductor",
            f"{CIM}ConductingEquipment",
            f"{CIM}Equipment",
            f"{CIM}PowerSystemResource",
            f"{CIM}IdentifiedObject",
        ],
    )
    return graph


def test_rdf_type_resolves_to_leaf_class_despite_materialized_ancestors():
    """Reasoner-materialized ancestor rdf:type triples must not beat the leaf class.

    Row order is not guaranteed by SPARQL, so the resolution has to compare the
    candidates against the inheritance chain rather than trust the first one.
    """
    uri = "http://grid/Line_1"
    graph = _reasoner_inheritance_graph()
    for rdf_type in (
        f"{CIM}ConductingEquipment",
        f"{CIM}ACLineSegment",
        f"{CIM}Equipment",
    ):
        graph.add((URIRef(uri), URIRef(RDF_TYPE), URIRef(rdf_type)))
    graph.add((URIRef(uri), URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("LINE-1")))

    repo = CIMRepository(RecordingRDFStore(graph))

    assert repo.from_mRID("LINE-1").__class__.__name__ == "ACLineSegment"


def test_debug_object_shows_field_provenance(capsys):
    """debug_object labels each field ONTOLOGY, DISCOVERED, TRAVERSAL or UNKNOWN."""
    graph = graph_from_triples(
        [
            ("http://grid/Line_1", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/Line_1", f"{CIM}IdentifiedObject.mRID", "LINE-1"),
            ("http://grid/Line_1", f"{CIM}IdentifiedObject.name", "Line 1"),
            # Not declared by the ontology below, so it must read as DISCOVERED.
            ("http://grid/Line_1", f"{CIM}Conductor.r", "0.052"),
        ]
    )
    add_subclass_chain(graph, [f"{CIM}ACLineSegment", f"{CIM}IdentifiedObject"])
    add_property(
        graph, f"{CIM}IdentifiedObject.name", f"{CIM}IdentifiedObject", XSD_STRING
    )
    add_property(
        graph, f"{CIM}IdentifiedObject.mRID", f"{CIM}IdentifiedObject", XSD_STRING
    )

    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)

    debug_object(repo.from_mRID("LINE-1"))

    output = capsys.readouterr().out
    assert "ONTOLOGY" in output
    assert "DISCOVERED" in output


def test_reverse_traversal_field_no_warning_and_labeled_traversal(capsys):
    """Reverse-traversal fields are labeled TRAVERSAL and never warn as discovered."""
    pt_uri = "http://grid/PT_1"
    end_uri = "http://grid/PTEnd_1"

    graph = graph_from_triples(
        [
            (pt_uri, RDF_TYPE, f"{CIM}PowerTransformer"),
            (pt_uri, f"{CIM}IdentifiedObject.mRID", "PT-1"),
            # A genuinely undeclared literal field: no ontology domain/range for it.
            (pt_uri, f"{CIM}UndeclaredLiteral.foo", "3"),
            (end_uri, RDF_TYPE, f"{CIM}PowerTransformerEnd"),
            (end_uri, f"{CIM}IdentifiedObject.mRID", "PTEND-1"),
            # Reverse link: its domain is PowerTransformerEnd, not PowerTransformer.
            (end_uri, f"{CIM}PowerTransformerEnd.PowerTransformer", pt_uri),
        ]
    )
    add_property(
        graph, f"{CIM}IdentifiedObject.mRID", f"{CIM}IdentifiedObject", XSD_STRING
    )

    messages: list[str] = []
    sink_id = logger.add(
        lambda msg: messages.append(msg.record["message"]), level="WARNING"
    )
    try:
        repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)
        debug_object(repo.from_mRID("PT-1"))
    finally:
        logger.remove(sink_id)

    output = capsys.readouterr().out
    assert "PowerTransformerEnds" in output
    assert "TRAVERSAL" in output
    # The reverse-traversal field must not have triggered a discovery warning.
    assert not any("PowerTransformerEnds" in message for message in messages)
    # A genuinely undeclared literal field must still warn and show as DISCOVERED.
    assert any("foo" in message for message in messages)
    assert "DISCOVERED" in output
