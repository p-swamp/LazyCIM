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
    import pandas as pd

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


def terminal_table(repo: CIMRepository) -> pd.DataFrame:
    """Every terminal with its equipment, node, connected flag and sequence."""
    return repo.query(L.Terminals).to_dataframe(
        terminal=F.mRID,
        equipment=F.ConductingEquipment.mRID,
        node=F.ConnectivityNode.mRID,
        connected=F.connected,
        sequence=F.sequenceNumber,
    )


def connectivity_buses(
    repo: CIMRepository, terminals: pd.DataFrame | None = None
) -> dict[str, str]:
    """Group ConnectivityNodes into buses.

    A switch joins its two nodes unless it is open, taking the present state
    over the normal one, or either of its terminals is disconnected. So does a
    line with no impedance, which a simulator cannot take as a branch.

    Parameters
    ----------
    terminals : pd.DataFrame | None
        The result of :func:`terminal_table`, when the caller has it already.

    Returns
    -------
    dict[str, str]
        Each node's mRID to its bus, named by the smallest mRID in the bus.
    """
    if terminals is None:
        terminals = terminal_table(repo)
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

    def join(mrid: str) -> None:
        """Merge the two nodes of ``mrid`` if both its terminals are connected."""
        if len(ends.get(mrid, ())) != 2:
            return
        (a, a_on), (b, b_on) = ends[mrid]
        if a_on is not False and b_on is not False:
            low, high = sorted((find(a), find(b)))
            parent[high] = low

    for switches in SWITCHES:
        states = repo.query(switches).to_dataframe(
            mRID=F.mRID, open=F.open, normalOpen=F.normalOpen
        )
        for mrid, present, normal in zip(
            states.get("mRID", ()),
            states.get("open", ()),
            states.get("normalOpen", ()),
            strict=True,
        ):
            if (normal if present is None else present) is not True:
                join(mrid)

    lines = repo.query(L.ACLineSegments).to_dataframe(mRID=F.mRID, r=F.r, x=F.x)
    for mrid, r, x in zip(
        lines.get("mRID", ()), lines.get("r", ()), lines.get("x", ()), strict=True
    ):
        if r == 0 and x == 0:
            join(mrid)

    return {node: find(node) for node in parent}
