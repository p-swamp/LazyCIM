"""A three-bus grid small enough to check a simulator model by hand.

::

    G1 -- A1 --[B1]-- A2 --L1-- B --T1-- C -- LD1      400 kV: A, B    132 kV: C
                                 |        |
                                SH1      LD2 (disconnected)

``A1`` and ``A2`` are two ConnectivityNodes of one bus, joined by the closed
breaker ``B1``. Nothing here is a profile: the schema is inferred from the data.
"""

from __future__ import annotations

from typing import Any

from rdflib import Literal, URIRef

from lazycim import CIMRepository
from lazycim.backends.memory import InMemoryGraphBackend

from .graphs import CIM, RDF_TYPE, graph_from_triples

ID = f"{CIM}IdentifiedObject.mRID"
NAME = f"{CIM}IdentifiedObject.name"


def uri(mrid: str) -> str:
    return f"http://grid/{mrid}"


class Grid:
    """Collects triples, one object at a time."""

    def __init__(self) -> None:
        self.triples: list[tuple[str, str, Any]] = []

    def add(self, kind: str, mrid: str, name: str | None = None, **props: Any) -> None:
        """An object; ``props`` keys are ``Class_property``, values references
        when they are another object's :func:`uri`."""
        self.triples += [(uri(mrid), RDF_TYPE, f"{CIM}{kind}"), (uri(mrid), ID, mrid)]
        if name:
            self.triples.append((uri(mrid), NAME, name))
        for key, value in props.items():
            self.triples.append((uri(mrid), f"{CIM}{key.replace('_', '.', 1)}", value))

    def terminal(self, equipment: str, number: int, node: str, **props: Any) -> str:
        mrid = f"T-{equipment}-{number}"
        self.add(
            "Terminal",
            mrid,
            Terminal_ConductingEquipment=uri(equipment),
            Terminal_ConnectivityNode=uri(node),
            Terminal_sequenceNumber=number,
            **{"ACDCTerminal_connected": True, **props},
        )
        return mrid

    def repository(self, **repo_kwargs: Any) -> CIMRepository:
        backend = InMemoryGraphBackend("sim", graph=graph_from_triples(self.triples))
        return CIMRepository(backend, default_namespace=CIM, **repo_kwargs)


def tiny_grid(
    *,
    with_dynamics: bool = True,
    line_connected: bool = True,
    breaker_open: bool = False,
    line_name: str = "L1",
    sv_voltage: float | None = None,
    governor: tuple[str, dict[str, Any]] | None = None,
    exciter: tuple[str, dict[str, Any]] | None = None,
    stabilizer: tuple[str, dict[str, Any]] | None = None,
    line_z: tuple[float, float] = (1.6, 16.0),
    line_ends: tuple[str, str] = ("CN-A2", "CN-B"),
    parallel_breaker: bool | None = None,
    parallel_line: bool | None = None,
    parallel_transformer: bool | None = None,
    limits: dict[tuple[str, int], list[tuple[float, float | None]]] | None = None,
    solar: bool = False,
    unexported: bool = False,
    extra: tuple[tuple[str, str, dict[str, Any]], ...] = (),
    **repo_kwargs: Any,
) -> CIMRepository:
    """The grid of the module docstring.

    ``limits`` gives an equipment's end (``("L1", 1)``) its current limits, each
    an ``(amperes, acceptable duration in s or None)`` pair.

    ``parallel_breaker``, ``parallel_line`` and ``parallel_transformer`` add
    ``B1b`` beside ``B1``, ``L1b`` beside ``L1`` and ``T1b`` beside ``T1``, so
    that taking one out of service leaves the grid joined. ``True`` is for one in
    service (a closed breaker), ``False`` for one out of service (an open
    breaker, a branch whose second terminal is disconnected), ``None`` (the
    default) for none.

    ``solar`` adds ``PV1``, a solar unit behind a converter at C that makes
    40 MW and 5 Mvar. ``unexported`` adds what the TOPS exporter has no row
    for, the external grid ``X1`` at B, and a busbar section ``BB1`` at B that
    needs none.

    ``extra`` adds, for each ``(class, mrid, props)``, an object of that class
    named after its mRID, with one terminal at ``props["node"]`` (``CN-B`` when
    not given). The other ``props`` are its attributes, as :meth:`Grid.add`
    takes them.
    """
    g = Grid()

    for kv, mrid in ((400, "BV-400"), (132, "BV-132")):
        g.add("BaseVoltage", mrid, BaseVoltage_nominalVoltage=kv)
    for mrid, base in (("VL-400", "BV-400"), ("VL-132", "BV-132")):
        g.add("VoltageLevel", mrid, VoltageLevel_BaseVoltage=uri(base))
    for node, level in (
        ("A1", "VL-400"),
        ("A2", "VL-400"),
        ("B", "VL-400"),
        ("C", "VL-132"),
    ):
        g.add(
            "ConnectivityNode",
            f"CN-{node}",
            node,
            ConnectivityNode_ConnectivityNodeContainer=uri(level),
        )

    # A1 -- breaker -- A2
    g.add("Breaker", "B1", "B1", Switch_open=breaker_open)
    g.terminal("B1", 1, "CN-A1")
    g.terminal("B1", 2, "CN-A2")

    if parallel_breaker is not None:
        g.add("Breaker", "B1b", "B1b", Switch_open=not parallel_breaker)
        g.terminal("B1b", 1, "CN-A1")
        g.terminal("B1b", 2, "CN-A2")

    # A2 -- line -- B
    g.add(
        "ACLineSegment",
        "L1",
        line_name,
        ACLineSegment_r=line_z[0],
        ACLineSegment_x=line_z[1],
        ACLineSegment_bch=0.0001,
        ConductingEquipment_BaseVoltage=uri("BV-400"),
    )
    g.terminal("L1", 1, line_ends[0])
    g.terminal("L1", 2, line_ends[1], ACDCTerminal_connected=line_connected)

    # B -- transformer -- C, tapped on the C side
    g.add("PowerTransformer", "T1", "T1")
    t1 = g.terminal("T1", 1, "CN-B")
    t2 = g.terminal("T1", 2, "CN-C")
    for number, terminal, rated_u, r, x in (
        (1, t1, 400, 0.4, 24.0),
        (2, t2, 132, 0.0, 0.0),
    ):
        g.add(
            "PowerTransformerEnd",
            f"T1-E{number}",
            PowerTransformerEnd_endNumber=number,
            PowerTransformerEnd_ratedU=rated_u,
            PowerTransformerEnd_ratedS=300.0,
            PowerTransformerEnd_r=r,
            PowerTransformerEnd_x=x,
            PowerTransformerEnd_PowerTransformer=uri("T1"),
            TransformerEnd_Terminal=uri(terminal),
        )
    g.add(
        "RatioTapChanger",
        "T1-TAP",
        RatioTapChanger_step=11,
        RatioTapChanger_neutralStep=10,
        RatioTapChanger_stepVoltageIncrement=1.25,
        RatioTapChanger_neutralU=132.0,
        RatioTapChanger_TransformerEnd=uri("T1-E2"),
    )

    if parallel_line is not None:
        g.add(
            "ACLineSegment",
            "L1b",
            "L1b",
            ACLineSegment_r=line_z[0],
            ACLineSegment_x=line_z[1],
            ACLineSegment_bch=0.0001,
            ConductingEquipment_BaseVoltage=uri("BV-400"),
        )
        g.terminal("L1b", 1, line_ends[0])
        g.terminal("L1b", 2, line_ends[1], ACDCTerminal_connected=parallel_line)

    if parallel_transformer is not None:
        g.add("PowerTransformer", "T1b", "T1b")
        parallel = (
            g.terminal("T1b", 1, "CN-B"),
            g.terminal("T1b", 2, "CN-C", ACDCTerminal_connected=parallel_transformer),
        )
        for number, terminal, rated_u in zip((1, 2), parallel, (400, 132), strict=True):
            g.add(
                "PowerTransformerEnd",
                f"T1b-E{number}",
                PowerTransformerEnd_endNumber=number,
                PowerTransformerEnd_ratedU=rated_u,
                PowerTransformerEnd_ratedS=300.0,
                PowerTransformerEnd_r=0.4 if number == 1 else 0.0,
                PowerTransformerEnd_x=24.0 if number == 1 else 0.0,
                PowerTransformerEnd_PowerTransformer=uri("T1b"),
                TransformerEnd_Terminal=uri(terminal),
            )

    # Loads at C
    g.add("ConformLoad", "LD1", "LD1", EnergyConsumer_p=50.0, EnergyConsumer_q=10.0)
    g.terminal("LD1", 1, "CN-C")
    g.add("ConformLoad", "LD2", "LD2", EnergyConsumer_p=7.0, EnergyConsumer_q=1.0)
    g.terminal("LD2", 1, "CN-C", ACDCTerminal_connected=False)

    # Shunt at B
    g.add(
        "LinearShuntCompensator",
        "SH1",
        "SH1",
        LinearShuntCompensator_bPerSection=0.001,
        ShuntCompensator_sections=2,
    )
    g.terminal("SH1", 1, "CN-B")

    # Generator at A1
    g.add("RegulatingControl", "RC-G1", RegulatingControl_targetValue=404.0)
    g.add(
        "SynchronousMachine",
        "G1",
        "G1",
        RotatingMachine_ratedS=500.0,
        RotatingMachine_p=-300.0,
        RotatingMachine_q=-20.0,
        RegulatingCondEq_RegulatingControl=uri("RC-G1"),
    )
    if sv_voltage is None:
        g.terminal("G1", 1, "CN-A1")
    else:
        # The state of the grid: the voltage the solver found at G1's bus, in kV.
        g.add("TopologicalNode", "TN-A")
        g.add(
            "SvVoltage",
            "SV-A",
            SvVoltage_TopologicalNode=uri("TN-A"),
            SvVoltage_v=sv_voltage,
        )
        g.terminal("G1", 1, "CN-A1", Terminal_TopologicalNode=uri("TN-A"))
    if with_dynamics:
        g.add(
            "SynchronousMachineTimeConstantReactance",
            "DYN-G1",
            SynchronousMachineDynamics_SynchronousMachine=uri("G1"),
            RotatingMachineDynamics_inertia=4.5,
            RotatingMachineDynamics_damping=0.0,
            SynchronousMachineTimeConstantReactance_xDirectSync=1.8,
            SynchronousMachineTimeConstantReactance_xQuadSync=1.7,
            SynchronousMachineTimeConstantReactance_xDirectTrans=0.3,
            SynchronousMachineTimeConstantReactance_xQuadTrans=0.55,
            SynchronousMachineTimeConstantReactance_xDirectSubtrans=0.2,
            SynchronousMachineTimeConstantReactance_xQuadSubtrans=0.25,
            SynchronousMachineTimeConstantReactance_tpdo=8.0,
            SynchronousMachineTimeConstantReactance_tpqo=0.4,
            SynchronousMachineTimeConstantReactance_tppdo=0.03,
            SynchronousMachineTimeConstantReactance_tppqo=0.05,
        )

    # Controllers of G1, each a (CIM class, attributes) pair. They hang off the
    # machine's dynamics; a stabilizer hangs off the exciter, as in CGMES.
    for mrid, (cls, attrs), link in (
        (
            "GOV-G1",
            governor or (None, {}),
            "TurbineGovernorDynamics_SynchronousMachineDynamics",
        ),
        (
            "EXC-G1",
            exciter or (None, {}),
            "ExcitationSystemDynamics_SynchronousMachineDynamics",
        ),
        (
            "PSS-G1",
            stabilizer or (None, {}),
            "PowerSystemStabilizerDynamics_ExcitationSystemDynamics",
        ),
    ):
        if cls is None:
            continue
        target = "EXC-G1" if mrid == "PSS-G1" else "DYN-G1"
        g.add(
            cls,
            mrid,
            **{f"{cls}_{k}": v for k, v in attrs.items()},
            **{link: uri(target)},
        )

    if solar:
        # The graph's sign is that of a load: generation is negative.
        g.add(
            "PowerElectronicsConnection",
            "PV1",
            "PV1",
            PowerElectronicsConnection_p=-40.0,
            PowerElectronicsConnection_q=-5.0,
            PowerElectronicsConnection_ratedS=60.0,
        )
        g.terminal("PV1", 1, "CN-C")
        g.add(
            "PhotoVoltaicUnit",
            "PV1-U",
            PowerElectronicsUnit_PowerElectronicsConnection=uri("PV1"),
        )

    if unexported:
        g.add("ExternalNetworkInjection", "X1", "X1", ExternalNetworkInjection_p=0.0)
        g.terminal("X1", 1, "CN-B")
        g.add("BusbarSection", "BB1", "BB1")
        g.terminal("BB1", 1, "CN-B")

    for kind, mrid, props in extra:
        props = dict(props)
        node = props.pop("node", "CN-B")
        g.add(kind, mrid, mrid, **props)
        g.terminal(mrid, 1, node)

    for (equipment, end), found in (limits or {}).items():
        terminal = f"T-{equipment}-{end}"
        g.add(
            "OperationalLimitSet",
            f"OLS-{equipment}-{end}",
            OperationalLimitSet_Terminal=uri(terminal),
        )
        for n, (amps, duration) in enumerate(found):
            kind = f"OLT-{equipment}-{end}-{n}"
            durations = {} if duration is None else {"acceptableDuration": duration}
            g.add(
                "OperationalLimitType",
                kind,
                **{f"OperationalLimitType_{k}": v for k, v in durations.items()},
            )
            g.add(
                "CurrentLimit",
                f"CL-{equipment}-{end}-{n}",
                CurrentLimit_value=amps,
                OperationalLimit_OperationalLimitSet=uri(f"OLS-{equipment}-{end}"),
                OperationalLimit_OperationalLimitType=uri(kind),
            )

    return g.repository(**repo_kwargs)


def add_stub_line(repo, *, connected: bool) -> None:
    """Commit a line ``L9`` from B to a node ``D`` that nothing else reaches."""
    graph = repo.db.graph
    node, line = URIRef("http://grid/CN-D"), URIRef("http://grid/L9")
    for subject, predicate, value in (
        (node, RDF_TYPE, URIRef(f"{CIM}ConnectivityNode")),
        (node, ID, Literal("CN-D")),
        (node, NAME, Literal("D")),
        (
            node,
            f"{CIM}ConnectivityNode.ConnectivityNodeContainer",
            URIRef("http://grid/VL-400"),
        ),
        (line, RDF_TYPE, URIRef(f"{CIM}ACLineSegment")),
        (line, ID, Literal("L9")),
        (line, NAME, Literal("L9")),
        (line, f"{CIM}ACLineSegment.r", Literal(1.0)),
        (line, f"{CIM}ACLineSegment.x", Literal(10.0)),
        (line, f"{CIM}ACLineSegment.bch", Literal(0.0001)),
    ):
        graph.add((subject, URIRef(predicate), value))
    for number, at, on in ((1, "CN-B", True), (2, "CN-D", connected)):
        terminal = URIRef(f"http://grid/T-L9-{number}")
        for predicate, value in (
            (RDF_TYPE, URIRef(f"{CIM}Terminal")),
            (ID, Literal(f"T-L9-{number}")),
            (f"{CIM}Terminal.ConductingEquipment", line),
            (f"{CIM}Terminal.ConnectivityNode", URIRef(f"http://grid/{at}")),
            (f"{CIM}Terminal.sequenceNumber", Literal(number)),
            (f"{CIM}ACDCTerminal.connected", Literal(on)),
        ):
            graph.add((terminal, URIRef(predicate), value))


def add_bay(repo, *, first_open: bool, second_open: bool) -> None:
    """Commit a node ``X`` between two breakers: ``BX1`` from A2, ``BX2`` to B."""
    graph = repo.db.graph
    node = URIRef("http://grid/CN-X")
    for predicate, value in (
        (RDF_TYPE, URIRef(f"{CIM}ConnectivityNode")),
        (ID, Literal("CN-X")),
        (NAME, Literal("X")),
        (
            f"{CIM}ConnectivityNode.ConnectivityNodeContainer",
            URIRef("http://grid/VL-400"),
        ),
    ):
        graph.add((node, URIRef(predicate), value))
    for name, ends, is_open in (
        ("BX1", ("CN-A2", "CN-X"), first_open),
        ("BX2", ("CN-X", "CN-B"), second_open),
    ):
        breaker = URIRef(f"http://grid/{name}")
        for predicate, value in (
            (RDF_TYPE, URIRef(f"{CIM}Breaker")),
            (ID, Literal(name)),
            (NAME, Literal(name)),
            (f"{CIM}Switch.open", Literal(is_open)),
        ):
            graph.add((breaker, URIRef(predicate), value))
        for number, at in enumerate(ends, start=1):
            terminal = URIRef(f"http://grid/T-{name}-{number}")
            for predicate, value in (
                (RDF_TYPE, URIRef(f"{CIM}Terminal")),
                (ID, Literal(f"T-{name}-{number}")),
                (f"{CIM}Terminal.ConductingEquipment", breaker),
                (f"{CIM}Terminal.ConnectivityNode", URIRef(f"http://grid/{at}")),
                (f"{CIM}Terminal.sequenceNumber", Literal(number)),
                (f"{CIM}ACDCTerminal.connected", Literal(True)),
            ):
                graph.add((terminal, URIRef(predicate), value))
