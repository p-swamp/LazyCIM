"""Place several nodes that belong at the same spot.

A substation is drawn as one point in a map or a diagram, but at bus level it
holds several nodes. They are set on a small circle around that point, highest
voltage first, so each stays visible and a lone node sits exactly on it.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections import defaultdict

from lazycim.viz.graph import GridGraph
from lazycim.viz.layout.core import Point

__all__ = ["spread_shared"]

#: How far apart nodes sharing a point are set, as a fraction of the larger
#: side of everything placed.
_SPREAD = 0.012


def spread_shared(graph: GridGraph, anchors: dict[str, Point]) -> dict[str, Point]:
    """Give every node a position, moving apart those with the same anchor.

    Parameters
    ----------
    graph : GridGraph
        For the voltages that order the nodes around a shared point.
    anchors : dict[str, tuple[float, float]]
        Where each node belongs, by node id. Several nodes may share one.

    Returns
    -------
    dict[str, tuple[float, float]]
        A node alone at its anchor keeps it exactly; nodes sharing one are
        spread on a circle whose radius is a small share of the extent of all anchors.
    """
    if not anchors:
        return {}

    xs = [x for x, _ in anchors.values()]
    ys = [y for _, y in anchors.values()]
    radius = _SPREAD * max(max(xs) - min(xs), max(ys) - min(ys), 1e-9)

    sharing: dict[Point, list[str]] = defaultdict(list)
    for node_id, anchor in anchors.items():
        sharing[anchor].append(node_id)

    positions: dict[str, Point] = {}
    for anchor, members in sharing.items():
        members.sort(key=lambda n: (-(graph.nodes[n].nominal_kv or 0.0), n))
        if len(members) == 1:
            positions[members[0]] = anchor
            continue
        for index, node_id in enumerate(members):
            angle = 2 * math.pi * index / len(members) + math.pi / 2
            positions[node_id] = (
                anchor[0] + radius * math.cos(angle),
                anchor[1] + radius * math.sin(angle),
            )
    return positions
