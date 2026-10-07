"""Extracting and drawing the real Nordic44 grid.

Counts are exact because the corpus is pinned to a commit SHA.
"""

from __future__ import annotations

import pytest

from lazycim.viz.graph import GridGraph

pytestmark = pytest.mark.integration


@pytest.fixture
def topology(nordic44_repository) -> GridGraph:
    repo, _ = nordic44_repository
    return GridGraph.from_repository(repo)


def test_the_default_level_is_the_topological_node(topology):
    assert topology.level == "topological_node"
    assert len(topology.nodes) == 60


def test_every_line_and_transformer_becomes_a_branch(topology):
    kinds = [b.kind for b in topology.branches.values()]

    assert kinds.count("line") == 68
    assert kinds.count("transformer") == 12


def test_the_equipment_on_the_buses_is_attached(topology):
    kinds = [a.kind for a in topology.attachments.values()]

    assert kinds.count("generator") == 80
    assert kinds.count("load") == 48
    assert kinds.count("shunt") == 8


def test_voltage_levels_come_from_the_base_voltages(topology):
    assert topology.voltages() == [420.0, 300.0, 135.0]
    assert all(node.nominal_kv is not None for node in topology.nodes.values())


def test_every_node_knows_its_substation(topology):
    assert all(node.substation is not None for node in topology.nodes.values())


def test_the_substation_level_has_one_node_per_substation(nordic44_repository):
    repo, _ = nordic44_repository
    graph = GridGraph.from_repository(repo, level="substation")

    assert len(graph.nodes) == 44


def test_extraction_stays_within_a_bounded_number_of_queries(nordic44_repository):
    """Warm the ontology first: its discovery is a one-off cost."""
    repo, _ = nordic44_repository
    GridGraph.from_repository(repo, level="substation")

    with repo.measure() as work:
        GridGraph.from_repository(repo)

    assert work.queries < 40
