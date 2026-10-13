"""A synthetic model that mixes namespaces the way real CGMES 3.0 and NC data do.

CGMES 3.0 states a model in ``cim:`` and its European extension in ``eu:``;
Network Code files add ``nc:`` and the CIM18 ``cu:`` namespace. The fixtures
elsewhere are single-namespace, so they cannot show what happens when two
namespaces name the same class or field. This graph can, and the baseline tests
in ``tests/unit/test_namespace_baseline.py`` pin it.

Namespaces
----------
``CIM``      CIM100, the default namespace of the CGMES 3.0 profiles.
``EU``       CIM100-European, where the RDFS declares the European extension.
``EU_DATA``  CIM100-EuropeanExtension/1/0, where Nordic44 *data* states it. It
             names the same things as ``EU`` under a different IRI.
``NC``       The Network Code classes (``nc:Contingency``).
``CU``       The CIM18 namespace the Network Code files state ``cim:`` as.
``CIMS``     The CIM schema extensions (``cims:dataType``).

The two ``Equipment`` classes, ``cim:Equipment`` and ``cu:Equipment``, are the
deliberate local-name clash.
"""

from __future__ import annotations

from rdflib import Graph, Literal, URIRef
from rdflib.namespace import XSD

from lazycim.constants import CIMS_STEREOTYPE, UML_ENUMERATION

from .graphs import (
    RDF_TYPE,
    XSD_BOOLEAN,
    XSD_STRING,
    add_property,
    add_subclass_chain,
)

CIM = "http://iec.ch/TC57/CIM100#"
EU = "http://iec.ch/TC57/CIM100-European#"
EU_DATA = "http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#"
NC = "https://cim4.eu/ns/nc#"
CU = "https://cim.ucaiug.io/ns#"
CIMS = "http://iec.ch/TC57/1999/rdf-schema-extensions-19990926#"

LINE = "http://grid/Line_1"
LINE_2 = "http://grid/Line_2"
LOCATION = "http://grid/Location_1"
EQUIPMENT = "http://grid/Equipment_1"
TERMINAL = "http://grid/Term_1"
ACDC_TERMINAL = "http://grid/ACDCTerm_1"
NODE = "http://grid/CN_1"
BOUNDARY_POINT = "http://grid/BP_1"
LIMIT_TYPE = "http://grid/OLT_1"
CONTINGENCY = "http://grid/Contingency_1"
CONTINGENCY_EQUIPMENT = "http://grid/CE_1"
CU_EQUIPMENT = "http://grid/CuEquipment_1"
URL = "https://example.org/spec/line-1"


def _add(graph: Graph, subject: str, predicate: str, obj: Literal | URIRef) -> None:
    graph.add((URIRef(subject), URIRef(predicate), obj))


def _is_a(graph: Graph, subject: str, cls: str) -> None:
    graph.add((URIRef(subject), URIRef(RDF_TYPE), URIRef(cls)))


def add_multi_namespace_schema(graph: Graph) -> None:
    """Declare the classes and properties, each in the namespace it lives in."""
    # CIM100: the equipment chain, and Terminal under ACDCTerminal.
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
    add_subclass_chain(graph, [f"{CIM}Terminal", f"{CIM}ACDCTerminal"])
    add_subclass_chain(graph, [f"{CIM}ACDCTerminal", f"{CIM}IdentifiedObject"])
    add_subclass_chain(graph, [f"{CIM}ConnectivityNode", f"{CIM}IdentifiedObject"])
    add_subclass_chain(graph, [f"{CIM}Location", f"{CIM}IdentifiedObject"])
    # The European extension: classes of its own beneath CIM100 classes.
    add_subclass_chain(graph, [f"{EU}BoundaryPoint", f"{CIM}PowerSystemResource"])
    add_subclass_chain(graph, [f"{EU}OperationalLimitType", f"{CIM}IdentifiedObject"])
    # Network Code: nc: and cu: classes beneath cu:IdentifiedObject, with a
    # cu:Equipment that shares its local name with cim:Equipment.
    add_subclass_chain(graph, [f"{NC}Contingency", f"{CU}IdentifiedObject"])
    add_subclass_chain(graph, [f"{CU}Equipment", f"{CU}IdentifiedObject"])
    add_subclass_chain(graph, [f"{CU}ContingencyElement", f"{CU}IdentifiedObject"])
    add_subclass_chain(graph, [f"{CU}ContingencyEquipment", f"{CU}ContingencyElement"])

    for namespace in (CIM, CU):
        for attribute in ("mRID", "name"):
            add_property(
                graph,
                f"{namespace}IdentifiedObject.{attribute}",
                f"{namespace}IdentifiedObject",
                XSD_STRING,
            )
    add_property(
        graph,
        f"{CIM}IdentifiedObject.description",
        f"{CIM}IdentifiedObject",
        XSD_STRING,
    )
    # The same short name declared twice, in two namespaces: a duplicate.
    add_property(
        graph, f"{CIM}IdentifiedObject.shortName", f"{CIM}IdentifiedObject", XSD_STRING
    )
    add_property(
        graph, f"{EU}IdentifiedObject.shortName", f"{CIM}IdentifiedObject", XSD_STRING
    )
    # A collision: Terminal.name beside IdentifiedObject.name.
    add_property(graph, f"{CIM}Terminal.name", f"{CIM}Terminal", XSD_STRING)
    # cims:dataType attributes: a unit-carrying value with no rdfs:range.
    for attribute in ("r", "x"):
        add_property(graph, f"{CIM}Conductor.{attribute}", f"{CIM}Conductor")
        graph.add(
            (
                URIRef(f"{CIM}Conductor.{attribute}"),
                URIRef(f"{CIMS}dataType"),
                URIRef(f"{CIM}Resistance"),
            )
        )
    add_property(graph, f"{CIM}Breaker.open", f"{CIM}Breaker", XSD_BOOLEAN)

    add_property(
        graph,
        f"{CIM}Terminal.ConductingEquipment",
        f"{CIM}Terminal",
        f"{CIM}ConductingEquipment",
    )
    # Synthetic: an ACDCTerminal that links to equipment, so a collection
    # matched by local name ("Terminal") finds it too.
    add_property(
        graph,
        f"{CIM}ACDCTerminal.ConductingEquipment",
        f"{CIM}ACDCTerminal",
        f"{CIM}ConductingEquipment",
    )
    add_property(
        graph,
        f"{CIM}PowerSystemResource.Location",
        f"{CIM}PowerSystemResource",
        f"{CIM}Location",
    )
    add_property(
        graph,
        f"{EU}BoundaryPoint.ConnectivityNode",
        f"{EU}BoundaryPoint",
        f"{CIM}ConnectivityNode",
    )
    add_property(
        graph, f"{EU}BoundaryPoint.fromEndName", f"{EU}BoundaryPoint", XSD_STRING
    )
    # An enumeration in the European namespace, with one of its values.
    graph.add(
        (
            URIRef(f"{EU}LimitKind"),
            URIRef(CIMS_STEREOTYPE),
            URIRef(UML_ENUMERATION),
        )
    )
    _is_a(graph, f"{EU}LimitKind.highVoltage", f"{EU}LimitKind")
    add_property(
        graph,
        f"{EU}OperationalLimitType.kind",
        f"{EU}OperationalLimitType",
        f"{EU}LimitKind",
    )
    for attribute in ("acceptableDuration", "direction"):
        add_property(
            graph,
            f"{EU}OperationalLimitType.{attribute}",
            f"{EU}OperationalLimitType",
            XSD_STRING,
        )
    add_property(
        graph,
        f"{CU}ContingencyElement.Contingency",
        f"{CU}ContingencyElement",
        f"{NC}Contingency",
    )
    add_property(
        graph,
        f"{CU}ContingencyEquipment.Equipment",
        f"{CU}ContingencyEquipment",
        f"{CU}Equipment",
    )


def add_multi_namespace_instances(graph: Graph) -> None:
    """Add data that exercises every namespace the schema declares."""
    _is_a(graph, LINE, f"{CIM}ACLineSegment")
    _add(graph, LINE, f"{CIM}IdentifiedObject.mRID", Literal("LINE-1"))
    _add(graph, LINE, f"{CIM}IdentifiedObject.name", Literal("Line 1"))
    # A plain literal, and a typed one, for the two spellings of a number.
    _add(graph, LINE, f"{CIM}Conductor.r", Literal("0.05"))
    _add(graph, LINE, f"{CIM}Conductor.x", Literal("0.145", datatype=XSD.double))
    # shortName stated in the eu: namespace, on a cim: object.
    _add(graph, LINE, f"{EU}IdentifiedObject.shortName", Literal("L1"))

    _is_a(graph, LINE_2, f"{CIM}ACLineSegment")
    _add(graph, LINE_2, f"{CIM}IdentifiedObject.mRID", Literal("LINE-2"))
    _add(graph, LINE_2, f"{CIM}IdentifiedObject.name", Literal("Line 2"))
    # What Nordic44 does: the extension stated under its data IRI.
    _add(graph, LINE_2, f"{EU_DATA}IdentifiedObject.shortName", Literal("L2"))

    # A literal that looks like a URL, but is not a reference. On an object of
    # its own: reading it fails today, and a failure on a line would hide every
    # other pin that touches the lines.
    _is_a(graph, LOCATION, f"{CIM}Location")
    _add(graph, LOCATION, f"{CIM}IdentifiedObject.mRID", Literal("LOC-1"))
    _add(graph, LOCATION, f"{CIM}IdentifiedObject.description", Literal(URL))

    # cim:Equipment, whose local name cu:Equipment shares.
    _is_a(graph, EQUIPMENT, f"{CIM}Equipment")
    _add(graph, EQUIPMENT, f"{CIM}IdentifiedObject.mRID", Literal("EQ-1"))
    _add(graph, EQUIPMENT, f"{CIM}IdentifiedObject.name", Literal("cim Equipment 1"))

    _is_a(graph, TERMINAL, f"{CIM}Terminal")
    _add(graph, TERMINAL, f"{CIM}IdentifiedObject.mRID", Literal("TERM-1"))
    _add(graph, TERMINAL, f"{CIM}IdentifiedObject.name", Literal("Terminal 1"))
    _add(graph, TERMINAL, f"{CIM}Terminal.name", Literal("T1 (Terminal.name)"))
    _add(graph, TERMINAL, f"{CIM}Terminal.ConductingEquipment", URIRef(LINE))

    _is_a(graph, ACDC_TERMINAL, f"{CIM}ACDCTerminal")
    _add(graph, ACDC_TERMINAL, f"{CIM}IdentifiedObject.mRID", Literal("ACDC-1"))
    _add(graph, ACDC_TERMINAL, f"{CIM}ACDCTerminal.ConductingEquipment", URIRef(LINE))

    _is_a(graph, NODE, f"{CIM}ConnectivityNode")
    _add(graph, NODE, f"{CIM}IdentifiedObject.mRID", Literal("CN-1"))
    _add(graph, NODE, f"{CIM}IdentifiedObject.name", Literal("Node 1"))

    _is_a(graph, BOUNDARY_POINT, f"{EU}BoundaryPoint")
    _add(graph, BOUNDARY_POINT, f"{CIM}IdentifiedObject.mRID", Literal("BP-1"))
    _add(graph, BOUNDARY_POINT, f"{CIM}IdentifiedObject.name", Literal("Boundary 1"))
    _add(graph, BOUNDARY_POINT, f"{EU}BoundaryPoint.fromEndName", Literal("North"))
    _add(graph, BOUNDARY_POINT, f"{EU}BoundaryPoint.ConnectivityNode", URIRef(NODE))

    # Limit-kind data in the European *data* namespace, as Nordic44 states it.
    _is_a(graph, LIMIT_TYPE, f"{EU_DATA}OperationalLimitType")
    _add(graph, LIMIT_TYPE, f"{CIM}IdentifiedObject.mRID", Literal("OLT-1"))
    _add(graph, LIMIT_TYPE, f"{CIM}IdentifiedObject.name", Literal("Limit type 1"))
    _add(
        graph,
        LIMIT_TYPE,
        f"{EU_DATA}OperationalLimitType.kind",
        URIRef(f"{EU_DATA}LimitKind.highVoltage"),
    )
    _add(graph, LIMIT_TYPE, f"{EU_DATA}OperationalLimitType.direction", Literal("high"))
    _add(
        graph,
        LIMIT_TYPE,
        f"{EU_DATA}OperationalLimitType.acceptableDuration",
        Literal("5"),
    )

    # Network Code: a contingency in nc:, its element and equipment in cu:.
    _is_a(graph, CONTINGENCY, f"{NC}Contingency")
    _add(graph, CONTINGENCY, f"{CU}IdentifiedObject.mRID", Literal("CO-1"))
    _add(graph, CONTINGENCY, f"{CU}IdentifiedObject.name", Literal("Contingency 1"))
    _is_a(graph, CU_EQUIPMENT, f"{CU}Equipment")
    _add(graph, CU_EQUIPMENT, f"{CU}IdentifiedObject.mRID", Literal("CUE-1"))
    _add(graph, CU_EQUIPMENT, f"{CU}IdentifiedObject.name", Literal("cu Equipment 1"))
    _is_a(graph, CONTINGENCY_EQUIPMENT, f"{CU}ContingencyEquipment")
    _add(graph, CONTINGENCY_EQUIPMENT, f"{CU}IdentifiedObject.mRID", Literal("CE-1"))
    _add(
        graph,
        CONTINGENCY_EQUIPMENT,
        f"{CU}IdentifiedObject.name",
        Literal("LINE-1 out"),
    )
    _add(
        graph,
        CONTINGENCY_EQUIPMENT,
        f"{CU}ContingencyElement.Contingency",
        URIRef(CONTINGENCY),
    )
    _add(
        graph,
        CONTINGENCY_EQUIPMENT,
        f"{CU}ContingencyEquipment.Equipment",
        URIRef(CU_EQUIPMENT),
    )


def multi_namespace_graph() -> Graph:
    """The synthetic multi-namespace schema and instances in one graph."""
    graph = Graph()
    add_multi_namespace_schema(graph)
    add_multi_namespace_instances(graph)
    return graph


def bound_multi_namespace_graph() -> Graph:
    """The same graph with the prefixes a CIM/XML file would have bound."""
    graph = multi_namespace_graph()
    # The data's file declares eu too, for its own IRI; a graph cannot bind one
    # prefix twice, so it gets eu1.
    for prefix, uri in (
        ("cim", CIM),
        ("eu", EU),
        ("eu1", EU_DATA),
        ("nc", NC),
        ("cu", CU),
    ):
        graph.bind(prefix, uri)
    return graph


def eu_only_short_name_graph() -> Graph:
    """The bound graph where only ``eu:`` declares ``shortName``, as CGMES 3.0 does.

    Nothing conflicts: on a ``cim:`` object the field of another namespace is
    just a field, to be read, written and filtered by its short name.
    """
    graph = bound_multi_namespace_graph()
    graph.remove((URIRef(f"{CIM}IdentifiedObject.shortName"), None, None))
    return graph
