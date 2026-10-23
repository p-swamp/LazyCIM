"""Choose which part of a grid to draw.

A :class:`Selection` is a recipe, not a result: it is resolved against a graph
when applied, so one selection works on any graph. Build one with
:func:`containers`, :func:`around`, :func:`voltage` or :func:`from_query`, and
combine them with ``&`` (both), ``|`` (either) and ``-`` (the first but not the
second).

Objects may be given as mRID strings, as repository objects, or as a query,
which stands for every object it matches.

Examples
--------
>>> from lazycim.viz import select
>>> northern = select.containers("SUB-NORTH") & select.voltage(min_kv=300)
>>> northern.lift_attachments
True
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections import deque
from collections.abc import Callable, Iterable
from typing import Any

from lazycim.query import CIMQuery
from lazycim.viz.graph import GridGraph

__all__ = [
    "Selection",
    "around",
    "containers",
    "from_objects",
    "from_query",
    "voltage",
]


class Selection:
    """A way of choosing nodes, resolved against a graph when applied.

    Parameters
    ----------
    resolve : Callable[[GridGraph], set[str]]
        Returns the ids of the nodes to keep.
    lift_attachments : bool
        Whether applying it moves the equipment of dropped nodes onto the
        nearest kept node, instead of dropping it with them.
    """

    def __init__(
        self,
        resolve: Callable[[GridGraph], set[str]],
        *,
        lift_attachments: bool = False,
    ) -> None:
        self._resolve = resolve
        self.lift_attachments = lift_attachments

    def nodes(self, graph: GridGraph) -> set[str]:
        """The ids of the nodes this selection keeps."""
        return set(self._resolve(graph))

    def apply(self, graph: GridGraph) -> GridGraph:
        """The part of ``graph`` this selection keeps."""
        return graph.subgraph(self.nodes(graph), lift_attachments=self.lift_attachments)

    def _combine(
        self, other: object, operation: Callable[[set[str], set[str]], set[str]]
    ) -> Selection:
        if not isinstance(other, Selection):
            return NotImplemented
        return Selection(
            lambda graph: operation(self.nodes(graph), other.nodes(graph)),
            lift_attachments=self.lift_attachments or other.lift_attachments,
        )

    def __and__(self, other: object) -> Selection:
        return self._combine(other, set.intersection)

    def __or__(self, other: object) -> Selection:
        return self._combine(other, set.union)

    def __sub__(self, other: object) -> Selection:
        return self._combine(other, set.difference)


# ======================================================
# Identifying objects
# ======================================================


def _identifiers(items: Iterable[Any]) -> list[str]:
    """The mRIDs (or URIs) of strings, objects and queries, in order."""
    found: list[str] = []
    for item in items:
        if isinstance(item, str):
            found.append(item)
        elif isinstance(item, CIMQuery):
            found.extend(_identifiers(item.all()))
        elif isinstance(item, list | tuple | set | frozenset):
            found.extend(_identifiers(item))
        else:
            identifier = getattr(item, "mRID", None) or getattr(item, "uri", None)
            if not identifier:
                raise TypeError(f"Cannot tell which object {item!r} is.")
            found.append(identifier)
    return found


def _members(graph: GridGraph, identifiers: Iterable[str]) -> set[str]:
    found: set[str] = set()
    for identifier in identifiers:
        found |= graph.resolve(identifier)
    return found


# ======================================================
# Builders
# ======================================================


def containers(*objects: Any) -> Selection:
    """Everything inside the given containers.

    A container is a substation, voltage level, or sub-geographical or
    geographical region, given by mRID or as an object.
    """
    identifiers = _identifiers(objects)
    return Selection(lambda graph: _members(graph, identifiers))


def around(obj: Any, hops: int = 1) -> Selection:
    """An object and everything within ``hops`` branches of it.

    Parameters
    ----------
    obj : Any
        A node, branch, attachment or container, as an mRID or an object. A
        branch or container starts the search from every node it touches.
    hops : int
        How many branches to walk outward. Zero is the object alone.
    """
    if hops < 0:
        raise ValueError(f"hops must not be negative, got {hops}.")
    identifiers = _identifiers([obj])

    def resolve(graph: GridGraph) -> set[str]:
        reached = _members(graph, identifiers)
        frontier = set(reached)
        for _ in range(hops):
            frontier = {n for node in frontier for n in graph.neighbors(node)} - reached
            reached |= frontier
        return reached

    return Selection(resolve)


def voltage(
    min_kv: float | None = None,
    max_kv: float | None = None,
    *,
    lift_attachments: bool = True,
) -> Selection:
    """The nodes within a voltage range.

    Parameters
    ----------
    min_kv, max_kv : float | None
        Inclusive bounds in kV. Nodes of unknown voltage are never selected.
    lift_attachments : bool
        Move the loads, generators and shunts of the nodes left out onto the
        nearest node kept, so a distribution network behind a transformer still
        shows up as demand on the transmission bus. With ``False`` they are
        dropped with their nodes.

    Raises
    ------
    ValueError
        When ``min_kv`` is above ``max_kv``.
    """
    if min_kv is not None and max_kv is not None and min_kv > max_kv:
        raise ValueError(f"min_kv ({min_kv}) is above max_kv ({max_kv}).")

    def resolve(graph: GridGraph) -> set[str]:
        return {
            node.id
            for node in graph.nodes.values()
            if node.nominal_kv is not None
            and (min_kv is None or node.nominal_kv >= min_kv)
            and (max_kv is None or node.nominal_kv <= max_kv)
        }

    return Selection(resolve, lift_attachments=lift_attachments)


def from_objects(*objects: Any) -> Selection:
    """The given objects, plus whatever it takes to connect them.

    Each object stands for the nodes it touches. Pieces that are not already
    joined are linked by the shortest path through the grid, so the result is
    one connected picture. Pieces with no path between them, because they are
    in different islands, are kept as they are.
    """
    identifiers = _identifiers(objects)

    def resolve(graph: GridGraph) -> set[str]:
        return _connect(graph, _members(graph, identifiers))

    return Selection(resolve)


def from_query(query: Any) -> Selection:
    """The objects a query matches, plus whatever connects them.

    The same as :func:`from_objects`, for a ``CIMQuery`` or any iterable of
    objects.
    """
    return from_objects(query)


# ======================================================
# Connecting
# ======================================================


def _components(graph: GridGraph, nodes: set[str]) -> list[set[str]]:
    """The connected pieces of the subgraph on ``nodes``, in id order."""
    remaining = set(nodes)
    pieces: list[set[str]] = []
    while remaining:
        start = min(remaining)
        piece = {start}
        queue = deque([start])
        while queue:
            for neighbour in graph.neighbors(queue.popleft()):
                if neighbour in remaining and neighbour not in piece:
                    piece.add(neighbour)
                    queue.append(neighbour)
        remaining -= piece
        pieces.append(piece)
    return pieces


def _path_to_other(
    graph: GridGraph, piece: set[str], others: set[str]
) -> list[str] | None:
    """The shortest path from ``piece`` to any of ``others``, interior nodes only."""
    parents: dict[str, str | None] = {n: None for n in sorted(piece)}
    queue = deque(sorted(piece))
    while queue:
        current = queue.popleft()
        for neighbour in sorted(graph.neighbors(current)):
            if neighbour in parents:
                continue
            parents[neighbour] = current
            if neighbour in others:
                path = []
                step: str | None = parents[neighbour]
                while step is not None and step not in piece:
                    path.append(step)
                    step = parents[step]
                return path
            queue.append(neighbour)
    return None


def _connect(graph: GridGraph, seeds: set[str]) -> set[str]:
    """Add the shortest paths that join the pieces of ``seeds`` into one."""
    selected = set(seeds)
    stranded: set[frozenset[str]] = set()
    while True:
        pieces = [
            p for p in _components(graph, selected) if frozenset(p) not in stranded
        ]
        if len(pieces) < 2:
            return selected
        for piece in pieces:
            others = selected - piece
            path = _path_to_other(graph, piece, others)
            if path is not None:
                selected.update(path)
                break
            stranded.add(frozenset(piece))
        else:
            return selected
