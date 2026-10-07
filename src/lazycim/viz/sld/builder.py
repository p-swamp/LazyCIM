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

from loguru import logger

from lazycim.viz.declutter import LabelRequest
from lazycim.viz.graph import Attachment, GridGraph, GridNode
from lazycim.viz.layout import Layout
from lazycim.viz.overlay import Overlay
from lazycim.viz.scene import Point, Polyline, Scene, SymbolRef, Text
from lazycim.viz.sld.ports import SIDE_VECTORS, BarPlan, plan_bar
from lazycim.viz.sld.router import LinkRequest, route_links, route_to_point
from lazycim.viz.style import Style, resolve_style
from lazycim.viz.symbols import get_symbol
from lazycim.viz.topology import (
    _ATTACHMENT_COLOR,
    _EDGE,
    _FADED,
    _Z_HALO,
    _Z_NODE,
    _Z_STUB,
    _Z_SYMBOL,
    CROWDED_NODES_PER_INCH,
    LABEL_MODES,
    _Builder,
)

__all__ = ["build_sld_scene"]

_LEVELS = ("topological_node", "substation")


def build_sld_scene(
    graph: GridGraph,
    layout: Layout,
    *,
    style: Style | str | None = None,
    grayscale: bool | None = None,
    overlays: Iterable[Overlay] = (),
    labels: str = "nodes",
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
    style, grayscale, overlays, labels, title, legend, attachments
        As for :func:`~lazycim.viz.topology.build_topology_scene`; ``labels``
        defaults to one per bar, which is what a one-line diagram carries.

    Raises
    ------
    ValueError
        For a connectivity-node graph, which needs the substation detail view
        and not a bus diagram; for a layout with a node missing; for an unknown
        label mode.
    """
    if labels not in LABEL_MODES:
        raise ValueError(f"labels must be one of {LABEL_MODES}, got {labels!r}.")
    if graph.level not in _LEVELS:
        raise ValueError(
            f"A single-line diagram is drawn at bus level, not from a "
            f"{graph.level} graph; use level='topological_node'."
        )
    resolved = resolve_style(style, grayscale)
    get_symbol(resolved.symbol_set, "transformer")

    chosen = tuple(overlays)
    for item in chosen:
        if not isinstance(item, Overlay):
            raise TypeError(
                f"{item!r} is not an overlay; build one with lazycim.viz.overlay."
            )

    missing = layout.missing(graph.nodes)
    if missing:
        raise ValueError(
            f"The layout has no position for {len(missing)} node(s): "
            + ", ".join(missing[:5])
            + ("..." if len(missing) > 5 else "")
        )

    if attachments is None:
        attachments = len(graph.nodes) / resolved.width_in <= CROWDED_NODES_PER_INCH

    return _SldBuilder(
        graph, layout, resolved, chosen, labels, title, legend, attachments
    ).build()


class _SldBuilder(_Builder):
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

    def _extra_inset(self) -> float:
        busiest = max((self._ports_estimate(n) for n in self.graph.nodes), default=0)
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
        return (
            sum(self.pos[n][0] for n in nodes) / len(nodes),
            sum(self.pos[n][1] for n in nodes) / len(nodes),
        )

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
            orientation, length = self.layout.bars.get(node.id, ("h", None))
            self.plans[node.id] = plan_bar(
                node.id,
                self.pos[node.id],
                orientation,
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
        color = look.color
        if node.id in self.node_values:
            values, value = self.node_values[node.id]
            color = self._color(values, value)
        self.primitives.append(
            Polyline(
                plan.extent,
                color,
                self.thickness * look.width_scale,
                z=_Z_NODE,
                id=node.id,
                kind="bar",
            )
        )
        (x0, y0), (x1, y1) = plan.extent
        pad = self.thickness
        self.obstacles.append(
            (min(x0, x1) - pad, min(y0, y1) - pad, max(x0, x1) + pad, max(y0, y1) + pad)
        )

    def _count_overlaps(self) -> int:
        boxes = []
        for plan in self.plans.values():
            (x0, y0), (x1, y1) = plan.extent
            half = self.thickness / 2
            boxes.append(
                (
                    min(x0, x1) - half,
                    min(y0, y1) - half,
                    max(x0, x1) + half,
                    max(y0, y1) + half,
                )
            )
        overlaps = sum(
            1
            for i, a in enumerate(boxes)
            for b in boxes[i + 1 :]
            if a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]
        )
        if overlaps:
            logger.warning(
                "{} pairs of bars overlap; spread the layout, shorten the bars, or edit the sidecar",
                overlaps,
            )
        return overlaps

    def _node_extent(self, node_id: str) -> tuple[float, float, float, float]:
        (x0, y0), (x1, y1) = self.plans[node_id].extent
        half = self.thickness / 2
        return (
            min(x0, x1) - half,
            min(y0, y1) - half,
            max(x0, x1) + half,
            max(y0, y1) + half,
        )

    def _halo_node(self, node_id: str, color: str) -> None:
        bar = self.plans[node_id]
        self.primitives.append(
            Polyline(
                bar.extent,
                color,
                self.thickness * 2 + 3.0,
                alpha=0.6,
                z=_Z_HALO,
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
        routes = route_links(requests, stub=stub, gap=gap)

        for branch in self.graph.branches.values():
            alpha = 1.0 if branch.in_service else _FADED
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
        size = self.style.node_size * 1.8
        self.primitives.append(
            SymbolRef(
                "transformer",
                junction,
                size,
                0.0,
                _EDGE,
                "#ffffff",
                self.style.line_width * 0.8,
                alpha,
                _Z_SYMBOL,
                branch.id,
                "branch_symbol",
            )
        )
        self._reserve(junction, size)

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
                    self._hang(plan.ports[f"att:{kind}"], members)

    def _hang(self, port, members: list[Attachment]) -> None:
        style = self.style
        out = SIDE_VECTORS[port.side]
        size = style.node_size * 1.9
        length = style.node_size * 1.6
        end = (port.point[0] + out[0] * length, port.point[1] + out[1] * length)
        centre = (end[0] + out[0] * size / 2, end[1] + out[1] * size / 2)
        alpha = 1.0 if any(m.in_service for m in members) else _FADED
        first = members[0]

        self.primitives.append(
            Polyline(
                (port.point, end),
                _ATTACHMENT_COLOR,
                style.line_width * 0.8,
                None,
                alpha,
                _Z_STUB,
                first.id,
                "stub",
            )
        )
        self.segments.append((port.point, end))
        self.primitives.append(
            SymbolRef(
                self._attachment_symbol(first.kind),
                centre,
                size,
                math.degrees(math.atan2(out[1], out[0])) + 90.0,
                _ATTACHMENT_COLOR,
                "#ffffff",
                style.line_width * 0.8,
                alpha,
                _Z_SYMBOL,
                first.id,
                "attachment",
            )
        )
        self._reserve(centre, size)

        if len(members) > 1:
            text = Text(
                (
                    centre[0]
                    + out[0] * (size / 2 + 4)
                    + (size / 2 + 3) * (out[1] != 0),
                    centre[1]
                    + out[1] * (size / 2 + 4)
                    + (size / 2 + 3) * (out[0] != 0),
                ),
                f"×{len(members)}",  # noqa: RUF001 - a multiplication sign, on purpose
                style.font_size * 0.8,
                halo=False,
                id=first.id,
                kind="count",
            )
            self.primitives.append(text)
            self.obstacles.append(text.bbox())
