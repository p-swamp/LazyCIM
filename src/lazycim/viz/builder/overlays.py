"""The overlays drawn on top of the grid: arrows, halos, marks, braces, regions."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections.abc import Iterable
from itertools import pairwise
from typing import Any

from lazycim.viz.builder.ink import (
    COAST,
    COAST_GRAY,
    EDGE,
    FADED,
    LAND,
    LAND_GRAY,
    REGION_COLORS,
    Z_COAST,
    Z_HALO,
    Z_LAND,
    Z_MARK,
    Z_NODE_HALO,
    Z_REGION,
    Z_SEA,
    Z_SYMBOL,
)
from lazycim.viz.builder.state import SceneState
from lazycim.viz.geometry import Box, along, centroid, clip_polygon, hull_around, square
from lazycim.viz.scene import Marker, Point, Polyline, Region, Text
from lazycim.viz.style import OKABE_ITO


class OverlayLayer(SceneState):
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
            self._symbol(
                "arrow",
                point,
                size,
                rotation=angle if flow > 0 else angle + 180.0,
                fill=EDGE,
                width=0.6,
                alpha=alpha,
                id=branch_id,
                kind="flow_arrow",
            )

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
            self._symbol(
                mark.kind,
                point,
                size,
                color=color,
                fill=None,
                width=1.2,
                z=Z_MARK,
                id=mark.id,
                kind="mark",
            )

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
        for index, region in enumerate(self.regions):
            pad = self.style.node_size * 2.4 if region.margin is None else region.margin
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
        def text(point: Point, va: str) -> Text:
            return Text(
                point,
                label,
                self.style.font_size,
                "#262626",
                va=va,
                bold=True,
                kind="region_label",
                id=label,
            )

        # Above the outline, unless that runs into the title: then below it.
        top = max(outline, key=lambda p: p[1])
        placed = text((top[0], top[1] + 1.0), "bottom")
        if placed.bbox()[3] > self.height - self.top:
            low = min(outline, key=lambda p: p[1])
            placed = text((low[0], low[1] - 1.0), "top")
        self.primitives.append(placed)
        self.obstacles.append(placed.bbox())

    # ------------------------------------------------------
    # Land under a map
    # ------------------------------------------------------

    def _land(self) -> None:
        """Sea, then land, then coasts, under everything, in the layout's projection."""
        projection = self.layout.projection
        if not self.lands or projection is None or projection.name == "native":
            return
        margin = self.style.margin_pt
        frame = (margin, self.bottom, self.width - margin, self.height - self.top)
        x0, y0, x1, y1 = frame
        corners = ((x0, y0), (x1, y0), (x1, y1), (x0, y1))
        gray = self.style.grayscale

        for land in self.lands:
            if land.sea is not None:
                self.primitives.append(
                    Region(
                        corners,
                        _tone(land.sea, gray),
                        1.0,
                        Z_SEA,
                        kind="sea",
                        outline=False,
                    )
                )
            fill = _tone(land.fill or (LAND_GRAY if gray else LAND), gray)
            edge = _tone(land.edge or (COAST_GRAY if gray else COAST), gray)
            colors = {name: _tone(c, gray) for name, c in land.colors}
            for name, rings in land.countries:
                for ring in rings:
                    outline = self._on_the_map(ring, projection, frame)
                    if len(outline) < 3:
                        continue
                    self.primitives.append(
                        Region(
                            tuple(outline),
                            colors.get(name, fill),
                            1.0,
                            Z_LAND,
                            id=name,
                            kind="land",
                            outline=False,
                        )
                    )
                    for run in _coast_runs(outline, frame):
                        self.primitives.append(
                            Polyline(
                                tuple(run),
                                edge,
                                self.style.line_width * 0.4,
                                z=Z_COAST,
                                id=name,
                                kind="coast",
                            )
                        )

    def _on_the_map(
        self, ring: tuple[Point, ...], projection: Any, frame: Box
    ) -> list[Point]:
        """A ring of longitude and latitude, projected, placed and cut to the frame.

        Its bounding box is tried first, from a handful of points: most of the
        world is off any one map, and need not be projected point by point.
        """
        lons = [lon for lon, _ in ring]
        lats = [lat for _, lat in ring]
        west, east, south, north = min(lons), max(lons), min(lats), max(lats)
        samples = [
            (lon, lat)
            for lon in (west, (west + east) / 2, east)
            for lat in (south, (south + north) / 2, north)
        ]
        rough = [self._page(projection.forward(*p)) for p in samples]
        slack = max(frame[2] - frame[0], frame[3] - frame[1])
        if (
            max(x for x, _ in rough) < frame[0] - slack
            or min(x for x, _ in rough) > frame[2] + slack
            or max(y for _, y in rough) < frame[1] - slack
            or min(y for _, y in rough) > frame[3] + slack
        ):
            return []
        placed = [self._page(projection.forward(lon, lat)) for lon, lat in ring]
        return clip_polygon(placed, frame)


def _tone(color: str, gray: bool) -> str:
    """A colour, or in grayscale the gray of the same lightness."""
    if not gray:
        return color
    red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    level = round(0.299 * red + 0.587 * green + 0.114 * blue)
    return f"#{level:02x}{level:02x}{level:02x}"


def _coast_runs(outline: list[Point], frame: Box) -> list[list[Point]]:
    """The outline of a clipped ring without the stretches along the frame.

    Those are where the land runs off the map, not its coast.
    """
    x0, y0, x1, y1 = frame

    def on_edge(a: Point, b: Point) -> bool:
        return (a[0] == b[0] and a[0] in (x0, x1)) or (
            a[1] == b[1] and a[1] in (y0, y1)
        )

    closed = [*outline, outline[0]]
    runs: list[list[Point]] = []
    current: list[Point] = []
    for a, b in pairwise(closed):
        if on_edge(a, b):
            if len(current) > 1:
                runs.append(current)
            current = []
            continue
        if not current:
            current = [a]
        current.append(b)
    if len(current) > 1:
        runs.append(current)
    # A run that wraps past the start belongs to the first one.
    if len(runs) > 1 and runs[0][0] == runs[-1][-1]:
        runs[0] = runs.pop()[:-1] + runs[0]
    return runs
