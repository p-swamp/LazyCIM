"""The grid as plain data: nodes, branches and what hangs off the nodes.

A :class:`GridGraph` is what every drawing starts from. It holds no reference to
a repository, so it can be built by hand, selected, laid out and drawn without
touching one. :meth:`GridGraph.from_repository` extracts it from a model.

Examples
--------
>>> from lazycim.viz.graph import GridBranch, GridGraph, GridNode
>>> nodes = {n: GridNode(n, n, "bus", 420.0) for n in ("a", "b")}
>>> line = GridBranch("ab", "A-B", "line", "ACLineSegment", ("a", "b"), 420.0)
>>> graph = GridGraph("bus", nodes, {"ab": line}, {})
>>> graph.neighbors("a")
{'b'}
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections import deque
from collections.abc import Iterable
from dataclasses import dataclass, field, replace
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    import networkx as nx

    from lazycim.repository import CIMRepository

__all__ = [
    "ATTACHMENT_KINDS",
    "BRANCH_KINDS",
    "LEVEL_CLASSES",
    "LEVEL_NAMES",
    "Attachment",
    "Container",
    "GridBranch",
    "GridGraph",
    "GridNode",
    "level_name",
]

#: What a node can stand for, and the CIM class that is: the electrical bus
#: (``TopologicalNode``), the connectivity node of node-breaker detail
#: (``ConnectivityNode``), or a whole substation.
LEVEL_CLASSES: dict[str, str] = {
    "bus": "TopologicalNode",
    "node": "ConnectivityNode",
    "substation": "Substation",
}
LEVEL_NAMES: tuple[str, ...] = tuple(LEVEL_CLASSES)


def level_name(level: Any) -> str:
    """The name of a level given by name or by its CIM class, such as ``L.Substation``.

    Raises
    ------
    ValueError
        For anything that is not a level; the message lists the levels.
    """
    if isinstance(level, str) and level in LEVEL_CLASSES:
        return level
    by_class = {cls: name for name, cls in LEVEL_CLASSES.items()}
    name = by_class.get(getattr(level, "class_name", None) or "")
    if name is not None:
        return name
    choices = ", ".join(f"{name!r} (L.{cls})" for name, cls in LEVEL_CLASSES.items())
    raise ValueError(f"Unknown level {level!r}; use 'auto' or one of {choices}.")


BRANCH_KINDS: tuple[str, ...] = (
    "line",
    "transformer",
    "switch",
    "series_compensator",
)
ATTACHMENT_KINDS: tuple[str, ...] = ("load", "generator", "shunt")


@dataclass(frozen=True)
class Container:
    """A CIM container a node sits in, such as a substation or a voltage level."""

    kind: str
    id: str
    name: str


@dataclass(frozen=True)
class GridNode:
    """A point where equipment meets.

    Attributes
    ----------
    id : str
        The mRID, or the URI when the object has none.
    name : str
        Display name; the id when the model gives none.
    level : str
        The level this node was extracted at; one of :data:`LEVEL_NAMES`.
    nominal_kv : float | None
        Nominal voltage in kV, when the model gives one.
    containers : tuple[Container, ...]
        Innermost first: voltage level, substation, sub-region, region.
    """

    id: str
    name: str
    level: str
    nominal_kv: float | None = None
    containers: tuple[Container, ...] = ()

    def container(self, kind: str) -> Container | None:
        """The enclosing container of one kind, if the model gives it."""
        return next((c for c in self.containers if c.kind == kind), None)

    @property
    def substation(self) -> Container | None:
        """The enclosing substation, if any."""
        return self.container("Substation")

    @property
    def voltage_level(self) -> Container | None:
        """The enclosing voltage level, if any."""
        return self.container("VoltageLevel")


@dataclass(frozen=True)
class GridBranch:
    """Equipment joining two or more nodes.

    Attributes
    ----------
    kind : str
        One of :data:`BRANCH_KINDS`.
    class_name : str
        The concrete CIM class, for example ``"ACLineSegment"``.
    nodes : tuple[str, ...]
        Node ids, in terminal order. More than two for a three-winding
        transformer.
    nominal_kv : float | None
        The highest voltage the branch connects.
    closed : bool | None
        For a switch: whether it is closed. ``None`` when not a switch, or when
        the model does not say.
    in_service : bool
        Whether the equipment is in service.
    """

    id: str
    name: str
    kind: str
    class_name: str
    nodes: tuple[str, ...]
    nominal_kv: float | None = None
    closed: bool | None = None
    in_service: bool = True

    def __post_init__(self) -> None:
        if self.kind not in BRANCH_KINDS:
            raise ValueError(f"Unknown branch kind {self.kind!r}; use {BRANCH_KINDS}.")
        if len(self.nodes) < 2:
            raise ValueError(f"Branch {self.id!r} needs at least two nodes.")


@dataclass(frozen=True)
class Attachment:
    """Equipment on a single node: a load, a generator or a shunt.

    ``lifted_from`` names the node it originally sat on when a voltage filter
    collapsed that node into this one.
    """

    id: str
    name: str
    kind: str
    class_name: str
    node: str
    in_service: bool = True
    lifted_from: str | None = None

    def __post_init__(self) -> None:
        if self.kind not in ATTACHMENT_KINDS:
            raise ValueError(
                f"Unknown attachment kind {self.kind!r}; use {ATTACHMENT_KINDS}."
            )


@dataclass(frozen=True, eq=False)
class GridGraph:
    """Nodes, the branches between them, and the attachments on them.

    Treat it as immutable: selecting returns a new graph.
    """

    level: str
    nodes: dict[str, GridNode]
    branches: dict[str, GridBranch]
    attachments: dict[str, Attachment]
    _by_node: dict[str, list[GridBranch]] = field(
        init=False, repr=False, default_factory=dict
    )

    def __post_init__(self) -> None:
        index: dict[str, list[GridBranch]] = {}
        for branch in self.branches.values():
            for node_id in branch.nodes:
                index.setdefault(node_id, []).append(branch)
        object.__setattr__(self, "_by_node", index)

    def __len__(self) -> int:
        return len(self.nodes)

    # ------------------------------------------------------
    # Construction
    # ------------------------------------------------------

    @classmethod
    def from_repository(
        cls,
        repo: CIMRepository,
        level: Any = "auto",
        *,
        among: tuple[str, ...] | None = None,
    ) -> GridGraph:
        """Extract the grid from a repository.

        Parameters
        ----------
        repo : CIMRepository
            The model to read.
        level : str | CIMClass
            What a node stands for: ``"bus"`` (``L.TopologicalNode``), ``"node"``
            (``L.ConnectivityNode``) or ``"substation"`` (``L.Substation``),
            by name or by class. ``"auto"`` takes buses when the model has
            them, else connectivity nodes.
        among : tuple[str, ...] | None
            The levels ``"auto"`` may choose from, as a kind of drawing that
            draws only some of them says; it takes the finest the model has.

        Raises
        ------
        ValueError
            For an unknown level, or when the model has none of ``among``.
        """
        from lazycim.viz.extract import extract_graph

        return extract_graph(repo, level, among=among)

    # ------------------------------------------------------
    # Queries
    # ------------------------------------------------------

    def voltages(self) -> list[float]:
        """The distinct nominal voltages of the nodes, highest first."""
        found = {n.nominal_kv for n in self.nodes.values() if n.nominal_kv is not None}
        return sorted((float(kv) for kv in found), reverse=True)

    def branches_at(self, node_id: str) -> list[GridBranch]:
        """The branches that touch a node."""
        return list(self._by_node.get(node_id, ()))

    def neighbors(self, node_id: str) -> set[str]:
        """The nodes one branch away, whether the branch is closed or not."""
        found: set[str] = set()
        for branch in self._by_node.get(node_id, ()):
            found.update(branch.nodes)
        found.discard(node_id)
        return found

    def attachments_at(self, node_id: str) -> list[Attachment]:
        """The loads, generators and shunts on a node."""
        return [a for a in self.attachments.values() if a.node == node_id]

    def resolve(self, identifier: str) -> set[str]:
        """The node ids an identifier stands for.

        An identifier may name a node, a branch or an attachment (the nodes it
        touches), or a container (every node inside it). Anything else gives an
        empty set.
        """
        if identifier in self.nodes:
            return {identifier}
        if identifier in self.branches:
            return set(self.branches[identifier].nodes)
        if identifier in self.attachments:
            return {self.attachments[identifier].node}
        return {
            node.id
            for node in self.nodes.values()
            if any(c.id == identifier for c in node.containers)
        }

    # ------------------------------------------------------
    # Selection
    # ------------------------------------------------------

    def subgraph(
        self, node_ids: Iterable[str], *, lift_attachments: bool = False
    ) -> GridGraph:
        """The part of the graph on the given nodes.

        Parameters
        ----------
        node_ids : Iterable[str]
            Nodes to keep. Ids that are not nodes are ignored.
        lift_attachments : bool
            Move the loads, generators and shunts of dropped nodes onto the
            nearest kept node, reached through dropped nodes only. Without it
            they are dropped with their node.
        """
        keep = {n for n in node_ids if n in self.nodes}

        branches: dict[str, GridBranch] = {}
        for branch in self.branches.values():
            remaining = tuple(n for n in branch.nodes if n in keep)
            if len(remaining) < 2:
                continue
            branches[branch.id] = (
                branch
                if remaining == branch.nodes
                else replace(branch, nodes=remaining)
            )

        attachments: dict[str, Attachment] = {}
        anchors = self._anchors(keep) if lift_attachments else {}
        for attachment in self.attachments.values():
            if attachment.node in keep:
                attachments[attachment.id] = attachment
            elif attachment.node in anchors:
                attachments[attachment.id] = replace(
                    attachment,
                    node=anchors[attachment.node],
                    lifted_from=attachment.node,
                )

        return GridGraph(
            level=self.level,
            nodes={n: self.nodes[n] for n in self.nodes if n in keep},
            branches=branches,
            attachments=attachments,
        )

    def without_switches(self) -> GridGraph:
        """The graph with every switch removed, open or closed.

        Nodes that only a switch reached go with it, along with their
        attachments: with the switches gone they would float free of the rest.
        A node that never had a branch at all is kept.
        """
        switches = {b.id for b in self.branches.values() if b.kind == "switch"}
        if not switches:
            return self

        branches = {k: b for k, b in self.branches.items() if k not in switches}
        before = {n for b in self.branches.values() for n in b.nodes}
        after = {n for b in branches.values() for n in b.nodes}
        keep = set(self.nodes) - (before - after)
        return GridGraph(
            level=self.level,
            nodes={n: self.nodes[n] for n in self.nodes if n in keep},
            branches=branches,
            attachments={k: a for k, a in self.attachments.items() if a.node in keep},
        )

    def _anchors(self, keep: set[str]) -> dict[str, str]:
        """For each dropped node, the nearest kept node reached through dropped ones.

        Found by a breadth-first search outward from every kept node, so a
        dropped node belongs to whichever kept node reaches it in fewest hops.
        Ties go to the lower id, so the result does not depend on dict order.
        """
        anchors: dict[str, str] = {}
        queue: deque[tuple[str, str]] = deque((n, n) for n in sorted(keep))
        while queue:
            current, anchor = queue.popleft()
            for neighbour in sorted(self.neighbors(current)):
                if neighbour in keep or neighbour in anchors:
                    continue
                anchors[neighbour] = anchor
                queue.append((neighbour, anchor))
        return anchors

    # ------------------------------------------------------
    # networkx
    # ------------------------------------------------------

    def to_networkx(self) -> nx.MultiGraph:
        """The graph as a ``networkx.MultiGraph``.

        Parallel circuits stay separate edges, keyed by branch id. A branch with
        more than two nodes becomes a star around a virtual node named after
        the branch and flagged ``virtual=True``.
        """
        import networkx as nx

        graph: nx.MultiGraph[Any] = nx.MultiGraph()
        for node in self.nodes.values():
            graph.add_node(
                node.id,
                name=node.name,
                kv=node.nominal_kv,
                virtual=False,
                level=node.level,
            )

        for branch in self.branches.values():
            attributes: dict[str, Any] = {
                "kind": branch.kind,
                "kv": branch.nominal_kv,
                "closed": branch.closed,
                "name": branch.name,
            }
            if len(branch.nodes) == 2:
                graph.add_edge(*branch.nodes, key=branch.id, **attributes)
                continue
            graph.add_node(
                branch.id,
                name=branch.name,
                kv=branch.nominal_kv,
                virtual=True,
                level=None,
            )
            for node_id in branch.nodes:
                graph.add_edge(node_id, branch.id, key=branch.id, **attributes)

        return graph
