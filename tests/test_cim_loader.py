"""Unit tests for Dynamic CIM Loader."""

from typing import Any

import pytest
from loguru import logger
from pydantic import ValidationError
from rdflib import BNode, Graph, Literal, URIRef

from lazycim.cim_loader import (
    CIMRepository,
    DynamicCIMObject,
    DynamicModelFactory,
    LazyList,
    LazyObject,
    debug_object,
)


class MockCIMDB:
    """Mock triplestore responding to SPARQL queries with in-memory graph triples."""

    def __init__(
        self,
        triples: list[tuple[str, str, Any]],
        ontology: list[tuple[str, str, str]] | None = None,
    ):
        self.triples = triples
        self.ontology = ontology or []
        self.query_log: list[str] = []

    def execute(self, sparql: str) -> dict[str, Any]:
        self.query_log.append(sparql)
        normalized = " ".join(sparql.split())

        # 1. Lookup by mRID: SELECT ?s WHERE { ?s ?p "..." . } LIMIT 1
        if "LIMIT 1" in normalized and "SELECT ?s" in normalized:
            for s, p, o in self.triples:
                if f'"{o}"' in sparql:
                    return {"results": {"bindings": [{"s": {"value": s}}]}}
            return {"results": {"bindings": []}}

        # 2. Get rdf:type: SELECT ?type WHERE { <uri> ... ?type . }
        if "SELECT ?type" in normalized:
            bindings = [
                {"type": {"value": o}}
                for s, p, o in self.triples
                if p == "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
                and f"<{s}>" in sparql
            ]
            return {"results": {"bindings": bindings}}

        # 3. Schema domain/range query: SELECT ?property ?range
        if "SELECT ?property ?range" in normalized:
            bindings = []
            for prop, domain, rng in self.ontology:
                if f"<{domain}>" in sparql:
                    row = {"property": {"value": prop}}
                    if rng:
                        row["range"] = {"value": rng}
                    bindings.append(row)
            return {"results": {"bindings": bindings}}

        # 4. Inheritance subClassOf: SELECT ?parent
        if "SELECT ?parent" in normalized:
            bindings = []
            for s, p, o in self.ontology:
                if (
                    p == "http://www.w3.org/2000/01/rdf-schema#subClassOf"
                    and f"<{s}>" in sparql
                ):
                    bindings.append({"parent": {"value": o}})
            return {"results": {"bindings": bindings}}

        # 5. Forward instance query: SELECT ?p ?o WHERE { <uri> ?p ?o . }
        if "SELECT ?p ?o" in normalized:
            bindings = []
            for s, p, o in self.triples:
                if f"<{s}>" in sparql:
                    bindings.append({"p": {"value": p}, "o": {"value": str(o)}})
            return {"results": {"bindings": bindings}}

        # 6. Reverse instance query: SELECT ?s ?p ?type WHERE { ?s ?p <uri> . ... }
        if "SELECT ?s ?p" in normalized:
            bindings = []
            for s, p, o in self.triples:
                if f"<{o}>" in sparql:
                    row = {"s": {"value": s}, "p": {"value": p}}
                    s_types = [
                        t_o
                        for t_s, t_p, t_o in self.triples
                        if t_s == s
                        and t_p == "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
                    ]
                    if s_types:
                        row["type"] = {"value": s_types[0]}
                    bindings.append(row)
            return {"results": {"bindings": bindings}}

        return {"results": {"bindings": []}}


class RDFStore:
    """Minimal rdflib-backed SPARQL store using one base URI across split files."""

    def __init__(
        self,
        files: list[str],
        format: str | None = None,
        public_id: str = "urn:cim",
    ):
        self.graph = Graph()
        self.public_id = public_id
        for file in files:
            self.graph.parse(file, format=format, publicID=public_id)
        self._normalise_relative_uris()

    def _normalise_relative_uris(self) -> None:
        replacements = []
        for subject, predicate, obj in self.graph:
            new_subject = self._absolute_uri(subject)
            new_predicate = self._absolute_uri(predicate)
            new_obj = self._absolute_uri(obj)
            if (new_subject, new_predicate, new_obj) != (subject, predicate, obj):
                replacements.append(
                    ((subject, predicate, obj), (new_subject, new_predicate, new_obj))
                )

        for old_triple, new_triple in replacements:
            self.graph.remove(old_triple)
            self.graph.add(new_triple)

    def _absolute_uri(self, term):
        if isinstance(term, URIRef) and str(term).startswith("#"):
            return URIRef(f"{self.public_id}{term}")
        return term

    def _convert_term(self, term):
        if isinstance(term, URIRef):
            return {"type": "uri", "value": str(term)}
        if isinstance(term, Literal):
            return {"type": "literal", "value": str(term)}
        if isinstance(term, BNode):
            return {"type": "bnode", "value": str(term)}
        return None

    def execute(self, query: str) -> dict[str, Any]:
        raw_result = self.graph.query(query)
        variables = [str(v) for v in raw_result.vars]
        bindings = []

        for row in raw_result:
            binding = {}
            for variable, value in zip(variables, row):
                if value is not None:
                    binding[variable] = self._convert_term(value)
            bindings.append(binding)

        return {"head": {"vars": variables}, "results": {"bindings": bindings}}


@pytest.fixture
def sample_cim_data():
    """Graph with an ACLineSegment, 2 Terminals, Location, and 2 PositionPoints."""
    RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
    CIM = "http://iec.ch/TC57/CIM100#"

    triples = [
        # Line
        ("http://grid/Line_1", RDF_TYPE, f"{CIM}ACLineSegment"),
        ("http://grid/Line_1", f"{CIM}IdentifiedObject.mRID", "LINE-NIDAROS-STJORDAL"),
        ("http://grid/Line_1", f"{CIM}IdentifiedObject.name", "LINE-NIDAROS-STJORDAL"),
        ("http://grid/Line_1", f"{CIM}Conductor.r", "0.052"),
        ("http://grid/Line_1", f"{CIM}Conductor.x", "0.145"),
        (
            "http://grid/Line_1",
            f"{CIM}PowerSystemResource.Location",
            "http://grid/Loc_1",
        ),
        # Location
        ("http://grid/Loc_1", RDF_TYPE, f"{CIM}Location"),
        ("http://grid/Loc_1", f"{CIM}IdentifiedObject.mRID", "LOC-1"),
        ("http://grid/Loc_1", f"{CIM}IdentifiedObject.name", "Line1_Location"),
        # Position points for Location
        ("http://grid/Point_1", RDF_TYPE, f"{CIM}PositionPoint"),
        ("http://grid/Point_1", f"{CIM}PositionPoint.Location", "http://grid/Loc_1"),
        ("http://grid/Point_1", f"{CIM}PositionPoint.xPosition", "10.45"),
        ("http://grid/Point_1", f"{CIM}PositionPoint.yPosition", "63.42"),
        ("http://grid/Point_1", f"{CIM}PositionPoint.sequenceNumber", "1"),
        ("http://grid/Point_2", RDF_TYPE, f"{CIM}PositionPoint"),
        ("http://grid/Point_2", f"{CIM}PositionPoint.Location", "http://grid/Loc_1"),
        ("http://grid/Point_2", f"{CIM}PositionPoint.xPosition", "10.89"),
        ("http://grid/Point_2", f"{CIM}PositionPoint.yPosition", "63.48"),
        ("http://grid/Point_2", f"{CIM}PositionPoint.sequenceNumber", "2"),
        # Terminals pointing to Line
        ("http://grid/Term_1", RDF_TYPE, f"{CIM}Terminal"),
        ("http://grid/Term_1", f"{CIM}IdentifiedObject.mRID", "TERM-1"),
        ("http://grid/Term_1", f"{CIM}IdentifiedObject.name", "Line1_T1"),
        (
            "http://grid/Term_1",
            f"{CIM}Terminal.ConductingEquipment",
            "http://grid/Line_1",
        ),
        ("http://grid/Term_1", f"{CIM}Terminal.ConnectivityNode", "http://grid/CN_1"),
        ("http://grid/Term_2", RDF_TYPE, f"{CIM}Terminal"),
        ("http://grid/Term_2", f"{CIM}IdentifiedObject.mRID", "TERM-2"),
        ("http://grid/Term_2", f"{CIM}IdentifiedObject.name", "Line1_T2"),
        (
            "http://grid/Term_2",
            f"{CIM}Terminal.ConductingEquipment",
            "http://grid/Line_1",
        ),
        ("http://grid/Term_2", f"{CIM}Terminal.ConnectivityNode", "http://grid/CN_2"),
        # ConnectivityNodes
        ("http://grid/CN_1", RDF_TYPE, f"{CIM}ConnectivityNode"),
        ("http://grid/CN_1", f"{CIM}IdentifiedObject.name", "NIDAROS_BUS"),
        ("http://grid/CN_2", RDF_TYPE, f"{CIM}ConnectivityNode"),
        ("http://grid/CN_2", f"{CIM}IdentifiedObject.name", "STJORDAL_BUS"),
    ]
    return triples


def test_missing_ontology_model_generation(sample_cim_data):
    """Test that when ontology is missing, models are dynamically generated from discovered attributes."""
    db = MockCIMDB(triples=sample_cim_data, ontology=[])  # Empty ontology
    repo = CIMRepository(db)

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")

    assert line is not None
    assert isinstance(line, DynamicCIMObject)
    assert line.__class__.__name__ == "ACLineSegment"
    assert line.mRID == "LINE-NIDAROS-STJORDAL"
    assert line.name == "LINE-NIDAROS-STJORDAL"
    assert line.r == 0.052
    assert line.x == 0.145


def test_lazy_loading_only_on_access(sample_cim_data):
    """Test that linked objects are only loaded when their attributes are accessed."""
    db = MockCIMDB(triples=sample_cim_data, ontology=[])
    repo = CIMRepository(db)

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")

    # Location should be a LazyObject and not loaded yet
    assert isinstance(line.Location, LazyObject)
    assert line.Location._cached is None

    queries_before = len(db.query_log)

    # Accessing an attribute on Location triggers its loading
    loc_name = line.Location.name
    assert loc_name == "Line1_Location"
    assert line.Location._cached is not None
    assert len(db.query_log) > queries_before


def test_reverse_relationships_terminals_and_positions(sample_cim_data):
    """Test that reverse relationships (Terminals of ACLineSegment, PositionPoints of Location) are resolved."""
    db = MockCIMDB(triples=sample_cim_data, ontology=[])
    repo = CIMRepository(db)

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")

    # line.Terminals should be a LazyList with 2 terminals
    assert isinstance(line.Terminals, LazyList)
    assert len(line.Terminals) == 2

    # Access first terminal
    t1 = line.Terminals[0]
    assert t1.name == "Line1_T1"
    assert t1.ConductingEquipment.name == "LINE-NIDAROS-STJORDAL"

    # Terminal.ConnectivityNode
    cn1 = t1.ConnectivityNode
    assert cn1.name == "NIDAROS_BUS"

    # Check Location PositionPoints
    loc = line.Location
    assert len(loc.PositionPoints) == 2
    pt1 = loc.PositionPoints[0]
    assert pt1.xPosition == 10.45 or pt1.x == 10.45
    assert pt1.yPosition == 63.42 or pt1.y == 63.42
    assert pt1.sequenceNumber == 1 or pt1.seq == 1


def test_case_insensitivity_and_aliases(sample_cim_data):
    """Test accessing attributes case-insensitively and via singular/plural aliases."""
    db = MockCIMDB(triples=sample_cim_data, ontology=[])
    repo = CIMRepository(db)

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")

    assert line.mrid == "LINE-NIDAROS-STJORDAL"
    assert line.location.name == "Line1_Location"
    assert len(line.Terminal) == 2
    assert line.Terminal[0].name == "Line1_T1"

    loc = line.Location
    pts = loc.points
    assert len(pts) == 2
    assert pts[0].x == 10.45
    assert pts[0].y == 63.42


def test_ontology_schema_discovery(sample_cim_data):
    """Test when RDFS ontology is present in the database."""
    CIM = "http://iec.ch/TC57/CIM100#"
    RDFS_SUBCLASS = "http://www.w3.org/2000/01/rdf-schema#subClassOf"
    XSD_FLOAT = "http://www.w3.org/2001/XMLSchema#float"
    XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"

    ontology = [
        (f"{CIM}ACLineSegment", RDFS_SUBCLASS, f"{CIM}Conductor"),
        (f"{CIM}Conductor", RDFS_SUBCLASS, f"{CIM}ConductingEquipment"),
        (f"{CIM}ConductingEquipment", RDFS_SUBCLASS, f"{CIM}Equipment"),
        (f"{CIM}Equipment", RDFS_SUBCLASS, f"{CIM}PowerSystemResource"),
        (f"{CIM}PowerSystemResource", RDFS_SUBCLASS, f"{CIM}IdentifiedObject"),
        (f"{CIM}Conductor.r", f"{CIM}Conductor", XSD_FLOAT),
        (f"{CIM}Conductor.x", f"{CIM}Conductor", XSD_FLOAT),
        (f"{CIM}IdentifiedObject.name", f"{CIM}IdentifiedObject", XSD_STRING),
        (f"{CIM}IdentifiedObject.mRID", f"{CIM}IdentifiedObject", XSD_STRING),
    ]

    db = MockCIMDB(triples=sample_cim_data, ontology=ontology)
    repo = CIMRepository(db)

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")
    assert line.name == "LINE-NIDAROS-STJORDAL"
    assert line.r == 0.052
    assert line.x == 0.145
    assert "r" in line.__class__.model_fields
    assert "name" in line.__class__.model_fields


def test_circular_reference_and_caching(sample_cim_data):
    """Test that circular references don't cause infinite loops and re-use cache."""
    db = MockCIMDB(triples=sample_cim_data, ontology=[])
    repo = CIMRepository(db)

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")
    t1 = line.Terminals[0]
    # t1.ConductingEquipment resolves to the identical cached line object
    assert t1.ConductingEquipment == line
    assert t1.ConductingEquipment.load() is line
    assert t1.ConductingEquipment.Terminals[0] is t1


def test_lazy_list_slicing_and_calling(sample_cim_data):
    """Test slicing, explicit calling, and debug representation on LazyList."""
    db = MockCIMDB(triples=sample_cim_data, ontology=[])
    repo = CIMRepository(db)

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")
    terminals = line.Terminals

    # Slice
    sliced = terminals[0:1]
    assert len(sliced) == 1
    assert sliced[0].name == "Line1_T1"

    # Call
    all_terminals = terminals()
    assert isinstance(all_terminals, list)
    assert len(all_terminals) == 2

    # Debug helper
    debug_object(line)


def test_no_duplicate_reverse_keys_in_model_dump(sample_cim_data):
    """Test that reverse relationships use only canonical plural names in model_dump without duplication."""
    db = MockCIMDB(triples=sample_cim_data, ontology=[])
    repo = CIMRepository(db)

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")
    dump = line.model_dump()

    # Should contain 'Terminals', but not duplicate 'Terminal' in dict keys
    assert "Terminals" in dump
    assert "Terminal" not in dump

    # But attribute access works for both
    assert line.Terminals is not None
    assert line.Terminal is not None


def test_rdflib_split_xml_files_merge_same_fragment_resources(tmp_path):
    """Test RDF/XML files split by profile can still resolve the same CIM fragment."""
    rdf = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
    cim = "http://iec.ch/TC57/CIM100#"
    eq_file = tmp_path / "grid_EQ.xml"
    gl_file = tmp_path / "grid_GL.xml"

    eq_file.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{rdf}" xmlns:cim="{cim}">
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
<rdf:RDF xmlns:rdf="{rdf}" xmlns:cim="{cim}">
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

    repo = CIMRepository(RDFStore([str(eq_file), str(gl_file)], format="xml"))
    line = repo.from_mRID("LINE-1")

    assert line.name == "Line in EQ"
    assert isinstance(line.Location, LazyObject)
    assert line.Location.name == "Location in GL"


def _reasoner_inheritance_ontology() -> list[tuple[str, str, str]]:
    """rdfs:subClassOf triples mimicking a GraphDB-reasoner-inferred CIM hierarchy."""
    CIM = "http://iec.ch/TC57/CIM100#"
    RDFS_SUBCLASS = "http://www.w3.org/2000/01/rdf-schema#subClassOf"
    return [
        (f"{CIM}ACLineSegment", RDFS_SUBCLASS, f"{CIM}Conductor"),
        (f"{CIM}Conductor", RDFS_SUBCLASS, f"{CIM}ConductingEquipment"),
        (f"{CIM}ConductingEquipment", RDFS_SUBCLASS, f"{CIM}Equipment"),
        (f"{CIM}Equipment", RDFS_SUBCLASS, f"{CIM}PowerSystemResource"),
        (f"{CIM}PowerSystemResource", RDFS_SUBCLASS, f"{CIM}IdentifiedObject"),
    ]


def test_rdf_type_resolves_to_leaf_class_when_ancestor_listed_first():
    """A reasoner-inferred ancestor rdf:type triple appearing before the leaf must not win."""
    RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
    CIM = "http://iec.ch/TC57/CIM100#"
    uri = "http://grid/Line_1"

    triples = [
        # Ancestor type listed first, mimicking nondeterministic reasoner ordering.
        (uri, RDF_TYPE, f"{CIM}ConductingEquipment"),
        (uri, RDF_TYPE, f"{CIM}ACLineSegment"),
        (uri, f"{CIM}IdentifiedObject.mRID", "LINE-1"),
    ]
    db = MockCIMDB(triples=triples, ontology=_reasoner_inheritance_ontology())
    repo = CIMRepository(db)

    line = repo.from_mRID("LINE-1")

    assert line.__class__.__name__ == "ACLineSegment"


def test_rdf_type_resolves_to_leaf_class_when_leaf_listed_first():
    """Leaf-class resolution must be independent of rdf:type row order."""
    RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
    CIM = "http://iec.ch/TC57/CIM100#"
    uri = "http://grid/Line_2"

    triples = [
        (uri, RDF_TYPE, f"{CIM}ACLineSegment"),
        (uri, RDF_TYPE, f"{CIM}ConductingEquipment"),
        (uri, f"{CIM}IdentifiedObject.mRID", "LINE-2"),
    ]
    db = MockCIMDB(triples=triples, ontology=_reasoner_inheritance_ontology())
    repo = CIMRepository(db)

    line = repo.from_mRID("LINE-2")

    assert line.__class__.__name__ == "ACLineSegment"


def test_discovered_field_widens_int_to_float():
    """A non-ontology field first seen as int must widen to float, not raise."""
    factory = DynamicModelFactory()
    factory.get_or_create("Meter", {"mRID": str, "level": int})

    model = factory.get_or_create("Meter", {"mRID": str, "level": float})
    obj = model.model_validate({"mRID": "M1", "level": 3.7})

    assert obj.level == 3.7


def test_ontology_field_never_widens():
    """An ontology-declared int field must never be widened to float."""
    factory = DynamicModelFactory()
    factory.get_or_create(
        "Meter",
        {"mRID": str, "count": int},
        ontology_field_names=frozenset({"mRID", "count"}),
    )

    model = factory.get_or_create(
        "Meter",
        {"mRID": str, "count": float},
        ontology_field_names=frozenset({"mRID", "count"}),
    )

    with pytest.raises(ValidationError):
        model.model_validate({"mRID": "M1", "count": 3.7})


def test_get_or_create_warns_on_new_discovered_fields():
    """A new non-ontology field introduced to a model must trigger a warning."""
    messages: list[str] = []
    sink_id = logger.add(
        lambda msg: messages.append(msg.record["message"]), level="WARNING"
    )
    try:
        factory = DynamicModelFactory()
        factory.get_or_create("Widget", {"mRID": str, "extra": int})
    finally:
        logger.remove(sink_id)

    assert any("Widget" in m and "extra" in m for m in messages)


def test_get_or_create_no_warning_for_ontology_only_fields():
    """Fields declared entirely by the ontology must never trigger a warning."""
    messages: list[str] = []
    sink_id = logger.add(
        lambda msg: messages.append(msg.record["message"]), level="WARNING"
    )
    try:
        factory = DynamicModelFactory()
        factory.get_or_create(
            "Widget",
            {"mRID": str, "count": int},
            ontology_field_names=frozenset({"mRID", "count"}),
        )
    finally:
        logger.remove(sink_id)

    assert not messages


def test_get_or_create_no_duplicate_warning_on_cache_hit():
    """Reloading a class with already-known fields must not re-warn."""
    factory = DynamicModelFactory()
    factory.get_or_create("Widget", {"mRID": str, "extra": int})

    messages: list[str] = []
    sink_id = logger.add(
        lambda msg: messages.append(msg.record["message"]), level="WARNING"
    )
    try:
        factory.get_or_create("Widget", {"mRID": str, "extra": int})
    finally:
        logger.remove(sink_id)

    assert not messages


def test_debug_object_shows_field_provenance(sample_cim_data, capsys):
    """debug_object must label each field as ONTOLOGY, DISCOVERED, or UNKNOWN."""
    CIM = "http://iec.ch/TC57/CIM100#"
    RDFS_SUBCLASS = "http://www.w3.org/2000/01/rdf-schema#subClassOf"
    XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"

    ontology = [
        (f"{CIM}IdentifiedObject.name", f"{CIM}IdentifiedObject", XSD_STRING),
        (f"{CIM}IdentifiedObject.mRID", f"{CIM}IdentifiedObject", XSD_STRING),
        (f"{CIM}ACLineSegment", RDFS_SUBCLASS, f"{CIM}IdentifiedObject"),
    ]
    db = MockCIMDB(triples=sample_cim_data, ontology=ontology)
    repo = CIMRepository(db, default_namespace=CIM)

    line = repo.from_mRID("LINE-NIDAROS-STJORDAL")
    debug_object(line)

    output = capsys.readouterr().out
    assert "ONTOLOGY" in output
    assert "DISCOVERED" in output


def test_reverse_traversal_field_no_warning_and_labeled_traversal(capsys):
    """Reverse-traversal relationship fields must not warn and must be labeled TRAVERSAL."""
    RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
    CIM = "http://iec.ch/TC57/CIM100#"
    XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"
    pt_uri = "http://grid/PT_1"
    end_uri = "http://grid/PTEnd_1"

    triples = [
        (pt_uri, RDF_TYPE, f"{CIM}PowerTransformer"),
        (pt_uri, f"{CIM}IdentifiedObject.mRID", "PT-1"),
        # Genuinely undeclared literal field, no ontology domain/range for it.
        (pt_uri, f"{CIM}UndeclaredLiteral.foo", "3"),
        (end_uri, RDF_TYPE, f"{CIM}PowerTransformerEnd"),
        (end_uri, f"{CIM}IdentifiedObject.mRID", "PTEND-1"),
        # Reverse link: domain is PowerTransformerEnd, not PowerTransformer.
        (end_uri, f"{CIM}PowerTransformerEnd.PowerTransformer", pt_uri),
    ]
    ontology = [
        (f"{CIM}IdentifiedObject.mRID", f"{CIM}IdentifiedObject", XSD_STRING),
    ]

    messages: list[str] = []
    sink_id = logger.add(
        lambda msg: messages.append(msg.record["message"]), level="WARNING"
    )
    try:
        db = MockCIMDB(triples=triples, ontology=ontology)
        repo = CIMRepository(db, default_namespace=CIM)
        transformer = repo.from_mRID("PT-1")
        debug_object(transformer)
    finally:
        logger.remove(sink_id)

    output = capsys.readouterr().out
    assert "PowerTransformerEnds" in output
    assert "TRAVERSAL" in output
    # The reverse-traversal field must not have triggered a discovery warning.
    assert not any("PowerTransformerEnds" in m for m in messages)
    # A genuinely undeclared literal field must still warn and still show DISCOVERED.
    assert any("foo" in m for m in messages)
    assert "DISCOVERED" in output
