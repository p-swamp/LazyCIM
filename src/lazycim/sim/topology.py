"""Buses from node-breaker topology.

A CIM grid joins equipment at ConnectivityNodes and splits them with switches.
A simulator wants buses: the nodes that stay joined through the switches that
conduct now. Computing them here, rather than reading the TopologicalNodes of
the TP profile, keeps them right when a switch changes in the graph.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections import defaultdict
from typing import TYPE_CHECKING

from lazycim import F, L

if TYPE_CHECKING:
    from collections.abc import Iterable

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


def switch_states(repo: CIMRepository) -> dict[str, bool]:
    """Each switch's mRID to whether it is open.

    The present state wins over the normal one; a switch with neither is closed.
    """
    states: dict[str, bool] = {}
    for switches in SWITCHES:
        # Each class for its own objects only: Switch's subclasses include the
        # grounding switches, which never join two nodes.
        table = repo.query(switches, polymorphic=False).to_dataframe(
            mRID=F.mRID, open=F.open, normalOpen=F.normalOpen
        )
        for mrid, present, normal in zip(
            table.get("mRID", ()),
            table.get("open", ()),
            table.get("normalOpen", ()),
            strict=True,
        ):
            states[mrid] = (normal if present is None else present) is True
    return states


def connectivity_buses(
    repo: CIMRepository,
    terminals: pd.DataFrame | None = None,
    *,
    switches: bool = True,
    zero_impedance_lines: bool = True,
) -> dict[str, str]:
    """Group ConnectivityNodes into buses.

    A switch joins its two nodes unless it is open, taking the present state
    over the normal one, or either of its terminals is disconnected. So does a
    line with no impedance, which a simulator cannot take as a branch.

    Parameters
    ----------
    terminals : pd.DataFrame | None
        The result of :func:`terminal_table`, when the caller has it already.
    switches : bool
        Whether switches join nodes. With ``False`` they never do, so a caller
        that models them as branches gets a bus per node.
    zero_impedance_lines : bool
        Whether a line with no impedance joins its nodes. With ``False`` it never
        does, for a caller that models it as a switch, as a node-breaker model
        does.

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

    for mrid, is_open in switch_states(repo).items() if switches else ():
        if not is_open:
            join(mrid)

    if zero_impedance_lines:
        lines = repo.query(L.ACLineSegments).to_dataframe(mRID=F.mRID, r=F.r, x=F.x)
        for mrid, r, x in zip(
            lines.get("mRID", ()), lines.get("r", ()), lines.get("x", ()), strict=True
        ):
            if r == 0 and x == 0:
                join(mrid)

    return {node: find(node) for node in parent}


def reachable(start: str, links: Iterable[tuple[str, str]]) -> set[str]:
    """The buses joined to ``start`` through ``links``, ``start`` included.

    A simulator solves one connected grid: a part that no path joins to the
    slack bus makes its load flow singular, so a caller leaves it out.

    Parameters
    ----------
    start : str
        The bus to walk from, such as the slack bus.
    links : Iterable[tuple[str, str]]
        The two buses of each branch that carries current. Direction does not
        matter.

    Returns
    -------
    set[str]
        The buses reached.
    """
    joined: defaultdict[str, set[str]] = defaultdict(set)
    for a, b in links:
        joined[a].add(b)
        joined[b].add(a)

    reached, todo = {start}, [start]
    while todo:
        for other in joined[todo.pop()]:
            if other not in reached:
                reached.add(other)
                todo.append(other)
    return reached


def out_of_service_branches(
    repo: CIMRepository, terminals: pd.DataFrame | None = None
) -> list[str]:
    """The lines, transformers and switches that carry no current now.

    A switch is out when it is open, by the same rule as
    :func:`connectivity_buses`. Any of them is out when one of its terminals is
    disconnected.

    Returns
    -------
    list[str]
        The mRIDs, sorted.
    """
    if terminals is None:
        terminals = terminal_table(repo)
    out = {
        equipment
        for equipment, connected in zip(
            terminals["equipment"], terminals["connected"], strict=True
        )
        if connected is False
    }
    states = switch_states(repo)
    branches = set(states)
    for kind in (L.ACLineSegments, L.PowerTransformers):
        branches.update(repo.query(kind).to_dataframe(mRID=F.mRID).get("mRID", ()))
    out |= {mrid for mrid, is_open in states.items() if is_open}
    return sorted(out & branches)


def breakers_isolating(
    repo: CIMRepository,
    equipment: str,
    end: int,
    terminals: pd.DataFrame | None = None,
) -> list[str]:
    """The breakers that cut ``equipment`` off at one of its ends.

    Starting from the node at the end, the search crosses the closed switches
    that are not breakers, such as disconnectors, and collects the breakers it
    meets. It stops at a breaker, which already isolates what lies behind it,
    and at an open switch, which isolates it too.

    The breakers isolate the line only if nothing else is connected to the end:
    when the search meets any other conducting equipment (a busbar section, a
    machine, a load, a shunt, another line or transformer, a grounding
    switch), opening them would take that out too, and the end has no
    isolating breakers. Equipment whose terminal there is disconnected carries
    nothing and does not count.

    Parameters
    ----------
    equipment : str
        The mRID of the line or transformer.
    end : int
        The terminal's sequence number, 1 or 2 for a line.
    terminals : pd.DataFrame | None
        The result of :func:`terminal_table`, when the caller has it already.

    Returns
    -------
    list[str]
        The breakers' mRIDs, sorted; empty when the end is shared with other
        equipment, and the line has to be taken out by its terminal.

    Raises
    ------
    ValueError
        If ``equipment`` has no terminal numbered ``end``.
    """
    if terminals is None:
        terminals = terminal_table(repo)
    mine = terminals[
        (terminals["equipment"] == equipment) & (terminals["sequence"] == end)
    ]
    if mine.empty:
        raise ValueError(f"{equipment} has no terminal {end}")

    breakers = set(repo.query(L.Breakers).to_dataframe(mRID=F.mRID).get("mRID", ()))
    states = switch_states(repo)
    at: dict[str, list[tuple[str, bool | None]]] = defaultdict(list)
    ends: dict[str, list[tuple[str, bool | None]]] = defaultdict(list)
    for mrid, node, connected in zip(
        terminals["equipment"],
        terminals["node"],
        terminals["connected"],
        strict=True,
    ):
        at[node].append((mrid, connected))
        ends[mrid].append((node, connected))

    start = mine["node"].iloc[0]
    reached = {start}
    found: set[str] = set()
    todo = [start]
    while todo:
        for mrid, connected in at[todo.pop()]:
            if mrid == equipment:
                continue
            if mrid in breakers:
                found.add(mrid)
            elif mrid in states:
                # Only a closed switch with both terminals connected conducts.
                nodes = ends[mrid]
                if (
                    not states[mrid]
                    and len(nodes) == 2
                    and all(c is not False for _, c in nodes)
                ):
                    for other, _ in nodes:
                        if other not in reached:
                            reached.add(other)
                            todo.append(other)
            elif connected is not False:
                # Something else is fed from the end: opening the breakers
                # would take it out too, and the line would not be isolated.
                return []
    return sorted(found)
