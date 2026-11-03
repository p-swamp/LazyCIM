"""Automatic layouts for a :class:`~lazycim.viz.graph.GridGraph`.

Three methods, all reproducible: nothing here draws on global random state, and
the seed only breaks ties between nodes that would otherwise coincide.

``"stress"``
    Places nodes so that drawn distance follows hop distance. This is the
    Kamada-Kawai energy (``"kamada_kawai"`` is accepted as a name for it),
    minimised by stress majorization, which only needs numpy.
``"radial"``
    A tree grown outward from a root, one ring per hop, each subtree in its own
    sector. For radial distribution grids.
``"layered"``
    One row per voltage, highest on top, ordered to keep crossings down. For
    meshed transmission grids with a clear voltage hierarchy.

``"grid"``
    The stress layout, spread a little and snapped to whole cells, with nodes
    that land on the same cell moved to the nearest free one. Bars then line up
    in rows and columns, which is what a single-line diagram's router needs.

``"auto"`` picks ``"radial"`` for a forest of at least four nodes and ``"stress"``
otherwise.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
import zlib
from collections import deque
from collections.abc import Callable

import networkx as nx
import numpy as np

from lazycim.viz.graph import GridGraph
from lazycim.viz.layout.core import Layout, Point

__all__ = ["METHODS", "auto_layout", "choose_method", "complete_layout"]

METHODS: tuple[str, ...] = (
    "auto",
    "stress",
    "kamada_kawai",
    "radial",
    "layered",
    "grid",
)

#: Smallest forest worth a radial layout; a short chain reads better as a line.
_RADIAL_MINIMUM = 4

#: Gap, in hops, left between separate islands and between layered rows.
_ISLAND_GAP = 1.5
_LAYER_GAP = 1.5


def choose_method(graph: GridGraph) -> str:
    """The method ``"auto"`` would use: radial for forests, stress otherwise."""
    simple = _simple(graph)
    if len(simple) >= _RADIAL_MINIMUM and nx.is_forest(simple):
        return "radial"
    return "stress"


def auto_layout(
    graph: GridGraph,
    method: str = "auto",
    *,
    root: str | None = None,
    seed: int = 0,
) -> Layout:
    """Lay a graph out automatically.

    Parameters
    ----------
    graph : GridGraph
        The graph to place. Junctions of three-winding transformers get a
        position too, under the transformer's id.
    method : str
        One of :data:`METHODS`.
    root : str | None
        For ``"radial"``: a node, or a container whose busiest node becomes the
        centre. Defaults to the busiest node at the highest voltage.
    seed : int
        Breaks ties between coinciding nodes; the same seed always gives the
        same layout.

    Raises
    ------
    ValueError
        For an unknown method, or a ``root`` that is not in the graph.
    """
    if method not in METHODS:
        raise ValueError(f"Unknown layout method {method!r}; use one of {METHODS}.")
    if method == "auto":
        method = choose_method(graph)

    simple = _simple(graph)
    if len(simple) == 0:
        return Layout()

    if method == "layered":
        return Layout(_layered(graph, simple, seed))

    root_nodes = _root_candidates(graph, simple, root)

    if method == "grid":
        spread = _pack(simple, lambda component: _stress(component, seed))
        return Layout(_snap(spread))

    def place(component: nx.Graph) -> dict[str, Point]:
        if method == "radial":
            return _radial(component, _choose_root(component, root_nodes))
        return _stress(component, seed)

    return Layout(_pack(simple, place))


def complete_layout(
    graph: GridGraph,
    layout: Layout,
    *,
    method: str = "auto",
    seed: int = 0,
) -> Layout:
    """Fill in the nodes a layout has no position for.

    Nodes that have a position stay exactly where they are; the others are
    placed so that drawn distance follows hop distance to them, which puts a
    new node next to what it is joined to. Positions for ids that are not in
    the graph are dropped. The argument is not modified.

    Parameters
    ----------
    graph : GridGraph
        The graph about to be drawn.
    layout : Layout
        What is already placed, for example a hand-tuned sidecar.
    method : str
        Used for islands with nothing placed in them, and for the whole graph
        when ``layout`` is empty.
    seed : int
        As in :func:`auto_layout`.
    """
    simple = _simple(graph)
    known = {k: v for k, v in layout.positions.items() if k in simple}
    waypoints = {k: list(v) for k, v in layout.waypoints.items() if k in graph.branches}
    bars = {k: v for k, v in layout.bars.items() if k in simple}
    if not known:
        fresh = auto_layout(graph, method, seed=seed)
        fresh.waypoints = waypoints
        fresh.bars = bars
        return fresh

    unit = _unit_length(simple, known)
    positions: dict[str, Point] = dict(known)
    stranded: list[nx.Graph] = []

    for component in _components(simple):
        free = [n for n in sorted(component) if n not in known]
        if not free:
            continue
        if any(n in known for n in component):
            positions.update(_stress_fixed(component, known, unit, seed))
        else:
            stranded.append(component)

    for component in stranded:
        placed = auto_layout(
            graph.subgraph([n for n in component if n in graph.nodes]),
            method,
            seed=seed,
        )
        right = max(x for x, _ in positions.values()) + _ISLAND_GAP * unit
        left = min(x for x, _ in placed.positions.values())
        for key, (x, y) in placed.positions.items():
            positions[key] = (right + (x - left) * unit, y * unit)

    return Layout(positions, waypoints, bars, layout.projection)


# ======================================================
# Shared pieces
# ======================================================


def _simple(graph: GridGraph) -> nx.Graph:
    """The graph with parallel circuits merged, as the layouts see it."""
    return nx.Graph(graph.to_networkx())


def _components(simple: nx.Graph) -> list[nx.Graph]:
    """Connected pieces, biggest first, ties broken by their lowest id."""
    pieces = [simple.subgraph(c) for c in nx.connected_components(simple)]
    return sorted(pieces, key=lambda g: (-len(g), min(g)))


def _pack(
    simple: nx.Graph, place: Callable[[nx.Graph], dict[str, Point]]
) -> dict[str, Point]:
    """Lay each island out on its own and set them side by side.

    The biggest island keeps the coordinates it was given, so a radial layout's
    root stays at the origin; the others go to its right.
    """
    positions: dict[str, Point] = {}
    cursor: float | None = None
    middle = 0.0
    for component in _components(simple):
        local = place(component)
        xs = [x for x, _ in local.values()]
        ys = [y for _, y in local.values()]
        if cursor is None:
            shift_x = shift_y = 0.0
            middle = (min(ys) + max(ys)) / 2
        else:
            shift_x = cursor + _ISLAND_GAP - min(xs)
            shift_y = middle - (min(ys) + max(ys)) / 2
        positions.update({k: (x + shift_x, y + shift_y) for k, (x, y) in local.items()})
        cursor = max(xs) + shift_x
    return positions


def _unit_length(simple: nx.Graph, known: dict[str, Point]) -> float:
    """Typical drawn length of a branch between two placed nodes, else 1."""
    lengths = [
        math.dist(known[a], known[b])
        for a, b in simple.edges
        if a in known and b in known and known[a] != known[b]
    ]
    return float(np.median(lengths)) if lengths else 1.0


def _root_candidates(
    graph: GridGraph, simple: nx.Graph, root: str | None
) -> set[str] | None:
    if root is None:
        return None
    found = graph.resolve(root) or ({root} if root in simple else set())
    if not found:
        raise ValueError(f"The radial root {root!r} is not in the graph.")
    return found


def _choose_root(component: nx.Graph, candidates: set[str] | None) -> str:
    """The busiest node at the highest voltage, among the candidates if given."""
    pool = [n for n in component if candidates is None or n in candidates]
    if not pool:
        pool = list(component)

    def key(node: str) -> tuple[float, int, str]:
        kv = component.nodes[node].get("kv")
        return (-(kv if kv is not None else -1.0), -component.degree(node), node)

    return min(pool, key=key)


# ======================================================
# Grid
# ======================================================

#: How much the stress layout is spread before snapping, so that neighbours
#: rarely land on one cell.
_GRID_SPREAD = 1.6


def _snap(positions: dict[str, Point]) -> dict[str, Point]:
    """Snap positions to whole cells; a taken cell sends a node to the nearest free one."""
    taken: set[tuple[int, int]] = set()
    snapped: dict[str, Point] = {}
    for node_id in sorted(positions):
        x, y = positions[node_id]
        cell = (round(x * _GRID_SPREAD), round(y * _GRID_SPREAD))
        radius = 0
        while True:
            options = sorted(
                (
                    (cell[0] + dx, cell[1] + dy)
                    for dx in range(-radius, radius + 1)
                    for dy in range(-radius, radius + 1)
                    if max(abs(dx), abs(dy)) == radius
                ),
                key=lambda c: (abs(c[0] - cell[0]) + abs(c[1] - cell[1]), c),
            )
            free = next((c for c in options if c not in taken), None)
            if free is not None:
                break
            radius += 1
        taken.add(free)
        snapped[node_id] = (float(free[0]), float(free[1]))
    return snapped


# ======================================================
# Stress
# ======================================================

_STRESS_ITERATIONS = 300
#: Above this many nodes an island is laid out by sparse stress: every pair's
#: distance costs n^2 memory and n^3 time, which a full transmission model
#: cannot afford.
_DENSE_LIMIT = 300
#: How many pivots stand in for all pairs in sparse stress.
_PIVOTS = 100
#: Stop once an iteration lowers the stress by less than this share of it.
_STRESS_TOLERANCE = 1e-5


def _island_rng(seed: int, component: nx.Graph) -> np.random.Generator:
    """A generator for one island, from the seed and the island's own nodes.

    One shared generator would make an island's layout depend on how many
    numbers the islands before it drew: editing one would move the others.
    """
    return np.random.default_rng([seed, zlib.crc32(min(component).encode("utf-8"))])


class _Adjacency:
    """An island's edges as index arrays, both ways, grouped by the node reached."""

    def __init__(self, component: nx.Graph, order: list[str]) -> None:
        self.index = {node: i for i, node in enumerate(order)}
        self.size = len(order)
        edges = np.array(
            [(self.index[a], self.index[b]) for a, b in component.edges if a != b],
            dtype=np.int64,
        ).reshape(-1, 2)
        heads = np.concatenate([edges[:, 1], edges[:, 0]])
        tails = np.concatenate([edges[:, 0], edges[:, 1]])
        by_head = np.argsort(heads, kind="stable")
        self.tails = tails[by_head]
        self.reached, self.starts = np.unique(heads[by_head], return_index=True)


def _hop_matrix(
    component: nx.Graph,
    order: list[str],
    sources: list[str] | None = None,
    adjacency: _Adjacency | None = None,
) -> np.ndarray:
    """Hops from each source (every node by default) to every node, in ``order``.

    A breadth-first search from all the sources at once, a level at a time, in
    numpy: each level ORs, for every node, the frontiers of its neighbours.
    """
    adjacency = adjacency or _Adjacency(component, order)
    rows = [adjacency.index[s] for s in (order if sources is None else sources)]
    reached, starts, tails = adjacency.reached, adjacency.starts, adjacency.tails

    distances = np.full((len(rows), len(order)), -1.0)
    frontier = np.zeros((len(order), len(rows)), dtype=np.uint8)  # node x source
    frontier[rows, np.arange(len(rows))] = 1
    seen = frontier.astype(bool)
    distances[np.arange(len(rows)), rows] = 0.0
    level = 0
    while frontier.any() and len(tails):
        level += 1
        grown = np.zeros_like(frontier)
        grown[reached] = np.maximum.reduceat(frontier[tails], starts, axis=0)
        new = grown.astype(bool) & ~seen
        if not new.any():
            break
        distances[new.T] = level
        seen |= new
        frontier = new.astype(np.uint8)
    return distances


def _classical_start(distances: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Torgerson's classical scaling, a deterministic and usually good start."""
    squared = distances**2
    # Double centring by row and column means: what J D J computes, in n^2.
    gram = -0.5 * (
        squared
        - squared.mean(axis=0)[None, :]
        - squared.mean(axis=1)[:, None]
        + squared.mean()
    )
    values, vectors = np.linalg.eigh(gram)
    top = np.argsort(values)[::-1][:2]
    scale = np.sqrt(np.clip(values[top], 0.0, None))
    # An eigenvector's sign is arbitrary, and LAPACK builds differ on it: fix it,
    # so one seed gives one layout on every machine, not its mirror image.
    start = _fix_signs(vectors[:, top] * scale)
    # Tiny jitter, so a path or a symmetric star does not start exactly flat or
    # stack nodes on one point.
    return start + rng.normal(scale=1e-3, size=start.shape)


def _separation(positions: np.ndarray) -> np.ndarray:
    """Pairwise drawn distances, through the Gram matrix: n x n, not n x n x 2."""
    squared = np.einsum("ij,ij->i", positions, positions)
    gram = squared[:, None] + squared[None, :] - 2.0 * positions @ positions.T
    return np.sqrt(np.maximum(gram, 0.0))


def _stress_value(
    separation: np.ndarray, distances: np.ndarray, weights: np.ndarray
) -> float:
    return float((weights * (separation - distances) ** 2).sum() / 2.0)


def _stress_step(
    positions: np.ndarray,
    distances: np.ndarray,
    weights: np.ndarray,
    solve: Callable[[np.ndarray], np.ndarray],
) -> tuple[np.ndarray, float]:
    """One majorisation step, and the stress of the positions it started from."""
    separation = _separation(positions)
    stress = _stress_value(separation, distances, weights)
    np.fill_diagonal(separation, 1.0)
    ratio = -weights * distances / np.maximum(separation, 1e-9)
    np.fill_diagonal(ratio, 0.0)
    np.fill_diagonal(ratio, -ratio.sum(axis=1))
    return solve(ratio @ positions), stress


def _settled(before: float, after: float) -> bool:
    """Whether a step lowered the stress by too little to go on; never the first."""
    return math.isfinite(before) and before - after <= _STRESS_TOLERANCE * max(
        before, 1e-12
    )


def _weights(distances: np.ndarray) -> np.ndarray:
    with np.errstate(divide="ignore"):
        weights = np.where(distances > 0, 1.0 / np.maximum(distances, 1e-9) ** 2, 0.0)
    return weights


def _laplacian(weights: np.ndarray) -> np.ndarray:
    return np.diag(weights.sum(axis=1)) - weights


def _stress(component: nx.Graph, seed: int) -> dict[str, Point]:
    order = sorted(component)
    if len(order) == 1:
        return {order[0]: (0.0, 0.0)}
    if len(order) == 2:
        return {order[0]: (-0.5, 0.0), order[1]: (0.5, 0.0)}
    if len(order) > _DENSE_LIMIT:
        return _sparse_stress(component, order, seed)

    distances = _hop_matrix(component, order)
    weights = _weights(distances)
    laplacian = _laplacian(weights)
    # The Laplacian is singular (any shift solves it), so pin the first node and
    # invert the rest once: a fraction of what a pseudo-inverse's SVD costs.
    reduced = np.linalg.inv(laplacian[1:, 1:])

    def solve(rhs: np.ndarray) -> np.ndarray:
        solved = np.zeros_like(rhs)
        solved[1:] = reduced @ rhs[1:]
        return solved - solved.mean(axis=0)

    positions = _classical_start(distances, _island_rng(seed, component))
    before = math.inf
    for _ in range(_STRESS_ITERATIONS):
        updated, stress = _stress_step(positions, distances, weights, solve)
        positions = updated
        if _settled(before, stress):
            break
        before = stress

    return {
        node: (float(x), float(y))
        for node, (x, y) in zip(order, positions, strict=True)
    }


def _fix_signs(vectors: np.ndarray) -> np.ndarray:
    """Each column with its largest entry positive: one answer on every machine."""
    largest = np.argmax(np.abs(vectors), axis=0)
    return vectors * np.where(
        vectors[largest, np.arange(vectors.shape[1])] < 0, -1.0, 1.0
    )


def _choose_pivots(
    component: nx.Graph, order: list[str], k: int, rng: np.random.Generator
) -> tuple[list[int], np.ndarray]:
    """Max-min pivots: each the node furthest from those chosen so far.

    Returns the pivots' indices in ``order`` and their hops to every node.
    """
    adjacency = _Adjacency(component, order)
    first = int(rng.integers(len(order)))
    pivots = [first]
    rows = [_hop_matrix(component, order, [order[first]], adjacency)[0]]
    nearest = rows[0].copy()
    while len(pivots) < min(k, len(order)):
        nxt = int(np.argmax(nearest))
        if nearest[nxt] <= 0:
            break
        pivots.append(nxt)
        rows.append(_hop_matrix(component, order, [order[nxt]], adjacency)[0])
        nearest = np.minimum(nearest, rows[-1])
    return pivots, np.array(rows)


def _pivot_start(hops: np.ndarray, rng: np.random.Generator) -> np.ndarray:
    """Pivot MDS (Brandes and Pich): classical scaling on the pivots' distances."""
    squared = hops**2
    centred = (
        squared
        - squared.mean(axis=0)[None, :]
        - squared.mean(axis=1)[:, None]
        + squared.mean()
    )
    values, vectors = np.linalg.eigh(centred @ centred.T)  # k x k only
    top = np.argsort(values)[::-1][:2]
    start = (
        -0.5
        * centred.T
        @ vectors[:, top]
        / np.sqrt(np.maximum(values[top], 1e-12)) ** 0.5
    )
    start = _fix_signs(start)
    return start + rng.normal(scale=1e-3, size=start.shape)


def _sparse_stress(
    component: nx.Graph, order: list[str], seed: int
) -> dict[str, Point]:
    """Sparse stress (Ortmann, Klimenta and Brandes, 2016).

    Each node is pulled towards its neighbours at one hop, and towards every
    pivot at its hop distance, weighted by how many nodes that pivot stands
    for. Memory and time per iteration grow with n times the pivots, not n^2.
    """
    rng = _island_rng(seed, component)
    n = len(order)
    index = {node: i for i, node in enumerate(order)}
    pivots, hops = _choose_pivots(component, order, _PIVOTS, rng)

    # The nodes each pivot stands for: those nearer to it than to any other.
    region = np.argmin(hops, axis=0)
    share = np.bincount(region, minlength=len(pivots)).astype(float)

    edges = np.array(
        [(index[a], index[b]) for a, b in component.edges if a != b], dtype=np.int64
    ).reshape(-1, 2)
    own = [np.concatenate([edges[:, 0], edges[:, 1]])]
    other = [np.concatenate([edges[:, 1], edges[:, 0]])]
    wanted = [np.ones(2 * len(edges))]
    weight = [np.ones(2 * len(edges))]
    for p, pivot in enumerate(pivots):
        far = np.flatnonzero(hops[p] > 1)  # neighbours are already edges
        own.append(far)
        other.append(np.full(len(far), pivot))
        wanted.append(hops[p][far])
        weight.append(share[p] / hops[p][far] ** 2)
    i, j = np.concatenate(own), np.concatenate(other)
    d, w = np.concatenate(wanted), np.concatenate(weight)
    total = np.bincount(i, weights=w, minlength=n)

    positions = _pivot_start(hops, rng)
    before = math.inf
    for _ in range(_STRESS_ITERATIONS):
        apart = positions[i] - positions[j]
        drawn = np.maximum(np.hypot(apart[:, 0], apart[:, 1]), 1e-9)
        stress = float((w * (drawn - d) ** 2).sum())
        if _settled(before, stress):
            break
        before = stress
        target = positions[j] + apart * (d / drawn)[:, None]
        positions = (
            np.column_stack(
                [
                    np.bincount(i, weights=w * target[:, 0], minlength=n),
                    np.bincount(i, weights=w * target[:, 1], minlength=n),
                ]
            )
            / np.maximum(total, 1e-12)[:, None]
        )
    positions -= positions.mean(axis=0)
    return {
        node: (float(x), float(y))
        for node, (x, y) in zip(order, positions, strict=True)
    }


def _stress_fixed(
    component: nx.Graph,
    known: dict[str, Point],
    unit: float,
    seed: int,
) -> dict[str, Point]:
    """Place the free nodes of an island around the ones that are already fixed."""
    rng = _island_rng(seed, component)
    order = sorted(component)
    fixed = [i for i, n in enumerate(order) if n in known]
    free = [i for i, n in enumerate(order) if n not in known]

    distances = _hop_matrix(component, order) * unit
    weights = _weights(distances)
    laplacian = _laplacian(weights)

    positions = np.zeros((len(order), 2))
    for i in fixed:
        positions[i] = known[order[i]]
    anchors = positions[fixed].mean(axis=0)
    for i in free:
        placed = [known[n] for n in component.neighbors(order[i]) if n in known]
        positions[i] = np.mean(placed, axis=0) if placed else anchors
    positions[free] += rng.normal(scale=0.05 * unit, size=(len(free), 2))

    # Factored once: the fixed nodes never move, so the system never changes.
    v_free = np.linalg.inv(laplacian[np.ix_(free, free)])
    v_fixed = laplacian[np.ix_(free, fixed)]
    x_fixed = positions[fixed]

    def solve(rhs: np.ndarray) -> np.ndarray:
        result = positions.copy()
        result[free] = v_free @ (rhs[free] - v_fixed @ x_fixed)
        return result

    before = math.inf
    for _ in range(_STRESS_ITERATIONS):
        updated, stress = _stress_step(positions, distances, weights, solve)
        positions = updated
        if _settled(before, stress):
            break
        before = stress

    return {order[i]: (float(positions[i][0]), float(positions[i][1])) for i in free}


# ======================================================
# Radial
# ======================================================


def _radial(component: nx.Graph, root: str) -> dict[str, Point]:
    """Rings by hop count, with each subtree in a sector sized by its leaves."""
    parent: dict[str, str | None] = {root: None}
    children: dict[str, list[str]] = {root: []}
    depth = {root: 0}
    queue = deque([root])
    while queue:
        current = queue.popleft()
        for neighbour in sorted(component.neighbors(current)):
            if neighbour in parent:
                continue
            parent[neighbour] = current
            depth[neighbour] = depth[current] + 1
            children[current].append(neighbour)
            children[neighbour] = []
            queue.append(neighbour)

    leaves: dict[str, int] = {}
    for node in sorted(depth, key=lambda n: depth[n], reverse=True):
        leaves[node] = max(1, sum(leaves[c] for c in children[node]))

    positions: dict[str, Point] = {root: (0.0, 0.0)}
    sectors = {root: (0.0, 2 * math.pi)}
    queue = deque([root])
    while queue:
        current = queue.popleft()
        start, end = sectors[current]
        total = sum(leaves[c] for c in children[current])
        cursor = start
        for child in children[current]:
            width = (end - start) * leaves[child] / total
            sectors[child] = (cursor, cursor + width)
            angle = cursor + width / 2
            radius = float(depth[child])
            positions[child] = (radius * math.cos(angle), radius * math.sin(angle))
            cursor += width
            queue.append(child)
    return positions


# ======================================================
# Layered
# ======================================================

_SWEEPS = 6


def _layers(graph: GridGraph, simple: nx.Graph) -> dict[str, int]:
    """A row index per real node: voltage rank, highest first."""
    rank = {kv: i for i, kv in enumerate(graph.voltages())}
    layer: dict[str, int] = {}
    for node_id, node in graph.nodes.items():
        if node.nominal_kv is not None:
            layer[node_id] = rank[float(node.nominal_kv)]

    unknown = sorted(n for n in graph.nodes if n not in layer)
    progressed = True
    while unknown and progressed:
        progressed = False
        for node_id in list(unknown):
            known = sorted(n for n in simple.neighbors(node_id) if n in layer)
            if known:
                layer[node_id] = layer[known[0]]
                unknown.remove(node_id)
                progressed = True
    bottom = len(rank)
    for node_id in unknown:
        layer[node_id] = bottom
    return layer


def _layered(graph: GridGraph, simple: nx.Graph, seed: int) -> dict[str, Point]:
    layer = _layers(graph, simple)
    start = _pack(simple, lambda component: _stress(component, seed))

    rows: dict[int, list[str]] = {}
    for node_id in sorted(layer):
        rows.setdefault(layer[node_id], []).append(node_id)
    for row in rows.values():
        row.sort(key=lambda n: (start[n][0], n))

    width = max(len(row) for row in rows.values()) - 1
    x = _spread(rows, width)

    ordered = sorted(rows)
    for _ in range(_SWEEPS):
        for sweep in (ordered, ordered[::-1]):
            for index in sweep:
                row = rows[index]
                row.sort(key=lambda n: (_barycentre(simple, n, layer, x), x[n], n))
                x.update(_spread({index: row}, width))

    top = max(ordered)
    positions: dict[str, Point] = {
        n: (x[n], (top - layer[n]) * _LAYER_GAP) for n in layer
    }
    for node_id in simple.nodes:
        if node_id not in positions:  # the junction of a three-winding transformer
            around = [positions[n] for n in simple.neighbors(node_id)]
            positions[node_id] = (
                float(np.mean([p[0] for p in around])),
                float(np.mean([p[1] for p in around])),
            )
    return positions


def _spread(rows: dict[int, list[str]], width: int) -> dict[str, float]:
    """Space each row's nodes evenly across the full width, in their order."""
    placed: dict[str, float] = {}
    for row in rows.values():
        if len(row) == 1:
            placed[row[0]] = width / 2
            continue
        step = width / (len(row) - 1)
        placed.update({n: i * step for i, n in enumerate(row)})
    return placed


def _barycentre(
    simple: nx.Graph, node: str, layer: dict[str, int], x: dict[str, float]
) -> float:
    """Mean x of the neighbours on other rows, or the node's own x if it has none."""
    others = [
        x[n] for n in simple.neighbors(node) if n in layer and layer[n] != layer[node]
    ]
    return float(np.mean(others)) if others else x[node]
