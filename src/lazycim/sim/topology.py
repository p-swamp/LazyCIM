"""Buses from node-breaker topology.

A CIM grid joins equipment at ConnectivityNodes and splits them with switches.
A simulator wants buses: the nodes that stay joined through the switches that
conduct now. Computing them here, rather than reading the TopologicalNodes of
the TP profile, keeps them right when a switch changes in the graph.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from typing import TYPE_CHECKING

from lazycim import F, L

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository

#: The switch classes that join two nodes when closed. Grounding switches are
#: left out: they tie a node to earth, not to another node.
SWITCHES = (
    L.Switches,
    L.Breakers,
    L.Disconnectors,
    L.LoadBreakSwitches,
    L.Jumpers,
    L.Fuses,
    L.Sectionalisers,
    L.ProtectedSwitches,
)


def connectivity_buses(repo: CIMRepository) -> dict[str, str]:
    """Group ConnectivityNodes into buses.

    A switch joins its two nodes unless it is open, taking the present state
    over the normal one, or either of its terminals is disconnected.

    Returns
    -------
    dict[str, str]
        Each node's mRID to its bus, named by the smallest mRID in the bus.
    """
    terminals = repo.query(L.Terminals).to_dataframe(
        equipment=F.ConductingEquipment.mRID,
        node=F.ConnectivityNode.mRID,
        connected=F.connected,
    )
    parent = {node: node for node in terminals["node"]}

    def find(node: str) -> str:
        while parent[node] != node:
            parent[node] = parent[parent[node]]
            node = parent[node]
        return node

    ends = {
        equipment: list(zip(group["node"], group["connected"], strict=True))
        for equipment, group in terminals.groupby("equipment")
    }
    for switches in SWITCHES:
        states = repo.query(switches).to_dataframe(
            mRID=F.mRID, open=F.open, normalOpen=F.normalOpen
        )
        if states.empty:
            continue
        for mrid, present, normal in zip(
            states["mRID"], states["open"], states["normalOpen"], strict=True
        ):
            open_ = normal if present is None else present
            if open_ is True or len(ends.get(mrid, ())) != 2:
                continue
            (a, a_on), (b, b_on) = ends[mrid]
            if a_on is not False and b_on is not False:
                low, high = sorted((find(a), find(b)))
                parent[high] = low

    return {node: find(node) for node in parent}
