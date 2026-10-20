"""The overlays drawn on top of the grid: arrows, halos, marks, braces, regions."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections.abc import Iterable

from lazycim.viz.builder.ink import (
    EDGE,
    FADED,
    REGION_COLORS,
    Z_HALO,
    Z_MARK,
    Z_NODE_HALO,
    Z_REGION,
    Z_SYMBOL,
)
from lazycim.viz.geometry import along, centroid, hull_around, square
from lazycim.viz.scene import Marker, Point, Polyline, Region, SymbolRef, Text
from lazycim.viz.style import OKABE_ITO


class OverlayLayer:
    """The part of a scene builder that draws overlays; mixed into it."""

    def _element_point(self, identifier: str) -> Point | None:
        """Where an element is on the page: a node, the middle of a branch, or a group."""
        if identifier in self.graph.branches:
            path = self.paths.get(identifier)
            if path is None:
                path = [self.pos[n] for n in self.graph.branches[identifier].nodes]
            return along(path)[0]
        found = [
            self.pos[n] for n in sorted(self.graph.resolve(identifier)) if n in self.pos
        ]
        return centroid(found) if found else None

    def _group(self, identifiers: Iterable[str]) -> list[str]:
        """The drawn nodes a group of ids stands for, in id order.

        A branch stands for its end nodes; anything else for the nodes the graph
        resolves it to.
        """
        found: set[str] = set()
        for identifier in identifiers:
            if identifier in self.graph.branches:
                found.update(self.graph.branches[identifier].nodes)
            else:
                found |= self.graph.resolve(identifier)
        return sorted(n for n in found if n in self.pos)

    def _flow_arrows(self) -> None:
        """An arrowhead on each branch with flow, pointing the way power goes."""
        size = self.style.node_size * 1.2
        for branch_id, flow in self.flows.items():
            path = self.paths.get(branch_id)
            branch = self.graph.branches.get(branch_id)
            if path is None or branch is None or flow == 0:
                continue
            # Transformers and switches carry a symbol in the middle: sit beside it.
            fraction = 0.5 if branch.kind in ("line", "series_compensator") else 0.28
            point, angle, _ = along(path, fraction)
            alpha = 1.0 if branch.in_service else FADED
            self.primitives.append(
                SymbolRef(
                    "arrow",
                    point,
                    size,
                    angle if flow > 0 else angle + 180.0,
                    EDGE,
                    EDGE,
                    self.style.line_width * 0.6,
                    alpha,
                    Z_SYMBOL,
                    branch_id,
                    "flow_arrow",
                )
            )
            self._reserve(point, size)

    def _highlights(self) -> None:
        default = "#8c8c8c" if self.style.grayscale else OKABE_ITO["yellow"]
        for highlight in self.highlights:
            color = highlight.color or default
            for identifier in highlight.ids:
                if identifier in self.graph.branches:
                    self._branch_halo(identifier, color)
                    continue
                for node_id in sorted(self.graph.resolve(identifier)):
                    if node_id in self.pos:
                        self._halo_node(node_id, color)

    def _halo_node(self, node_id: str, color: str) -> None:
        """A soft disc behind a highlighted node."""
        self.primitives.append(
            Marker(
                self.pos[node_id],
                self.style.node_size * 2.4,
                "o",
                color,
                color,
                alpha=0.6,
                z=Z_NODE_HALO,
                id=node_id,
                kind="highlight",
            )
        )

    def _branch_halo(self, identifier: str, color: str) -> None:
        legs = [
            p
            for k, p in self.paths.items()
            if k == identifier or k.startswith(f"{identifier}/")
        ]
        for leg in legs:
            self.primitives.append(
                Polyline(
                    tuple(leg),
                    color,
                    self.style.line_width * 3.2 + 1.5,
                    alpha=0.6,
                    z=Z_HALO,
                    id=identifier,
                    kind="highlight",
                )
            )

    def _marks(self) -> None:
        color = "#000000" if self.style.grayscale else OKABE_ITO["vermillion"]
        for mark in self.marks:
            point = self._element_point(mark.id)
            if point is None:
                continue
            size = self.style.node_size * 2.6
            self.primitives.append(
                SymbolRef(
                    mark.kind,
                    point,
                    size,
                    0.0,
                    color,
                    None,
                    self.style.line_width * 1.2,
                    z=Z_MARK,
                    id=mark.id,
                    kind="mark",
                )
            )
            self._reserve(point, size)

    def _node_extent(self, node_id: str) -> tuple[float, float, float, float]:
        """The box a node covers on the page."""
        return square(self.pos[node_id], self.style.node_size)

    def _braces(self) -> None:
        style = self.style
        height = style.node_size * 1.2
        gap = style.node_size * (5.0 if self.show_attachments else 2.5)
        for brace in self.braces:
            boxes = [self._node_extent(n) for n in self._group(brace.ids)]
            if not boxes:
                continue
            x0 = min(b[0] for b in boxes)
            x1 = max(b[2] for b in boxes)
            below = brace.side == "below"
            if below:
                base = min(b[1] for b in boxes) - gap
            else:
                base = max(b[3] for b in boxes) + gap
            sign = 1.0 if below else -1.0  # the ends curl towards the group
            middle = (x0 + x1) / 2
            reach = min(height * 1.2, (x1 - x0) / 4)
            points = (
                (x0, base + sign * height),
                (x0 + reach, base),
                (middle - reach, base),
                (middle, base - sign * height),
                (middle + reach, base),
                (x1 - reach, base),
                (x1, base + sign * height),
            )
            self.primitives.append(
                Polyline(
                    points,
                    "#262626",
                    style.line_width,
                    z=Z_SYMBOL,
                    id=brace.label,
                    kind="brace",
                )
            )
            ys = [p[1] for p in points]
            self.obstacles.append((x0, min(ys), x1, max(ys)))
            if brace.label:
                label = Text(
                    (middle, base - sign * height - sign * 1.5),
                    brace.label,
                    style.font_size,
                    "#262626",
                    va="top" if below else "bottom",
                    bold=True,
                    kind="brace_label",
                    id=brace.label,
                )
                self.primitives.append(label)
                self.obstacles.append(label.bbox())

    def _outlines(self) -> None:
        for outline in self.outlines:
            pad = (
                outline.margin
                if outline.margin is not None
                else self.style.node_size * 5.0
            )
            shape = hull_around(self.pos.values(), pad, 16)
            color = "#808080"
            self.primitives.append(
                Region(tuple(shape), color, alpha=0.05, id=outline.label, z=Z_REGION)
            )
            if outline.label:
                self._region_label(outline.label, shape, color)

    def _regions(self) -> None:
        self._outlines()
        pad = self.style.node_size * 2.4
        for index, region in enumerate(self.regions):
            found = self._group(region.ids)
            if not found:
                continue
            outline = hull_around((self.pos[n] for n in found), pad, 8)
            color = (
                "#808080"
                if self.style.grayscale
                else REGION_COLORS[index % len(REGION_COLORS)]
            )
            self.primitives.append(
                Region(tuple(outline), color, id=region.label, z=Z_REGION)
            )
            if region.label:
                self._region_label(region.label, outline, color)

    def _region_label(self, label: str, outline: list[Point], color: str) -> None:
        size = self.style.font_size
        top = max(outline, key=lambda p: p[1])
        text = Text(
            (top[0], top[1] + 1.0),
            label,
            size,
            "#262626",
            va="bottom",
            bold=True,
            kind="region_label",
            id=label,
        )
        if text.bbox()[3] > self.height - self.top:
            low = min(outline, key=lambda p: p[1])
            text = Text(
                (low[0], low[1] - 1.0),
                label,
                size,
                "#262626",
                va="top",
                bold=True,
                kind="region_label",
                id=label,
            )
        self.primitives.append(text)
        self.obstacles.append(text.bbox())
