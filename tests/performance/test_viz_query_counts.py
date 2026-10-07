"""How many SPARQL queries drawing a grid costs, as the grid grows.

Extraction reads the model with bulk projections, so its cost must depend on how
many kinds of equipment there are and never on how many objects.
"""

from lazycim.viz.graph import GridGraph

from ..fixtures.graphs import CIM

SMALL = 4
LARGE = 24


def extraction_cost(synthetic_repository, n_lines: int, level: str) -> int:
    repo, store = synthetic_repository(n_lines, default_namespace=CIM)
    store.reset_counts()
    graph = GridGraph.from_repository(repo, level=level)
    assert len(graph.branches) == n_lines
    return store.query_count


def test_extraction_costs_the_same_at_any_size(synthetic_repository):
    small = extraction_cost(synthetic_repository, SMALL, "connectivity_node")
    large = extraction_cost(synthetic_repository, LARGE, "connectivity_node")

    assert small == large


def test_extraction_reads_objects_in_batches(synthetic_repository):
    """Instance and plan queries are the ones a per-object loop would multiply.

    Ontology queries are one-off discovery and are left out of the count.
    """
    repo, _ = synthetic_repository(LARGE, default_namespace=CIM)

    GridGraph.from_repository(repo, level="connectivity_node")

    assert repo.stats.by_kind["instance"] + repo.stats.by_kind["plan"] <= 12
