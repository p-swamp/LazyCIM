"""Builders for the in-memory CIM graphs the test suite runs against.

Every builder returns a plain :class:`rdflib.Graph`, so tests exercise a real
SPARQL engine rather than a hand-written emulator of one.
"""

from __future__ import annotations

from itertools import pairwise
from typing import Any

from rdflib import Graph, Literal, URIRef

CIM = "http://iec.ch/TC57/CIM100#"
RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
RDFS_SUBCLASS_OF = "http://www.w3.org/2000/01/rdf-schema#subClassOf"
RDFS_DOMAIN = "http://www.w3.org/2000/01/rdf-schema#domain"
RDFS_RANGE = "http://www.w3.org/2000/01/rdf-schema#range"

XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"
XSD_BOOLEAN = "http://www.w3.org/2001/XMLSchema#boolean"
XSD_FLOAT = "http://www.w3.org/2001/XMLSchema#float"
XSD_INTEGER = "http://www.w3.org/2001/XMLSchema#integer"

# Instance URIs shared by the topology fixtures.
TOPOLOGY_URI = "http://grid/topology"
ARENDAL_URI = "http://grid/cn-arendal"
OSLO_URI = "http://grid/cn-oslo"
KRISTIANSAND_URI = "http://grid/cn-kristiansand"
TERMINAL_A1_URI = "http://grid/terminal-a1"
TERMINAL_A2_URI = "http://grid/terminal-a2"
TERMINAL_O1_URI = "http://grid/terminal-o1"
LINE_URI = "http://grid/line-1"
BASE_VOLTAGE_URI = "http://grid/base-voltage-300"


def to_term(value: Any):
    """Convert a Python value into the rdflib term the CIM graphs use for it.

    Strings carrying a URI scheme become :class:`~rdflib.URIRef`; everything else
    becomes a :class:`~rdflib.Literal`. This mirrors how the repository decides
    whether a value is a reference (``CIMRepository._looks_like_uri``).
    """
    if isinstance(value, (URIRef, Literal)):
        return value
    if isinstance(value, str) and value.startswith(("http://", "https://", "urn:")):
        return URIRef(value)
    return Literal(value)


def graph_from_triples(triples: list[tuple[str, str, Any]]) -> Graph:
    """Build a graph from ``(subject, predicate, object)`` string tuples."""
    graph = Graph()
    for subject, predicate, obj in triples:
        graph.add((URIRef(subject), URIRef(predicate), to_term(obj)))
    return graph


def graph_from_cimxml_files(
    files: list[str],
    *,
    public_id: str = "urn:cim",
    format: str | None = "xml",
) -> Graph:
    """Parse CIM/XML profile files into one graph under a shared base URI.

    CGMES splits a model across profile files that refer to each other with
    ``rdf:ID="_x"`` / ``rdf:about="#_x"``. Parsing each under the same
    ``public_id`` is what lets those fragments resolve to the same resource;
    the leftover relative references are rewritten to absolute URIs here.
    """
    graph = Graph()
    for file in files:
        graph.parse(file, format=format, publicID=public_id)

    def absolute(term):
        if isinstance(term, URIRef) and str(term).startswith("#"):
            return URIRef(f"{public_id}{term}")
        return term

    replacements = [
        ((s, p, o), (absolute(s), absolute(p), absolute(o)))
        for s, p, o in graph
        if (absolute(s), absolute(p), absolute(o)) != (s, p, o)
    ]
    for old_triple, new_triple in replacements:
        graph.remove(old_triple)
        graph.add(new_triple)

    return graph


def add_subclass_chain(graph: Graph, chain: list[str]) -> None:
    """Declare ``chain[i] rdfs:subClassOf chain[i + 1]`` for each consecutive pair."""
    subclass_of = URIRef(RDFS_SUBCLASS_OF)
    for child, parent in pairwise(chain):
        graph.add((URIRef(child), subclass_of, URIRef(parent)))


def add_property(
    graph: Graph, property_uri: str, domain: str, range_uri: str | None = None
) -> None:
    """Declare an ontology property with its ``rdfs:domain`` and optional range."""
    graph.add((URIRef(property_uri), URIRef(RDFS_DOMAIN), URIRef(domain)))
    if range_uri is not None:
        graph.add((URIRef(property_uri), URIRef(RDFS_RANGE), URIRef(range_uri)))


# ======================================================
# Sample line/terminal/location model
# ======================================================

#: Inheritance chain used by the sample and synthetic models.
ACLINESEGMENT_CHAIN = [
    f"{CIM}ACLineSegment",
    f"{CIM}Conductor",
    f"{CIM}ConductingEquipment",
    f"{CIM}Equipment",
    f"{CIM}PowerSystemResource",
    f"{CIM}IdentifiedObject",
]


def sample_cim_triples() -> list[tuple[str, str, Any]]:
    """An ACLineSegment with 2 Terminals, a Location and 2 PositionPoints."""
    return [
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


def sample_cim_graph() -> Graph:
    """The sample model as a graph, with no ontology declared."""
    return graph_from_triples(sample_cim_triples())


def add_sample_ontology(graph: Graph) -> None:
    """Declare the RDFS ontology covering :func:`sample_cim_triples`."""
    add_subclass_chain(graph, ACLINESEGMENT_CHAIN)
    add_property(graph, f"{CIM}Conductor.r", f"{CIM}Conductor", XSD_FLOAT)
    add_property(graph, f"{CIM}Conductor.x", f"{CIM}Conductor", XSD_FLOAT)
    add_property(
        graph, f"{CIM}IdentifiedObject.name", f"{CIM}IdentifiedObject", XSD_STRING
    )
    add_property(
        graph, f"{CIM}IdentifiedObject.mRID", f"{CIM}IdentifiedObject", XSD_STRING
    )


# ======================================================
# Topology model (filtering and dataframe tests)
# ======================================================


def topology_graph() -> Graph:
    """A TopologicalIsland with three ConnectivityNodes and their terminals."""
    graph = Graph()
    rdf_type = URIRef(RDF_TYPE)

    topology = URIRef(TOPOLOGY_URI)
    arendal = URIRef(ARENDAL_URI)
    oslo = URIRef(OSLO_URI)
    kristiansand = URIRef(KRISTIANSAND_URI)
    terminal_a1 = URIRef(TERMINAL_A1_URI)
    terminal_a2 = URIRef(TERMINAL_A2_URI)
    terminal_o1 = URIRef(TERMINAL_O1_URI)
    line = URIRef(LINE_URI)
    base_voltage = URIRef(BASE_VOLTAGE_URI)

    graph.add((topology, rdf_type, URIRef(f"{CIM}TopologicalIsland")))
    graph.add((topology, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("TOPO-1")))
    graph.add((topology, URIRef(f"{CIM}TopologicalIsland.ConnectivityNodes"), arendal))
    graph.add((topology, URIRef(f"{CIM}TopologicalIsland.ConnectivityNodes"), oslo))
    graph.add(
        (topology, URIRef(f"{CIM}TopologicalIsland.ConnectivityNodes"), kristiansand)
    )

    graph.add((arendal, rdf_type, URIRef(f"{CIM}ConnectivityNode")))
    graph.add((arendal, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("CN-ARENDAL")))
    graph.add(
        (arendal, URIRef(f"{CIM}IdentifiedObject.name"), Literal("ARENDAL CN 002"))
    )

    graph.add((oslo, rdf_type, URIRef(f"{CIM}ConnectivityNode")))
    graph.add((oslo, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("CN-OSLO")))
    graph.add((oslo, URIRef(f"{CIM}IdentifiedObject.name"), Literal("OSLO CN 001")))

    graph.add((kristiansand, rdf_type, URIRef(f"{CIM}ConnectivityNode")))
    graph.add(
        (
            kristiansand,
            URIRef(f"{CIM}IdentifiedObject.mRID"),
            Literal("CN-KRISTIANSAND"),
        )
    )
    graph.add(
        (
            kristiansand,
            URIRef(f"{CIM}IdentifiedObject.name"),
            Literal("KRISTIANSAND CN 003"),
        )
    )

    graph.add((line, rdf_type, URIRef(f"{CIM}ACLineSegment")))
    graph.add((line, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("LINE-1")))
    graph.add((line, URIRef(f"{CIM}IdentifiedObject.name"), Literal("ARENDAL LINE")))
    graph.add((line, URIRef(f"{CIM}ConductingEquipment.BaseVoltage"), base_voltage))

    graph.add((base_voltage, rdf_type, URIRef(f"{CIM}BaseVoltage")))
    graph.add((base_voltage, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("BV-300")))
    graph.add((base_voltage, URIRef(f"{CIM}BaseVoltage.nominalVoltage"), Literal(300)))

    for terminal, node, sequence_number, mrid in (
        (terminal_a1, arendal, 1, "TERM-A1"),
        (terminal_a2, arendal, 2, "TERM-A2"),
        (terminal_o1, oslo, 1, "TERM-O1"),
    ):
        graph.add((terminal, rdf_type, URIRef(f"{CIM}Terminal")))
        graph.add((terminal, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal(mrid)))
        graph.add((terminal, URIRef(f"{CIM}Terminal.ConnectivityNode"), node))
        graph.add((terminal, URIRef(f"{CIM}Terminal.ConductingEquipment"), line))
        graph.add(
            (
                terminal,
                URIRef(f"{CIM}ACDCTerminal.sequenceNumber"),
                Literal(sequence_number),
            )
        )

    graph.add((terminal_a1, URIRef(f"{CIM}ACDCTerminal.connected"), Literal("true")))
    graph.add((terminal_a2, URIRef(f"{CIM}ACDCTerminal.connected"), Literal("false")))
    graph.add((terminal_o1, URIRef(f"{CIM}ACDCTerminal.connected"), Literal("false")))

    return graph


# ======================================================
# Write model (creation, modification and commit tests)
# ======================================================


BREAKER_URI = "http://grid/breaker-1"
CN_URI = "http://grid/cn-1"


def write_ontology_graph() -> Graph:
    """A minimal CIM-like ontology for the creation and modification tests.

    Declares IdentifiedObject / Measurement / Analog / ConnectivityNode /
    Breaker / ACDCTerminal / Terminal. The ontology is what makes strict
    ontology-field validation and relationship resolution testable, so these
    tests need it declared rather than discovered.
    """
    graph = Graph()

    add_subclass_chain(graph, [f"{CIM}Analog", f"{CIM}Measurement"])
    add_subclass_chain(graph, [f"{CIM}Measurement", f"{CIM}IdentifiedObject"])
    add_subclass_chain(graph, [f"{CIM}ConnectivityNode", f"{CIM}IdentifiedObject"])
    add_subclass_chain(graph, [f"{CIM}Breaker", f"{CIM}IdentifiedObject"])
    add_subclass_chain(graph, [f"{CIM}ACDCTerminal", f"{CIM}IdentifiedObject"])
    add_subclass_chain(graph, [f"{CIM}Terminal", f"{CIM}ACDCTerminal"])

    add_property(
        graph, f"{CIM}IdentifiedObject.name", f"{CIM}IdentifiedObject", XSD_STRING
    )
    add_property(graph, f"{CIM}Analog.unitSymbol", f"{CIM}Analog", XSD_STRING)
    add_property(
        graph,
        f"{CIM}Measurement.PowerSystemResource",
        f"{CIM}Measurement",
        f"{CIM}ConnectivityNode",
    )
    # Real CGMES declares this range over the ancestor ACDCTerminal, not Terminal
    # itself, so `_range_matches` has to walk the inheritance chain to resolve it.
    add_property(
        graph, f"{CIM}Measurement.Terminal", f"{CIM}Measurement", f"{CIM}ACDCTerminal"
    )
    add_property(graph, f"{CIM}Breaker.open", f"{CIM}Breaker", XSD_BOOLEAN)

    # A to-many association with both ends declared, as real CGMES does. The
    # owning side resolves to an empty collection when unset, which is what
    # makes it a trap for any code that writes "every non-None ontology field".
    add_property(
        graph,
        f"{CIM}ConnectivityNode.Terminals",
        f"{CIM}ConnectivityNode",
        f"{CIM}Terminal",
    )
    add_property(
        graph,
        f"{CIM}Terminal.ConnectivityNode",
        f"{CIM}Terminal",
        f"{CIM}ConnectivityNode",
    )

    return graph


def add_write_instances(graph: Graph) -> None:
    """Add the Breaker and ConnectivityNode instances the write tests start from."""
    rdf_type = URIRef(RDF_TYPE)
    breaker = URIRef(BREAKER_URI)
    node = URIRef(CN_URI)

    graph.add((breaker, rdf_type, URIRef(f"{CIM}Breaker")))
    graph.add((breaker, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("BRK-1")))
    graph.add((breaker, URIRef(f"{CIM}IdentifiedObject.name"), Literal("Breaker 1")))
    graph.add((breaker, URIRef(f"{CIM}Breaker.open"), Literal(True)))

    graph.add((node, rdf_type, URIRef(f"{CIM}ConnectivityNode")))
    graph.add((node, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("CN-1")))
    graph.add((node, URIRef(f"{CIM}IdentifiedObject.name"), Literal("CN 1")))


# ======================================================
# Synthetic model (query-count and scaling tests)
# ======================================================


def synthetic_cim_graph(n_lines: int, *, with_ontology: bool = True) -> Graph:
    """Generate a CIM-shaped model of ``n_lines`` ACLineSegments.

    Each line carries two Terminals, each terminal a ConnectivityNode, and each
    line a Location with two PositionPoints. The shape is fixed and only the
    count varies, so a query-count assertion can be made at two sizes and
    compared: a cost that is flat in ``n_lines`` is the property Part B targets.
    """
    graph = Graph()
    rdf_type = URIRef(RDF_TYPE)

    if with_ontology:
        add_sample_ontology(graph)
        add_subclass_chain(graph, [f"{CIM}Terminal", f"{CIM}IdentifiedObject"])
        add_subclass_chain(graph, [f"{CIM}ConnectivityNode", f"{CIM}IdentifiedObject"])
        add_subclass_chain(graph, [f"{CIM}Location", f"{CIM}IdentifiedObject"])
        add_property(
            graph,
            f"{CIM}Terminal.ConductingEquipment",
            f"{CIM}Terminal",
            f"{CIM}ConductingEquipment",
        )
        add_property(
            graph,
            f"{CIM}Terminal.ConnectivityNode",
            f"{CIM}Terminal",
            f"{CIM}ConnectivityNode",
        )
        add_property(graph, f"{CIM}Conductor.length", f"{CIM}Conductor", XSD_FLOAT)
        add_property(
            graph,
            f"{CIM}PowerSystemResource.Location",
            f"{CIM}PowerSystemResource",
            f"{CIM}Location",
        )
        add_property(
            graph,
            f"{CIM}PositionPoint.Location",
            f"{CIM}PositionPoint",
            f"{CIM}Location",
        )
        add_property(
            graph, f"{CIM}PositionPoint.xPosition", f"{CIM}PositionPoint", XSD_FLOAT
        )
        add_property(
            graph, f"{CIM}PositionPoint.yPosition", f"{CIM}PositionPoint", XSD_FLOAT
        )
        add_property(
            graph,
            f"{CIM}PositionPoint.sequenceNumber",
            f"{CIM}PositionPoint",
            XSD_INTEGER,
        )

    mrid = URIRef(f"{CIM}IdentifiedObject.mRID")
    name = URIRef(f"{CIM}IdentifiedObject.name")

    for index in range(n_lines):
        line = URIRef(f"http://grid/line-{index}")
        location = URIRef(f"http://grid/loc-{index}")

        graph.add((line, rdf_type, URIRef(f"{CIM}ACLineSegment")))
        graph.add((line, mrid, Literal(f"LINE-{index}")))
        graph.add((line, name, Literal(f"LINE {index}")))
        graph.add((line, URIRef(f"{CIM}Conductor.length"), Literal(str(10.0 + index))))
        graph.add((line, URIRef(f"{CIM}PowerSystemResource.Location"), location))

        graph.add((location, rdf_type, URIRef(f"{CIM}Location")))
        graph.add((location, mrid, Literal(f"LOC-{index}")))

        for point_index in range(2):
            point = URIRef(f"http://grid/point-{index}-{point_index}")
            graph.add((point, rdf_type, URIRef(f"{CIM}PositionPoint")))
            graph.add((point, URIRef(f"{CIM}PositionPoint.Location"), location))
            graph.add(
                (
                    point,
                    URIRef(f"{CIM}PositionPoint.xPosition"),
                    Literal(str(10.0 + index + point_index)),
                )
            )
            graph.add(
                (
                    point,
                    URIRef(f"{CIM}PositionPoint.yPosition"),
                    Literal(str(60.0 + index + point_index)),
                )
            )
            graph.add(
                (
                    point,
                    URIRef(f"{CIM}PositionPoint.sequenceNumber"),
                    Literal(str(point_index + 1)),
                )
            )

        for terminal_index in range(2):
            terminal = URIRef(f"http://grid/terminal-{index}-{terminal_index}")
            node = URIRef(f"http://grid/cn-{index}-{terminal_index}")

            graph.add((terminal, rdf_type, URIRef(f"{CIM}Terminal")))
            graph.add((terminal, mrid, Literal(f"TERM-{index}-{terminal_index}")))
            graph.add((terminal, name, Literal(f"TERM {index} {terminal_index}")))
            graph.add((terminal, URIRef(f"{CIM}Terminal.ConductingEquipment"), line))
            graph.add((terminal, URIRef(f"{CIM}Terminal.ConnectivityNode"), node))

            graph.add((node, rdf_type, URIRef(f"{CIM}ConnectivityNode")))
            graph.add((node, mrid, Literal(f"CN-{index}-{terminal_index}")))
            graph.add((node, name, Literal(f"NODE {index} {terminal_index}")))

    return graph
