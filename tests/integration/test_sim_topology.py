"""Computed buses against the TopologicalNodes the demo grids carry."""

from __future__ import annotations

from collections import defaultdict

import pytest

from lazycim import F, L
from lazycim.demo import load_nordic44, load_svedala
from lazycim.sim.topology import connectivity_buses

pytestmark = pytest.mark.integration


def _nodes_per_bus(repo):
    """Each computed bus with the TopologicalNodes of its ConnectivityNodes.

    A terminal with no TopologicalNode, a disconnected one, is left out.
    """
    buses = connectivity_buses(repo)
    terminals = repo.query(L.Terminals).to_dataframe(
        node=F.ConnectivityNode.mRID, topological=F.TopologicalNode.mRID
    )
    found = defaultdict(set)
    for node, topological in zip(
        terminals["node"], terminals["topological"], strict=True
    ):
        if topological:
            found[buses[node]].add(topological)

    return found


def test_nordic44_buses_are_its_topological_nodes():
    """One bus per node, apart from the buses whose terminals are all
    disconnected, which the TP leaves with no node at all, and the one where a
    zero-impedance line joins two nodes the TP keeps apart."""
    found = _nodes_per_bus(load_nordic44())

    owners = defaultdict(int)
    for topological in found.values():
        for node in topological:
            owners[node] += 1

    assert sorted(len(topological) for topological in found.values()) == [1] * 45 + [2]
    assert set(owners.values()) == {1}
    assert len(owners) == len(found) + 1


def test_svedala_buses_never_split_a_topological_node():
    """The TP keeps the bays behind some closed disconnectors as nodes of their
    own, so a bus may hold several; a node must never be in two buses."""
    found = _nodes_per_bus(load_svedala())

    owners = defaultdict(int)
    for topological in found.values():
        for node in topological:
            owners[node] += 1

    assert len(owners) == 237
    assert set(owners.values()) == {1}
    assert len(found) == 195
