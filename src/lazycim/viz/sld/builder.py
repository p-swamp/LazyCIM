"""Build the scene of a single-line diagram.

Every bus is a thick bar. Links leave a bar at right angles, from ports spread
along it, and run orthogonally to the next bar. Generators, loads and shunts
hang from the bar on short stubs; transformers and series compensators sit in
the middle of the longest straight run of their link.

This reuses the topology builder for everything that is not specific to bars:
the page, labels, legend, colour bars and the overlays. Positions come from a
:class:`~lazycim.viz.layout.Layout`; a bar's length and orientation too, when it
says them.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from itertools import pairwise
from typing import Any

from loguru import logger

from lazycim.viz.builder.base import SceneBuilder, prepare
from lazycim.viz.builder.ink import (
    FADED,
    Z_HALO,
    Z_NODE,
)
from lazycim.viz.declutter import LabelRequest
from lazycim.viz.geometry import box, centroid, overlaps
from lazycim.viz.graph import Attachment, GridGraph, GridNode
from lazycim.viz.kinds import register_kind
from lazycim.viz.layout import Layout
from lazycim.viz.overlay import Overlay
from lazycim.viz.scene import Point, Polyline, Scene
from lazycim.viz.sld.ports import SIDE_VECTORS, BarPlan, plan_bar
from lazycim.viz.sld.router import LinkRequest, route_links, route_to_point
from lazycim.viz.style import Style
from lazycim.viz.topology import check_topology

__all__ = ["SLD_LEVELS", "build_sld_scene"]

#: The levels a single-line diagram is drawn at: a bar per bus or per substation.
SLD_LEVELS: tuple[str, ...] = ("bus", "substation")


def check_sld(graph: GridGraph, layout: Layout, **options: Any) -> None:
    """Raise what :func:`build_sld_scene` would, without building."""
    _check_level(graph)
    check_topology(graph, layout, **{"labels": "nodes", **options})


def _check_level(graph: GridGraph) -> None:
    if graph.level not in SLD_LEVELS:
        raise ValueError(
            f"A single-line diagram is drawn at bus level, not from a "
            f"{graph.level!r} graph; use level='bus' or 'substation'."
        )


@register_kind(
    "sld",
    labels="nodes",
    method="stress",
    snap_to_grid=True,
    switches=False,
    check=check_sld,
    levels=SLD_LEVELS,
)
def build_sld_scene(
    graph: GridGraph,
    layout: Layout,
    *,
    style: Style | str | None = None,
    overlays: Iterable[Overlay] = (),
    labels: str = "nodes",
    overlap: str = "drop",
    title: str | None = None,
    legend: bool = True,
    attachments: bool | None = None,
) -> Scene:
    """Build the single-line diagram of a graph.

    Parameters
    ----------
    graph : GridGraph
        At bus level: topological nodes (or substations) as bars.
    layout : Layout
        A position for every node; optionally a length and orientation for the
        bars (``layout.bars``) and waypoints for links.
    style, overlays, labels, overlap, title, legend, attachments
        As for :func:`~lazycim.viz.topology.build_topology_scene`; ``labels``
        defaults to one per bar, which is what a one-line diagram carries.

    Raises
    ------
    ValueError
        For a graph of connectivity nodes: a one-line diagram has one bar per
        bus, not the breakers and disconnectors between them. Also for a
        layout with a node missing, or an unknown label mode.
    """
    _check_level(graph)
    resolved, chosen, attachments = prepare(
        graph,
        layout,
        style=style,
        overlays=overlays,
        labels=labels,
        overlap=overlap,
        attachments=attachments,
    )

    return _SldBuilder(
        graph, layout, resolved, chosen, labels, overlap, title, legend, attachments
    ).build()


class _SldBuilder(SceneBuilder):
    """The topology builder, with bars, orthogonal links and stubs."""

    def __init__(self, *args, **kwargs) -> None:
        super().__init__(*args, **kwargs)
        self.plans: dict[str, BarPlan] = {}
        self.pitch = self.style.node_size * 2.2
        self.thickness = max(self.style.node_size * 0.5, self.style.line_width * 2.8)

    # ------------------------------------------------------
    # Hooks
    # ------------------------------------------------------

    def _attachment_symbol(self, kind: str) -> str:
        return "generator_ac" if kind == "generator" else kind

    def _middle(self, points: Sequence[Point]) -> tuple[Point, float, int]:
        """The middle of the longest straight run, which the symbol faces along."""
        lengths = [math.dist(a, b) for a, b in pairwise(points)]
        index = max(range(len(lengths)), key=lambda i: (lengths[i], -i))
        a, b = points[index], points[index + 1]
        return (
            ((a[0] + b[0]) / 2, (a[1] + b[1]) / 2),
            math.degrees(math.atan2(b[1] - a[1], b[0] - a[0])),
            index,
        )

    def _ports_estimate(self, node_id: str) -> int:
        kinds = {a.kind for a in self.graph.attachments.values() if a.node == node_id}
        return len(self.graph.branches_at(node_id)) + (
            len(kinds) if self.show_attachments else 0
        )

    def _bounds(self) -> tuple[float, float, float, float]:
        # A bar given a length in the layout reaches that far from its node.
        return self._shown_layout().bounds()

    def _extra_inset(self) -> float:
        # Bars the layout gives a length are in the bounds; leave room for the rest.
        sized_here = [n for n in self.graph.nodes if n not in self.layout.bars]
        busiest = max((self._ports_estimate(n) for n in sized_here), default=0)
        half = max(2 * self.pitch, (math.ceil(busiest / 2) + 1) * self.pitch) / 2
        stub = self.style.node_size * 1.6 + self.style.node_size * 1.9
        return half + (stub if self.show_attachments else 0.0) + 2.0

    # ------------------------------------------------------
    # Bars
    # ------------------------------------------------------

    def _fit_pitch(self, centres: dict[str, Point]) -> None:
        """Shrink the port pitch if bars on one row are closer than it allows."""
        rows: dict[int, list[float]] = defaultdict(list)
        for x, y in centres.values():
            rows[round(y / (self.thickness * 3))].append(x)
        spacings = [b - a for xs in rows.values() for a, b in pairwise(sorted(xs))]
        if not spacings:
            return
        busiest = max((self._ports_estimate(n) for n in self.graph.nodes), default=1)
        fitted = 0.8 * min(spacings) / (math.ceil(busiest / 2) + 1)
        self.pitch = max(3.0, min(self.pitch, fitted))

    def _junction(self, branch_id: str, nodes: Sequence[str]) -> Point:
        if branch_id in self.layout:
            return self._page(self.layout[branch_id])
        return centroid([self.pos[n] for n in nodes])

    def _nodes(self) -> None:
        for node in self.graph.nodes.values():
            self.pos[node.id] = self._page(self.layout[node.id])
        self._fit_pitch(self.pos)

        links: dict[str, list[tuple[str, Point]]] = defaultdict(list)
        for branch in self.graph.branches.values():
            waypoints = [
                self._page(p) for p in self.layout.waypoints.get(branch.id, ())
            ]
            if len(branch.nodes) == 2:
                first, last = branch.nodes
                links[first].append(
                    (branch.id, waypoints[0] if waypoints else self.pos[last])
                )
                links[last].append(
                    (branch.id, waypoints[-1] if waypoints else self.pos[first])
                )
            else:
                junction = self._junction(branch.id, branch.nodes)
                self.pos[branch.id] = junction
                for node_id in branch.nodes:
                    links[node_id].append((branch.id, junction))

        kinds: dict[str, set[str]] = defaultdict(set)
        if self.show_attachments:
            for attachment in self.graph.attachments.values():
                kinds[attachment.node].add(attachment.kind)

        scale = self.scale
        for node in self.graph.nodes.values():
            orientation, length = self.layout.bars.get(node.id, ("horizontal", None))
            self.plans[node.id] = plan_bar(
                node.id,
                self.pos[node.id],
                orientation[0],  # plan_bar speaks "h" and "v"
                links=links[node.id],
                attachments=[f"att:{k}" for k in sorted(kinds[node.id])],
                pitch=self.pitch,
                min_length=2 * self.pitch,
                length=None if length is None else length * scale,
            )
            self._bar(node, self.plans[node.id])
        self.meta["bar_overlaps"] = self._count_overlaps()

    def _bar(self, node: GridNode, plan: BarPlan) -> None:
        look = self.style.voltage_style(node.nominal_kv)
        color = self._tint(node.id, look.color)
        self.primitives.append(
            Polyline(
                plan.extent,
                color,
                self.thickness * look.width_scale,
                z=Z_NODE,
                id=node.id,
                kind="bar",
            )
        )
        self.obstacles.append(box(plan.extent, self.thickness))

    def _count_overlaps(self) -> int:
        boxes = [self._node_extent(n) for n in self.plans]
        count = sum(
            1 for i, a in enumerate(boxes) for b in boxes[i + 1 :] if overlaps(a, b)
        )
        if count:
            logger.warning(
                "{} pairs of bars overlap; spread the layout, shorten the bars, or edit the sidecar",
                count,
            )
        return count

    def _node_extent(self, node_id: str) -> tuple[float, float, float, float]:
        return box(self.plans[node_id].extent, self.thickness / 2)

    def _halo_node(self, node_id: str, color: str) -> None:
        bar = self.plans[node_id]
        self.primitives.append(
            Polyline(
                bar.extent,
                color,
                self.thickness * 2 + 3.0,
                alpha=0.6,
                z=Z_HALO,
                id=node_id,
                kind="highlight",
            )
        )

    def _request(self, node: GridNode, text: str, priority: float) -> LabelRequest:
        """Label a bar from its end, so the text never sits on the bar."""
        plan = self.plans[node.id]
        end = plan.extent[1]
        return LabelRequest(
            node.id,
            text,
            end,
            self.thickness / 2 + 1.0,
            self.style.font_size,
            priority,
        )

    # ------------------------------------------------------
    # Links
    # ------------------------------------------------------

    def _branches(self) -> None:
        stub = self.style.node_size * 1.8
        gap = self.style.node_size * 0.9

        requests: list[LinkRequest] = []
        for branch in self.graph.branches.values():
            if len(branch.nodes) != 2:
                continue
            first, last = branch.nodes
            requests.append(
                LinkRequest(
                    branch.id,
                    self.plans[first].ports[branch.id],
                    self.plans[last].ports[branch.id],
                    tuple(
                        self._page(p) for p in self.layout.waypoints.get(branch.id, ())
                    ),
                )
            )
        bars = {node_id: self._node_extent(node_id) for node_id in self.plans}
        routes = route_links(requests, stub=stub, gap=gap, bars=bars)

        for branch in self.graph.branches.values():
            alpha = 1.0 if branch.in_service else FADED
            if len(branch.nodes) > 2:
                self._legs(branch, alpha)
                continue
            points = routes[branch.id]
            self.paths[branch.id] = points
            self.segments.extend(pairwise(points))
            self._branch_lines(branch, points, alpha)
            self._branch_symbol(branch, points, alpha)

    def _legs(self, branch, alpha: float) -> None:
        """A three-winding transformer: orthogonal legs to a junction."""
        junction = self.pos[branch.id]
        for node_id in branch.nodes:
            leg = route_to_point(self.plans[node_id].ports[branch.id], junction)
            self.paths[f"{branch.id}/{node_id}"] = leg
            self.segments.extend(pairwise(leg))
            kv = self.graph.nodes[node_id].nominal_kv
            self.primitives.append(self._line(branch, leg, kv, alpha))
        self._junction_symbol(branch, junction, alpha)

    # ------------------------------------------------------
    # Attachments
    # ------------------------------------------------------

    def _attachments(self) -> None:
        by_node: dict[str, dict[str, list[Attachment]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for attachment in self.graph.attachments.values():
            by_node[attachment.node][attachment.kind].append(attachment)

        for node_id in sorted(by_node):
            plan = self.plans[node_id]
            for kind in ("generator", "load", "shunt"):
                members = by_node[node_id].get(kind)
                if members:
                    self._hang_at(plan.ports[f"att:{kind}"], members)

    def _hang_at(self, port, members: list[Attachment]) -> None:
        style = self.style
        out = SIDE_VECTORS[port.side]
        size = style.node_size * 1.9
        length = style.node_size * 1.6
        end = (port.point[0] + out[0] * length, port.point[1] + out[1] * length)
        centre = (end[0] + out[0] * size / 2, end[1] + out[1] * size / 2)
        count_at = (
            centre[0] + out[0] * (size / 2 + style.font_size * 0.5),
            centre[1] + out[1] * (size / 2 + style.font_size * 0.5),
        )
        self._hang(
            (port.point, end),
            centre,
            size,
            math.degrees(math.atan2(out[1], out[0])) + 90.0,
            members,
            count_at,
        )
