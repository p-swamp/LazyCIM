"""Read a :class:`~lazycim.viz.graph.GridGraph` out of a repository.

Everything is read with a handful of bulk ``to_dataframe`` projections, so the
number of SPARQL queries depends on how many *kinds* of equipment the model has
and not on how many objects there are. A Svedala-sized model costs the same as
a toy.

The equipment classes to read are discovered from the terminals rather than
enumerated from the ontology. Each is read with ``polymorphic=False``, so a
projection matches its exact ``rdf:type`` only -- a parent class read later would
otherwise claim its subclasses' objects -- and only the classes the model
actually uses are worth one. A class is classified from a table of well-known
CIM names; one the table does not know is placed through its ``rdfs:subClassOf``
chain, so a profile extension that subclasses ``Switch`` still draws as a switch.
Repositories loaded without RDFS rely on the table alone.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING, Any

import pandas as pd
from loguru import logger

from lazycim._names import local_name
from lazycim.expressions import F
from lazycim.lazy import CIMClass
from lazycim.viz.graph import (
    ATTACHMENT_KINDS,
    Attachment,
    Container,
    GridBranch,
    GridGraph,
    GridNode,
)

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository

__all__ = ["KIND_BY_CLASS", "LEVELS", "classify", "extract_graph"]

#: The node levels a graph can be extracted at.
LEVELS: tuple[str, ...] = ("topological_node", "connectivity_node", "substation")

#: How well-known CIM classes are drawn. Abstract parents are listed too, so the
#: same table answers for a subclass found through the ontology.
KIND_BY_CLASS: dict[str, str] = {
    # Branches
    "ACLineSegment": "line",
    "EquivalentBranch": "line",
    "PowerTransformer": "transformer",
    "SeriesCompensator": "series_compensator",
    "Switch": "switch",
    "ProtectedSwitch": "switch",
    "Breaker": "switch",
    "DisconnectingCircuitBreaker": "switch",
    "Disconnector": "switch",
    "GroundDisconnector": "switch",
    "LoadBreakSwitch": "switch",
    "Recloser": "switch",
    "Sectionaliser": "switch",
    "Fuse": "switch",
    "Jumper": "switch",
    "Cut": "switch",
    # Attachments
    "EnergyConsumer": "load",
    "ConformLoad": "load",
    "NonConformLoad": "load",
    "StationSupply": "load",
    "EnergySource": "generator",
    "ExternalNetworkInjection": "generator",
    "RotatingMachine": "generator",
    "SynchronousMachine": "generator",
    "AsynchronousMachine": "generator",
    "PowerElectronicsConnection": "generator",
    "ShuntCompensator": "shunt",
    "LinearShuntCompensator": "shunt",
    "NonlinearShuntCompensator": "shunt",
    "StaticVarCompensator": "shunt",
}


def classify(repo: CIMRepository, class_uri: str) -> str | None:
    """How a CIM class is drawn, or ``None`` when it is not drawn.

    Parameters
    ----------
    repo : CIMRepository
        Consulted for the class hierarchy when the name is not in
        :data:`KIND_BY_CLASS`.
    class_uri : str
        The full ``rdf:type`` URI.
    """
    kind = KIND_BY_CLASS.get(local_name(class_uri))
    if kind is not None:
        return kind

    for ancestor in repo._ontology.chain(class_uri)[1:]:
        kind = KIND_BY_CLASS.get(local_name(ancestor))
        if kind is not None:
            return kind
    return None


# ======================================================
# Reading
# ======================================================


def _project(
    repo: CIMRepository, class_name: str, namespace: str | None, **columns: Any
) -> pd.DataFrame:
    """One bulk projection, with every requested column present even if empty."""
    query = repo.query(
        CIMClass(class_name, class_name), namespace=namespace, polymorphic=False
    )
    return query.to_dataframe(**columns).reindex(columns=list(columns))


def _scalar(value: Any) -> Any:
    """A cell as one value: an unset or empty relationship becomes ``None``."""
    if isinstance(value, list):
        return value[0] if value else None
    if value is None or pd.isna(value):
        return None
    return value


def _kilovolts(value: Any) -> float | None:
    value = _scalar(value)
    return None if value is None else float(value)


def _flag(value: Any) -> bool | None:
    value = _scalar(value)
    if value is None or isinstance(value, bool):
        return value
    return str(value).strip().lower() in {"true", "1"}


def _rows(frame: pd.DataFrame) -> list[dict[str, Any]]:
    return [
        {key: _scalar(value) for key, value in row.items()}
        for row in frame.to_dict("records")
    ]


def _resolve_level(repo: CIMRepository, level: str) -> str:
    if level != "auto":
        if level not in LEVELS:
            raise ValueError(f"Unknown level {level!r}; use 'auto' or one of {LEVELS}.")
        return level

    for candidate, class_name in (
        ("topological_node", "TopologicalNode"),
        ("connectivity_node", "ConnectivityNode"),
    ):
        if repo.query(CIMClass(class_name, class_name), polymorphic=False).exists():
            return candidate
    return "substation"


class _Containers:
    """Voltage levels, substations and regions, and how they nest."""

    def __init__(self, repo: CIMRepository) -> None:
        levels = _project(
            repo,
            "VoltageLevel",
            None,
            id=F._root,
            name=F.name,
            kv=F.BaseVoltage.nominalVoltage,
            substation=F.Substation,
        )
        self.voltage_levels = {r["id"]: r for r in _rows(levels)}

        substations = _project(
            repo,
            "Substation",
            None,
            id=F._root,
            name=F.name,
            region=F.Region,
            region_name=F.Region.name,
            parent=F.Region.Region,
            parent_name=F.Region.Region.name,
        )
        self.substations = {r["id"]: r for r in _rows(substations)}

    def substation_of(self, container_id: str | None) -> str | None:
        """The substation a voltage level, or a substation itself, belongs to."""
        if container_id in self.substations:
            return container_id
        level = self.voltage_levels.get(container_id)
        return level["substation"] if level else None

    def chain(self, container_id: str | None) -> tuple[Container, ...]:
        """Innermost first, from the container up through the regions."""
        chain: list[Container] = []
        level = self.voltage_levels.get(container_id)
        if level:
            chain.append(
                Container("VoltageLevel", level["id"], level["name"] or level["id"])
            )
            container_id = level["substation"]

        substation = self.substations.get(container_id)
        if substation:
            chain.append(
                Container(
                    "Substation",
                    substation["id"],
                    substation["name"] or substation["id"],
                )
            )
            for kind, key in (
                ("SubGeographicalRegion", "region"),
                ("GeographicalRegion", "parent"),
            ):
                if substation[key]:
                    chain.append(
                        Container(
                            kind,
                            substation[key],
                            substation[f"{key}_name"] or substation[key],
                        )
                    )
        return tuple(chain)

    def substation_kv(self, substation_id: str) -> float | None:
        found = [
            _kilovolts(level["kv"])
            for level in self.voltage_levels.values()
            if level["substation"] == substation_id
        ]
        known = [kv for kv in found if kv is not None]
        return max(known) if known else None


def extract_graph(repo: CIMRepository, level: str = "auto") -> GridGraph:
    """Extract the grid from a repository. See :meth:`GridGraph.from_repository`."""
    level = _resolve_level(repo, level)
    logger.debug("Extracting a {} graph", level)

    terminals = _rows(
        _project(
            repo,
            "Terminal",
            None,
            id=F._root,
            equipment=F.ConductingEquipment,
            cls=F.ConductingEquipment.cim_class_uri,
            cn=F.ConnectivityNode,
            tn=F.TopologicalNode,
            sequence=F.sequenceNumber,
        )
    )
    terminals = [t for t in terminals if t["equipment"] and (t["cn"] or t["tn"])]

    containers = _Containers(repo)
    nodes = _NodeTable(repo, level, terminals, containers)

    equipment, kinds = _equipment(repo, terminals)
    end_kv = _winding_voltages(repo) if "transformer" in kinds.values() else {}

    by_equipment: dict[str, list[dict[str, Any]]] = defaultdict(list)
    for terminal in terminals:
        by_equipment[terminal["equipment"]].append(terminal)

    incident_kv: dict[str, float] = {}
    touched: set[str] = set()
    branches: dict[str, GridBranch] = {}
    attachments: dict[str, Attachment] = {}

    for equipment_id, group in by_equipment.items():
        info = equipment.get(equipment_id)
        group.sort(key=lambda t: (_sequence(t), t["id"]))
        resolved = [nodes.node_of(t) for t in group]
        touched.update(n for n in resolved if n)

        if info is None:
            continue
        kind = info["kind"]
        distinct = tuple(dict.fromkeys(n for n in resolved if n))

        # A transformer has a voltage per winding; everything else has one.
        kvs = (
            [end_kv.get(t["id"]) for t in group]
            if kind == "transformer"
            else [info["kv"]] * len(group)
        )
        for node_id, kv in zip(resolved, kvs, strict=True):
            if node_id and kv is not None:
                incident_kv[node_id] = max(kv, incident_kv.get(node_id, kv))

        if kind in ATTACHMENT_KINDS:
            if distinct:
                attachments[equipment_id] = Attachment(
                    id=equipment_id,
                    name=info["name"],
                    kind=kind,
                    class_name=info["class_name"],
                    node=distinct[0],
                    in_service=info["in_service"],
                )
            continue

        if len(distinct) < 2:
            logger.trace(
                "{} {} joins fewer than two {}s; not drawn", kind, equipment_id, level
            )
            continue

        known = [kv for kv in kvs if kv is not None]
        branches[equipment_id] = GridBranch(
            id=equipment_id,
            name=info["name"],
            kind=kind,
            class_name=info["class_name"],
            nodes=distinct,
            nominal_kv=max(known) if known else None,
            closed=None if info["open"] is None else not info["open"],
            in_service=info["in_service"],
        )

    graph_nodes = {
        node_id: nodes.build(node_id, incident_kv.get(node_id))
        for node_id in sorted(touched)
    }
    return GridGraph(
        level=level, nodes=graph_nodes, branches=branches, attachments=attachments
    )


def _sequence(terminal: dict[str, Any]) -> int:
    value = terminal["sequence"]
    return int(value) if value is not None else 0


def _equipment(
    repo: CIMRepository, terminals: list[dict[str, Any]]
) -> tuple[dict[str, dict[str, Any]], dict[str, str]]:
    """Name, voltage and state of the drawable equipment the terminals reach."""
    classes = sorted({t["cls"] for t in terminals if t["cls"]})
    kinds: dict[str, str] = {}
    info: dict[str, dict[str, Any]] = {}

    for class_uri in classes:
        kind = classify(repo, class_uri)
        if kind is None:
            logger.trace("{} is not drawn", class_uri)
            continue
        class_name = local_name(class_uri)
        namespace = class_uri[: -len(class_name)]
        columns: dict[str, Any] = {
            "id": F._root,
            "name": F.name,
            "kv": F.BaseVoltage.nominalVoltage,
            "in_service": F.inService,
        }
        if kind == "switch":
            columns["open"] = F.open
            columns["normal_open"] = F.normalOpen
        for row in _rows(_project(repo, class_name, namespace, **columns)):
            kinds[row["id"]] = kind
            flag = _flag(row["in_service"])
            # As lazycim.sim.topology.switch_states: the present state wins.
            present = _flag(row.get("open"))
            is_open = _flag(row.get("normal_open")) if present is None else present
            info[row["id"]] = {
                "kind": kind,
                "class_name": class_name,
                "name": row["name"] or row["id"],
                "kv": _kilovolts(row["kv"]),
                "open": is_open,
                "in_service": True if flag is None else flag,
            }
    return info, kinds


def _winding_voltages(repo: CIMRepository) -> dict[str, float | None]:
    """Voltage at each transformer terminal: the end's base voltage, else its rating."""
    ends = _project(
        repo,
        "PowerTransformerEnd",
        None,
        terminal=F.Terminal,
        kv=F.BaseVoltage.nominalVoltage,
        rated=F.ratedU,
    )
    return {
        row["terminal"]: _kilovolts(row["kv"]) or _kilovolts(row["rated"])
        for row in _rows(ends)
        if row["terminal"]
    }


def _islands(repo: CIMRepository) -> dict[str, Container]:
    """For each topological node in an island, the island it belongs to."""
    frame = _project(
        repo,
        "TopologicalIsland",
        None,
        id=F._root,
        name=F.name,
        nodes=F.TopologicalNodes,
    )
    found: dict[str, Container] = {}
    for row in frame.to_dict("records"):
        island = Container("TopologicalIsland", row["id"], row["name"] or row["id"])
        members = row["nodes"] if isinstance(row["nodes"], list) else [row["nodes"]]
        for member in members:
            if member is not None and not (
                isinstance(member, float) and pd.isna(member)
            ):
                found[member] = island
    return found


class _NodeTable:
    """Maps terminals onto nodes at the chosen level, and builds the nodes."""

    def __init__(
        self,
        repo: CIMRepository,
        level: str,
        terminals: list[dict[str, Any]],
        containers: _Containers,
    ) -> None:
        self.level = level
        self.containers = containers
        self.topological: dict[str, dict[str, Any]] = {}
        self.connectivity: dict[str, dict[str, Any]] = {}

        if level == "topological_node" or any(t["tn"] for t in terminals):
            frame = _project(
                repo,
                "TopologicalNode",
                None,
                id=F._root,
                name=F.name,
                kv=F.BaseVoltage.nominalVoltage,
                container=F.ConnectivityNodeContainer,
            )
            self.topological = {r["id"]: r for r in _rows(frame)}

        #: Topological node id -> the island it is in, for the nodes that have one.
        self.islands: dict[str, Container] = {}
        if level != "substation":
            self.islands = _islands(repo)

        needs_connectivity = level != "topological_node" or any(
            t["cn"] and not t["tn"] for t in terminals
        )
        if needs_connectivity:
            frame = _project(
                repo,
                "ConnectivityNode",
                None,
                id=F._root,
                name=F.name,
                container=F.ConnectivityNodeContainer,
                tn=F.TopologicalNode,
            )
            self.connectivity = {r["id"]: r for r in _rows(frame)}

    def _container_of(self, terminal: dict[str, Any]) -> str | None:
        table, key = (
            (self.topological, terminal["tn"])
            if terminal["tn"]
            else (self.connectivity, terminal["cn"])
        )
        row = table.get(key)
        return row["container"] if row else None

    def node_of(self, terminal: dict[str, Any]) -> str | None:
        """The node id a terminal sits on at this level, if it resolves."""
        if self.level == "connectivity_node":
            return terminal["cn"]
        if self.level == "topological_node":
            if terminal["tn"]:
                return terminal["tn"]
            row = self.connectivity.get(terminal["cn"])
            return row["tn"] if row else None
        return self.containers.substation_of(self._container_of(terminal))

    def build(self, node_id: str, incident_kv: float | None) -> GridNode:
        """The finished node: name, voltage and containers."""
        if self.level == "substation":
            row = self.containers.substations[node_id]
            return GridNode(
                id=node_id,
                name=row["name"] or node_id,
                level=self.level,
                nominal_kv=self.containers.substation_kv(node_id) or incident_kv,
                containers=self.containers.chain(node_id),
            )

        row = (
            self.topological if self.level == "topological_node" else self.connectivity
        ).get(node_id, {})
        container_id = row.get("container")
        level = self.containers.voltage_levels.get(container_id)
        kv = (
            _kilovolts(row.get("kv"))
            or (_kilovolts(level["kv"]) if level else None)
            or incident_kv
        )
        topological_id = node_id if self.level == "topological_node" else row.get("tn")
        island = self.islands.get(topological_id)
        return GridNode(
            id=node_id,
            name=row.get("name") or node_id,
            level=self.level,
            nominal_kv=kv,
            containers=(
                *self.containers.chain(container_id),
                *((island,) if island else ()),
            ),
        )
