"""Builders for the in-memory CIM graphs the test suite runs against.

Every builder returns a plain :class:`rdflib.Graph`, so tests exercise a real
SPARQL engine rather than a hand-written emulator of one.
"""

from __future__ import annotations

from collections.abc import Iterable
from itertools import pairwise
from pathlib import Path
from typing import Any

from rdflib import Dataset, Graph, Literal, URIRef

from lazycim._rdf import DEFAULT_PUBLIC_ID, parse_into
from lazycim._rdf import to_term as _to_term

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


#: Re-exported so fixtures keep one import site; the rule lives in the library
#: now, because the graphs built here have to be written exactly as the
#: repository will later read them back.
to_term = _to_term


def graph_from_triples(triples: list[tuple[str, str, Any]]) -> Graph:
    """Build a graph from ``(subject, predicate, object)`` string tuples."""
    graph = Graph()
    for subject, predicate, obj in triples:
        graph.add((URIRef(subject), URIRef(predicate), to_term(obj)))
    return graph


def graph_from_cimxml_files(
    files: list[str],
    *,
    public_id: str = DEFAULT_PUBLIC_ID,
    format: str | None = "xml",
) -> Graph:
    """Parse CIM/XML profile files into one graph under a shared base URI.

    A thin wrapper over the library's own loader, so the fixtures exercise the
    same parsing path that InMemoryGraphBackend gives users.
    """
    return parse_into(Graph(), files, format=format, public_id=public_id)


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


def vocabulary_dataset(instances: Graph, vocabulary_files: Iterable[Path]) -> Dataset:
    """Instance data in the default graph, each vocabulary in a named graph.

    This is the store layout that lets profile membership be read back over
    SPARQL: CGMES terms carry no ``rdfs:isDefinedBy``, so only the graph a term
    sits in says which vocabulary declared it. ``default_union`` makes plain
    patterns see everything, as a GraphDB repository does.
    """
    dataset = Dataset(default_union=True)
    for triple in instances:
        dataset.add(triple)
    for path in vocabulary_files:
        dataset.graph(URIRef(f"urn:vocabulary:{Path(path).stem}")).parse(
            path, format="xml"
        )
    return dataset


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
    # itself, so `Ontology.range_matches` has to walk the inheritance chain to resolve it.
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


# ======================================================
# Mini grid (drawing tests)
# ======================================================

MINI = "http://grid/mini/"


def mini_grid_graph(
    *,
    ontology: bool = False,
    locations: bool = False,
    diagrams: bool = False,
    results: bool = False,
    crs: str | None = None,
    planar: bool = False,
) -> Graph:
    """A small CGMES-shaped bus-branch model for the drawing tests.

    Three 400 kV substations joined in a ring by three lines, and a 132 kV
    voltage level behind a two-winding transformer in the third::

        S1: CN1a --BRK1-- CN1b          S2: CN2          S3: CN3 --T3-- CN4 (132 kV)
        L12: CN1a - CN2   L23: CN2 - CN3   L13: CN1b - CN3

    CN1a and CN1b share the topological node TN1, so the closed breaker between
    them disappears at the topological level. The breaker's terminals carry no
    ``Terminal.TopologicalNode``, as in Nordic44. A generator sits on CN1a, a
    shunt on CN2 and a load on CN4. A disconnector DIS2 is open between CN2 and a
    stub CN2x, so an open switch survives at both levels.

    With ``locations`` the substations and two of the lines carry a ``Location``
    with ``PositionPoint``s (longitude, latitude): S1, S2 and S3 near Oslo,
    Bergen and Trondheim, L12 with a bend between them, L23 straight, L13 none.
    Substations are linked from the ``Location`` (as in Nordic44), L12 from the
    line, so both directions of the association are exercised. ``crs`` gives
    every location a ``CoordinateSystem`` with that ``crsUrn``; ``planar`` puts
    the same places in metres (roughly UTM zone 33N) instead of degrees.

    With ``diagrams`` two CIM diagrams are added, y pointing down as in Nordic44:
    "Overview" places S1, S2 and S3 (and bends L12), "Station 1" places the
    connectivity nodes CN1a and CN1b, the first as a three-point busbar.

    With ``results`` the state variables of a solved case are added: SvVoltage on
    the four topological nodes (kV, degrees), SvPowerFlow on L12 (100 + j30 MVA
    into T1, towards TN2) and on L23 (-50 - j10 MVA at T1, i.e. flowing
    backwards, from TN3 to TN2), and two CurrentLimits (300 A and 450 A) on
    L12's first terminal. L13 and the transformer have no results.

    With ``ontology`` the class hierarchy is declared, and ``CustomBreaker`` -- a
    class no table knows -- is a subclass of ``ProtectedSwitch``.
    """
    graph = Graph()
    rdf_type = URIRef(RDF_TYPE)
    mrid = URIRef(f"{CIM}IdentifiedObject.mRID")
    name = URIRef(f"{CIM}IdentifiedObject.name")

    def add(uri_id: str, cls: str, label: str | None = None, **fields: Any) -> URIRef:
        subject = URIRef(f"{MINI}{uri_id}")
        graph.add((subject, rdf_type, URIRef(f"{CIM}{cls}")))
        graph.add((subject, mrid, Literal(uri_id)))
        graph.add((subject, name, Literal(label or uri_id)))
        for predicate, value in fields.items():
            target = (
                URIRef(f"{MINI}{value[1:]}")
                if isinstance(value, str) and value.startswith("@")
                else Literal(value)
            )
            graph.add((subject, URIRef(f"{CIM}{predicate.replace('__', '.')}"), target))
        return subject

    add("bv400", "BaseVoltage", BaseVoltage__nominalVoltage=400.0)
    add("bv132", "BaseVoltage", BaseVoltage__nominalVoltage=132.0)

    add("reg", "GeographicalRegion", "Region")
    add(
        "sgr",
        "SubGeographicalRegion",
        "Sub region",
        SubGeographicalRegion__Region="@reg",
    )

    for number, base in (("1", "bv400"), ("2", "bv400"), ("3", "bv400")):
        add(f"S{number}", "Substation", f"Station {number}", Substation__Region="@sgr")
        add(
            f"VL{number}",
            "VoltageLevel",
            f"VL {number}",
            VoltageLevel__Substation=f"@S{number}",
            VoltageLevel__BaseVoltage=f"@{base}",
        )
    add(
        "VL3b",
        "VoltageLevel",
        "VL 3 low",
        VoltageLevel__Substation="@S3",
        VoltageLevel__BaseVoltage="@bv132",
    )

    for tn, container, base in (
        ("TN1", "VL1", "bv400"),
        ("TN2", "VL2", "bv400"),
        ("TN3", "VL3", "bv400"),
        ("TN4", "VL3b", "bv132"),
    ):
        add(
            tn,
            "TopologicalNode",
            TopologicalNode__ConnectivityNodeContainer=f"@{container}",
            TopologicalNode__BaseVoltage=f"@{base}",
        )

    # The energised island: everything but the 132 kV bus behind the transformer.
    add("ISL", "TopologicalIsland", "Main island")
    for tn in ("TN1", "TN2", "TN3"):
        graph.add(
            (
                URIRef(f"{MINI}ISL"),
                URIRef(f"{CIM}TopologicalIsland.TopologicalNodes"),
                URIRef(f"{MINI}{tn}"),
            )
        )

    for cn, container, tn in (
        ("CN1a", "VL1", "TN1"),
        ("CN1b", "VL1", "TN1"),
        ("CN2", "VL2", "TN2"),
        ("CN2x", "VL2", "TN2"),
        ("CN3", "VL3", "TN3"),
        ("CN4", "VL3b", "TN4"),
    ):
        add(
            cn,
            "ConnectivityNode",
            ConnectivityNode__ConnectivityNodeContainer=f"@{container}",
            ConnectivityNode__TopologicalNode=f"@{tn}",
        )

    def terminals(equipment: str, *nodes: tuple[str, str | None]) -> None:
        for sequence, (cn, tn) in enumerate(nodes, start=1):
            fields: dict[str, Any] = {
                "Terminal__ConductingEquipment": f"@{equipment}",
                "Terminal__ConnectivityNode": f"@{cn}",
                "ACDCTerminal__sequenceNumber": sequence,
            }
            if tn:
                fields["Terminal__TopologicalNode"] = f"@{tn}"
            add(f"{equipment}.T{sequence}", "Terminal", **fields)

    for line, (a, b) in {
        "L12": (("CN1a", "TN1"), ("CN2", "TN2")),
        "L23": (("CN2", "TN2"), ("CN3", "TN3")),
        "L13": (("CN1b", "TN1"), ("CN3", "TN3")),
    }.items():
        add(
            line,
            "ACLineSegment",
            f"Line {line[1:]}",
            ConductingEquipment__BaseVoltage="@bv400",
            Equipment__EquipmentContainer="@VL1",
        )
        terminals(line, a, b)

    add("BRK1", "Breaker", "Breaker 1", Switch__open=False)
    terminals("BRK1", ("CN1a", None), ("CN1b", None))
    add("DIS2", "Disconnector", "Disconnector 2", Switch__open=True)
    terminals("DIS2", ("CN2", None), ("CN2x", None))

    add("T3", "PowerTransformer", "Transformer 3")
    terminals("T3", ("CN3", "TN3"), ("CN4", "TN4"))
    for sequence, base in ((1, "bv400"), (2, "bv132")):
        add(
            f"T3.E{sequence}",
            "PowerTransformerEnd",
            TransformerEnd__Terminal=f"@T3.T{sequence}",
            TransformerEnd__BaseVoltage=f"@{base}",
            PowerTransformerEnd__PowerTransformer="@T3",
            TransformerEnd__endNumber=sequence,
        )

    add("GEN1", "SynchronousMachine", "Generator 1", Equipment__inService=True)
    terminals("GEN1", ("CN1a", "TN1"))
    add("SH2", "LinearShuntCompensator", "Shunt 2")
    terminals("SH2", ("CN2", "TN2"))
    add("LD4", "ConformLoad", "Load 4", Equipment__inService=False)
    terminals("LD4", ("CN4", "TN4"))

    add("BAR1", "BusbarSection", "Busbar 1")
    terminals("BAR1", ("CN1a", "TN1"))

    if locations:
        points = {
            "S1": [(10.75, 59.91)],
            "S2": [(5.32, 60.39)],
            "S3": [(10.40, 63.43)],
            "L12": [(10.75, 59.91), (8.0, 60.8), (5.32, 60.39)],
            "L23": [(5.32, 60.39), (10.40, 63.43)],
        }
        if planar:  # the same places, roughly, in metres (UTM zone 33N)
            points = {
                "S1": [(597_000.0, 6_643_000.0)],
                "S2": [(297_000.0, 6_700_000.0)],
                "S3": [(569_000.0, 7_034_000.0)],
                "L12": [
                    (597_000.0, 6_643_000.0),
                    (440_000.0, 6_740_000.0),
                    (297_000.0, 6_700_000.0),
                ],
                "L23": [(297_000.0, 6_700_000.0), (569_000.0, 7_034_000.0)],
            }
        system = URIRef(f"{MINI}CRS")
        if crs is not None:
            graph.add((system, rdf_type, URIRef(f"{CIM}CoordinateSystem")))
            graph.add((system, mrid, Literal("CRS")))
            graph.add((system, URIRef(f"{CIM}CoordinateSystem.crsUrn"), Literal(crs)))
        for key, coordinates in points.items():
            location = URIRef(f"{MINI}LOC-{key}")
            graph.add((location, rdf_type, URIRef(f"{CIM}Location")))
            graph.add((location, mrid, Literal(f"LOC-{key}")))
            if crs is not None:
                graph.add((location, URIRef(f"{CIM}Location.CoordinateSystem"), system))
            if key.startswith("S"):
                graph.add(
                    (
                        location,
                        URIRef(f"{CIM}Location.PowerSystemResources"),
                        URIRef(f"{MINI}{key}"),
                    )
                )
            else:
                graph.add(
                    (
                        URIRef(f"{MINI}{key}"),
                        URIRef(f"{CIM}PowerSystemResource.Location"),
                        location,
                    )
                )
            for number, (x, y) in enumerate(coordinates, start=1):
                point = URIRef(f"{MINI}PT-{key}-{number}")
                graph.add((point, rdf_type, URIRef(f"{CIM}PositionPoint")))
                graph.add((point, URIRef(f"{CIM}PositionPoint.Location"), location))
                graph.add((point, URIRef(f"{CIM}PositionPoint.xPosition"), Literal(x)))
                graph.add((point, URIRef(f"{CIM}PositionPoint.yPosition"), Literal(y)))
                graph.add(
                    (
                        point,
                        URIRef(f"{CIM}PositionPoint.sequenceNumber"),
                        Literal(number),
                    )
                )

    if diagrams:
        orientation = URIRef(f"{CIM}Diagram.orientation")
        negative = URIRef(f"{CIM}OrientationKind.negative")
        for key, label in (("OVERVIEW", "Overview"), ("ST1", "Station 1")):
            diagram = add(f"DG-{key}", "Diagram", label)
            graph.add((diagram, orientation, negative))

        objects = {
            "OVERVIEW": {
                "S1": [(100.0, 100.0)],
                "S2": [(0.0, 120.0)],
                "S3": [(60.0, 0.0)],
                "L12": [(100.0, 100.0), (50.0, 90.0), (0.0, 120.0)],
            },
            "ST1": {
                "CN1a": [(0.0, 0.0), (5.0, 0.0), (10.0, 0.0)],
                "CN1b": [(20.0, 10.0)],
            },
        }
        for diagram_key, members in objects.items():
            for target, coordinates in members.items():
                object_id = f"DO-{diagram_key}-{target}"
                add(
                    object_id,
                    "DiagramObject",
                    DiagramObject__Diagram=f"@DG-{diagram_key}",
                    DiagramObject__IdentifiedObject=f"@{target}",
                )
                for number, (x, y) in enumerate(coordinates, start=1):
                    point = add(
                        f"DOP-{diagram_key}-{target}-{number}",
                        "DiagramObjectPoint",
                        DiagramObjectPoint__DiagramObject=f"@{object_id}",
                        DiagramObjectPoint__xPosition=x,
                        DiagramObjectPoint__yPosition=y,
                        DiagramObjectPoint__sequenceNumber=number,
                    )
                    del point

    if results:
        for tn, volts, angle in (
            ("TN1", 404.0, 0.0),
            ("TN2", 398.5, -2.5),
            ("TN3", 401.2, -4.0),
            ("TN4", 131.0, -6.0),
        ):
            add(
                f"SVV-{tn}",
                "SvVoltage",
                SvVoltage__TopologicalNode=f"@{tn}",
                SvVoltage__v=volts,
                SvVoltage__angle=angle,
            )
        for terminal, p, q in (
            ("L12.T1", 100.0, 30.0),
            ("L12.T2", -99.0, -28.0),
            ("L23.T1", -50.0, -10.0),
            ("L23.T2", 50.5, 9.0),
        ):
            add(
                f"SVP-{terminal}",
                "SvPowerFlow",
                SvPowerFlow__Terminal=f"@{terminal}",
                SvPowerFlow__p=p,
                SvPowerFlow__q=q,
            )
        add("OLS-L12", "OperationalLimitSet", OperationalLimitSet__Terminal="@L12.T1")
        for label, amps in (("A", 300.0), ("B", 450.0)):
            add(
                f"CL-L12-{label}",
                "CurrentLimit",
                OperationalLimit__OperationalLimitSet="@OLS-L12",
                CurrentLimit__value=amps,
            )

    if ontology:
        for child, parent in (
            ("ACLineSegment", "Conductor"),
            ("Conductor", "ConductingEquipment"),
            ("Breaker", "ProtectedSwitch"),
            ("CustomBreaker", "ProtectedSwitch"),
            ("ProtectedSwitch", "Switch"),
            ("Disconnector", "Switch"),
            ("Switch", "ConductingEquipment"),
            ("ConformLoad", "EnergyConsumer"),
            ("EnergyConsumer", "ConductingEquipment"),
        ):
            graph.add(
                (
                    URIRef(f"{CIM}{child}"),
                    URIRef(RDFS_SUBCLASS_OF),
                    URIRef(f"{CIM}{parent}"),
                )
            )
        add("CB9", "CustomBreaker", "Custom breaker 9", Switch__open=False)
        terminals("CB9", ("CN3", "TN3"), ("CN4", "TN4"))
        add("MYS", "MysteryDevice", "Mystery")
        terminals("MYS", ("CN3", "TN3"))

    return graph
