"""An automatic layout of a transmission-sized grid finishes in reasonable time.

A timing test, so its bound is generous: it is there to catch a return to
dense all-pairs stress, which took over a minute at 1,500 nodes and could not
run at 10,000 at all, not to measure a few per cent.
"""

from __future__ import annotations

import time

import pytest

from lazycim.viz.graph import GridBranch, GridGraph, GridNode
from lazycim.viz.layout.auto import auto_layout

pytestmark = pytest.mark.slow


def mesh(side: int) -> GridGraph:
    ids = [f"n{r}_{c}" for r in range(side) for c in range(side)]
    pairs = [
        (f"n{r}_{c}", f"n{r}_{c + 1}") for r in range(side) for c in range(side - 1)
    ]
    pairs += [
        (f"n{r}_{c}", f"n{r + 1}_{c}") for r in range(side - 1) for c in range(side)
    ]
    pairs += [(f"n{r}_{r}", f"n{side - 1 - r}_{r}") for r in range(0, side // 2, 7)]
    return GridGraph(
        "bus",
        {n: GridNode(n, n, "bus", 420.0) for n in ids},
        {
            f"{a}-{b}": GridBranch(f"{a}-{b}", "", "line", "ACLineSegment", (a, b))
            for a, b in pairs
        },
        {},
    )


def test_three_thousand_buses_are_laid_out_in_well_under_a_minute():
    graph = mesh(55)  # 3,025 buses

    start = time.perf_counter()
    layout = auto_layout(graph, "stress")
    seconds = time.perf_counter() - start

    assert len(layout) == len(graph.nodes)
    assert seconds < 30.0, f"took {seconds:.1f} s"
