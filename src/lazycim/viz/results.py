"""Overlays read from a solved case: voltages, flows and loading.

A CGMES state-variables profile (SV) holds the result of a power flow:
``SvVoltage`` per topological node and ``SvPowerFlow`` per terminal. Ratings
come from ``CurrentLimit``s on ``OperationalLimitSet``s. These functions read
them with a few bulk projections and return ordinary overlays, so everything
downstream treats them like any other values you supply.

A figure reads them by name: ``figure.values("voltage")``, ``"angle"`` or
``"loading"``, and ``figure.flows()``.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Callable
from typing import TYPE_CHECKING

from lazycim.expressions import F
from lazycim.viz._read import scalar, table
from lazycim.viz.graph import GridGraph
from lazycim.viz.overlay import FlowArrows, ValueOverlay, values

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository

__all__ = [
    "RESULTS",
    "branch_flows",
    "flow_arrows",
    "loading",
    "read_flows",
    "read_values",
    "sv_angle",
    "sv_voltage",
]


# ======================================================
# State variables
# ======================================================


def _node_results(
    repo: CIMRepository, graph: GridGraph
) -> dict[str, tuple[float, float]]:
    """``(v, angle)`` for each node of the graph that has a solved voltage."""
    if graph.level == "substation":
        raise ValueError(
            "State variables are per bus: draw at the topological or connectivity "
            "node level, not the substation level."
        )

    frame = table(repo, "SvVoltage", node=F.TopologicalNode, v=F.v, angle=F.angle)
    solved = {
        scalar(row["node"]): (float(row["v"]), float(row["angle"]))
        for row in frame.to_dict("records")
        if scalar(row["node"]) is not None and scalar(row["v"]) is not None
    }
    if not solved:
        raise ValueError("The model has no SvVoltage results.")

    if graph.level == "bus":
        return {n: solved[n] for n in graph.nodes if n in solved}

    nodes = table(repo, "ConnectivityNode", id=F._root, tn=F.TopologicalNode)
    owner = {row["id"]: scalar(row["tn"]) for row in nodes.to_dict("records")}
    return {n: solved[owner[n]] for n in graph.nodes if owner.get(n) in solved}


def sv_voltage(repo: CIMRepository, graph: GridGraph) -> ValueOverlay:
    """Voltage magnitude in kV at each node, from ``SvVoltage``."""
    data = {n: v for n, (v, _) in _node_results(repo, graph).items()}
    return values(data, label="Voltage (kV)", target="node")


def sv_angle(repo: CIMRepository, graph: GridGraph) -> ValueOverlay:
    """Voltage angle in degrees at each node, from ``SvVoltage``."""
    data = {n: a for n, (_, a) in _node_results(repo, graph).items()}
    return values(data, label="Voltage angle (deg)", target="node")


# ======================================================
# Flows and loading
# ======================================================


def _terminals(repo: CIMRepository, graph: GridGraph) -> dict[str, list[str]]:
    """Terminal ids of each branch, in sequence order."""
    frame = table(
        repo,
        "Terminal",
        id=F._root,
        equipment=F.ConductingEquipment,
        sequence=F.sequenceNumber,
    )
    found: dict[str, list[tuple[int, str]]] = defaultdict(list)
    for row in frame.to_dict("records"):
        equipment = scalar(row["equipment"])
        if equipment in graph.branches:
            found[equipment].append((int(scalar(row["sequence"]) or 0), row["id"]))
    return {k: [t for _, t in sorted(v)] for k, v in found.items()}


def _terminal_flows(repo: CIMRepository) -> dict[str, tuple[float, float]]:
    frame = table(repo, "SvPowerFlow", terminal=F.Terminal, p=F.p, q=F.q)
    return {
        scalar(row["terminal"]): (float(row["p"]), float(row["q"]))
        for row in frame.to_dict("records")
        if scalar(row["terminal"]) is not None and scalar(row["p"]) is not None
    }


def branch_flows(
    repo: CIMRepository, graph: GridGraph
) -> dict[str, tuple[float, float]]:
    """Active and reactive power ``(p, q)`` into each branch, from ``SvPowerFlow``.

    Read at the first terminal of the branch that has a result, so a positive
    ``p`` means power flowing from the branch's first node towards its last.
    Branches without a result are left out.
    """
    terminals = _terminals(repo, graph)
    flows = _terminal_flows(repo)
    result: dict[str, tuple[float, float]] = {}
    for branch_id, ids in terminals.items():
        read = next((flows[t] for t in ids if t in flows), None)
        if read is not None:
            result[branch_id] = read
    return result


def flow_arrows(repo: CIMRepository, graph: GridGraph) -> FlowArrows:
    """Arrows along each branch, pointing the way active power flows."""
    return FlowArrows({b: p for b, (p, _) in branch_flows(repo, graph).items()})


def _ratings(repo: CIMRepository) -> dict[str, float]:
    """The lowest current limit in amperes on each terminal."""
    frame = table(
        repo, "CurrentLimit", value=F.value, terminal=F.OperationalLimitSet.Terminal
    )
    lowest: dict[str, float] = {}
    for row in frame.to_dict("records"):
        terminal, amps = scalar(row["terminal"]), scalar(row["value"])
        if terminal is not None and amps is not None:
            lowest[terminal] = min(float(amps), lowest.get(terminal, math.inf))
    return lowest


def loading(repo: CIMRepository, graph: GridGraph) -> ValueOverlay:
    """Loading of each rated branch as a fraction of its lowest current limit.

    The current is taken from the apparent power at the branch's first terminal
    with a result, and the voltage at its first node. A branch with no result,
    no limit or no voltage is left out.

    Raises
    ------
    ValueError
        When no branch has both a flow and a rating.
    """
    terminals = _terminals(repo, graph)
    flows = _terminal_flows(repo)
    ratings = _ratings(repo)

    data: dict[str, float] = {}
    for branch_id, ids in terminals.items():
        branch = graph.branches[branch_id]
        flowing = next((t for t in ids if t in flows), None)
        if flowing is None:
            continue
        limits = [
            ratings[t]
            for t in ([flowing] if flowing in ratings else ids)
            if t in ratings
        ]
        kv = graph.nodes[branch.nodes[0]].nominal_kv or branch.nominal_kv
        if not limits or not kv:
            continue
        p, q = flows[flowing]
        amps = math.hypot(p, q) * 1000.0 / (math.sqrt(3) * kv)
        data[branch_id] = amps / min(limits)

    if not data:
        raise ValueError("No branch has both a power flow result and a current rating.")
    return values(data, label="Loading (p.u.)", target="branch")


# ======================================================
# By name
# ======================================================

#: The results ``Figure.values`` reads by name.
RESULTS: dict[str, Callable[[CIMRepository, GridGraph], ValueOverlay]] = {
    "voltage": sv_voltage,
    "angle": sv_angle,
    "loading": loading,
}


def _needs(repo: CIMRepository | None, what: str) -> CIMRepository:
    if repo is None:
        raise ValueError(
            f"{what} is read from the model, which needs the repository, not a "
            "bare graph."
        )
    return repo


def read_values(
    repo: CIMRepository | None, graph: GridGraph, name: str
) -> ValueOverlay:
    """One of :data:`RESULTS`, read from the model.

    Raises
    ------
    ValueError
        For an unknown name, or when there is no repository to read.
    """
    if name not in RESULTS:
        raise ValueError(f"Unknown result {name!r}; use one of {tuple(RESULTS)}.")
    return RESULTS[name](_needs(repo, f"The {name!r} result"), graph)


def read_flows(repo: CIMRepository | None, graph: GridGraph) -> FlowArrows:
    """The flow arrows of the solved case in the model.

    Raises
    ------
    ValueError
        When there is no repository to read.
    """
    return flow_arrows(_needs(repo, "Power flow"), graph)
