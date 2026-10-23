"""Hand-built grids for the drawing tests, so none of them needs a repository."""

from __future__ import annotations

import pytest

from lazycim.viz.graph import (
    Attachment,
    Container,
    GridBranch,
    GridGraph,
    GridNode,
)


def node(
    node_id: str,
    kv: float | None,
    *,
    substation: str | None = None,
    voltage_level: str | None = None,
    region: str | None = None,
    level: str = "bus",
) -> GridNode:
    """A node, with the container chain a CGMES model would give it."""
    chain: list[Container] = []
    if voltage_level:
        chain.append(Container("VoltageLevel", voltage_level, voltage_level.upper()))
    if substation:
        chain.append(Container("Substation", substation, substation.upper()))
    if region:
        chain.append(Container("SubGeographicalRegion", region, region.upper()))
    return GridNode(
        id=node_id,
        name=node_id.upper(),
        level=level,
        nominal_kv=kv,
        containers=tuple(chain),
    )


@pytest.fixture
def small_grid() -> GridGraph:
    """A 420 kV ring A-B-C and a 132 kV feeder D-E behind a transformer at C.

    A load sits on D and E, a generator on A, and an open breaker joins B to a
    stub node F.
    """
    nodes = [
        node("A", 420, substation="s1", voltage_level="vl1", region="r1"),
        node("B", 420, substation="s2", voltage_level="vl2", region="r1"),
        node("C", 420, substation="s3", voltage_level="vl3", region="r2"),
        node("D", 132, substation="s3", voltage_level="vl4", region="r2"),
        node("E", 132, substation="s4", voltage_level="vl5", region="r2"),
        node("F", 420, substation="s2", voltage_level="vl2", region="r1"),
    ]
    branches = [
        GridBranch("AB", "A-B", "line", "ACLineSegment", ("A", "B"), 420),
        GridBranch("BC", "B-C", "line", "ACLineSegment", ("B", "C"), 420),
        GridBranch("CA", "C-A", "line", "ACLineSegment", ("C", "A"), 420),
        GridBranch("T1", "T1", "transformer", "PowerTransformer", ("C", "D"), 420),
        GridBranch("DE", "D-E", "line", "ACLineSegment", ("D", "E"), 132),
        GridBranch("BF", "BF", "switch", "Breaker", ("B", "F"), 420, closed=False),
    ]
    attachments = [
        Attachment("L1", "Load 1", "load", "ConformLoad", "D"),
        Attachment("G1", "Gen 1", "generator", "SynchronousMachine", "A"),
        Attachment("L2", "Load 2", "load", "ConformLoad", "E"),
    ]
    return GridGraph(
        level="bus",
        nodes={n.id: n for n in nodes},
        branches={b.id: b for b in branches},
        attachments={a.id: a for a in attachments},
    )


@pytest.fixture
def mini_repository(make_store):
    """A repository over the CGMES-shaped mini grid, with no ontology."""
    from lazycim import CIMRepository

    from ...fixtures.graphs import mini_grid_graph

    return CIMRepository(make_store(mini_grid_graph()))


@pytest.fixture
def mini_repository_with_ontology(make_store):
    """The mini grid with its class hierarchy declared."""
    from lazycim import CIMRepository

    from ...fixtures.graphs import mini_grid_graph

    return CIMRepository(make_store(mini_grid_graph(ontology=True)))


@pytest.fixture
def located_repository(make_store):
    """The mini grid with coordinates on its substations and two lines."""
    from lazycim import CIMRepository

    from ...fixtures.graphs import mini_grid_graph

    return CIMRepository(make_store(mini_grid_graph(locations=True)))


@pytest.fixture
def diagram_repository(make_store):
    """The mini grid with an overview diagram and a station diagram."""
    from lazycim import CIMRepository

    from ...fixtures.graphs import mini_grid_graph

    return CIMRepository(make_store(mini_grid_graph(diagrams=True)))


@pytest.fixture
def solved_repository(make_store):
    """The mini grid with state variables and a current limit."""
    from lazycim import CIMRepository

    from ...fixtures.graphs import mini_grid_graph

    return CIMRepository(make_store(mini_grid_graph(results=True)))


@pytest.fixture
def no_pyproj(monkeypatch):
    """Run as if the optional pyproj were not installed."""
    import builtins

    real_import = builtins.__import__

    def without(name, *args, **kwargs):
        if name.split(".")[0] == "pyproj":
            raise ImportError("pyproj is not installed (in this test)")
        return real_import(name, *args, **kwargs)

    monkeypatch.setattr(builtins, "__import__", without)
