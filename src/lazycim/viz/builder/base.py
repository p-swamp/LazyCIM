"""The scene builder every kind of drawing starts from.

It turns a graph and a layout into a :class:`~lazycim.viz.scene.Scene`: where
every node, line, symbol, label and legend entry goes, and in what colour.
Nothing here knows about a renderer, so everything can be checked by reading
primitives. On its own it draws a topology graph; a kind such as the
single-line diagram subclasses it and overrides how nodes, links and
attachments are drawn.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import replace
from itertools import pairwise

from loguru import logger

from lazycim.viz.builder.ink import (
    ATTACHMENT_COLOR,
    EDGE,
    FADED,
    SIDE_DIRECTIONS,
    Z_LINE,
    Z_NODE,
    Z_STUB,
    Z_SYMBOL,
)
from lazycim.viz.builder.legend import LegendItem, LegendLayer
from lazycim.viz.builder.overlays import OverlayLayer
from lazycim.viz.declutter import LabelRequest, place_labels
from lazycim.viz.geometry import along, centroid, square, unit
from lazycim.viz.graph import Attachment, GridBranch, GridGraph, GridNode
from lazycim.viz.layout import Layout
from lazycim.viz.overlay import (
    Annotation,
    Brace,
    Callout,
    FlowArrows,
    Highlight,
    Mark,
    Outline,
    Overlay,
    RegionOverlay,
    ValueOverlay,
)
from lazycim.viz.scene import Marker, Point, Polyline, Primitive, Scene, SymbolRef, Text
from lazycim.viz.style import Style, resolve_style

#: Above this many nodes per inch of figure width, attachments are left out by
#: default: at that density their symbols hide more than they tell.
CROWDED_NODES_PER_INCH = 10.0

#: What gets a label: ``"stations"``, one per substation; ``"nodes"``, one per
#: node; or ``"none"``.
LABEL_MODES: tuple[str, ...] = ("stations", "nodes", "none")

#: What happens to a label that has no room: ``"drop"`` leaves it out and
#: reports it in ``scene.meta["dropped_labels"]``; ``"keep"`` pushes it further
#: out on a leader line.
OVERLAP_POLICIES: tuple[str, ...] = ("drop", "keep")


def prepare(
    graph: GridGraph,
    layout: Layout,
    *,
    style: Style | str | None,
    grayscale: bool | None,
    overlays: Iterable[Overlay],
    labels: str,
    overlap: str,
    attachments: bool | None,
) -> tuple[Style, tuple[Overlay, ...], bool]:
    """Check what a scene is asked to draw, and settle the defaults.

    Returns the style, the overlays, and whether attachments are drawn.

    Raises
    ------
    ValueError
        For an unknown label mode, or a layout with no position for some node.
    TypeError
        For something in ``overlays`` that is not an overlay.
    """
    if labels not in LABEL_MODES:
        raise ValueError(f"labels must be one of {LABEL_MODES}, got {labels!r}.")
    if overlap not in OVERLAP_POLICIES:
        raise ValueError(f"overlap must be one of {OVERLAP_POLICIES}, got {overlap!r}.")
    resolved = resolve_style(style, grayscale)

    chosen = tuple(overlays)
    for item in chosen:
        if not isinstance(item, Overlay):
            raise TypeError(
                f"{item!r} is not an overlay; build one with lazycim.viz.overlay."
            )

    missing = layout.missing(graph.nodes)
    if missing:
        raise ValueError(
            f"The layout has no position for {len(missing)} node(s): {', '.join(missing[:5])}"
            + ("..." if len(missing) > 5 else "")
        )

    if attachments is None:
        attachments = len(graph.nodes) / resolved.width_in <= CROWDED_NODES_PER_INCH
        if not attachments and graph.attachments:
            logger.info(
                "Leaving out loads, generators and shunts: {} nodes in {:.1f} in is "
                "crowded. Pass attachments=True to draw them.",
                len(graph.nodes),
                resolved.width_in,
            )
    return resolved, chosen, attachments


class SceneBuilder(OverlayLayer, LegendLayer):
    """Holds the state of one scene while its parts are added."""

    def __init__(
        self,
        graph: GridGraph,
        layout: Layout,
        style: Style,
        overlays: tuple[Overlay, ...],
        labels: str,
        overlap: str,
        title: str | None,
        legend: bool,
        attachments: bool,
    ) -> None:
        self.graph = graph
        self.show_attachments = attachments
        self.layout = layout
        self.style = style
        self.label_mode = labels
        self.overlap = overlap
        self.title = title
        self.show_legend = legend
        self.primitives: list[Primitive] = []
        self.meta: dict = {"dropped_labels": [], "level": graph.level}

        self.values = [o for o in overlays if isinstance(o, ValueOverlay)]
        self.highlights = [o for o in overlays if isinstance(o, Highlight)]
        self.annotations = [o for o in overlays if isinstance(o, Annotation)]
        self.regions = [o for o in overlays if isinstance(o, RegionOverlay)]
        self.marks = [o for o in overlays if isinstance(o, Mark)]
        self.outlines = [o for o in overlays if isinstance(o, Outline)]
        self.callouts = [o for o in overlays if isinstance(o, Callout)]
        self.braces = [o for o in overlays if isinstance(o, Brace)]
        self.flows: dict[str, float] = {}
        for item in overlays:
            if isinstance(item, FlowArrows):
                self.flows.update(item.flows)

        #: Every value shown, by element id then overlay label, for hover text.
        self.meta["values"] = {}
        self.node_values: dict[str, tuple[ValueOverlay, float]] = {}
        self.branch_values: dict[str, tuple[ValueOverlay, float]] = {}
        self._match_values()

        self.pos: dict[str, Point] = {}
        self.paths: dict[str, list[Point]] = {}
        self.obstacles: list[tuple[float, float, float, float]] = []
        self.segments: list[tuple[Point, Point]] = []
        self.width = 0.0
        self.height = 0.0
        self.bottom = 0.0
        self.top = 0.0

    # ------------------------------------------------------
    # Overlays
    # ------------------------------------------------------

    def _match_values(self) -> None:
        for values in self.values:
            matched = 0
            for key, value in values.data.items():
                if key in self.graph.nodes and values.target in ("auto", "node"):
                    self.node_values[key] = (values, value)
                    self.meta["values"].setdefault(key, {})[values.label] = value
                    matched += 1
                elif key in self.graph.branches and values.target in ("auto", "branch"):
                    self.branch_values[key] = (values, value)
                    self.meta["values"].setdefault(key, {})[values.label] = value
                    matched += 1
            if matched < len(values.data):
                logger.debug(
                    "{} of {} overlay values name nothing in the drawing",
                    len(values.data) - matched,
                    len(values.data),
                )
        self.used_values = [
            v
            for v in self.values
            if any(
                o is v
                for o, _ in (*self.node_values.values(), *self.branch_values.values())
            )
        ]

    def _tint(self, element_id: str, color: str) -> str:
        """The colour a value overlay gives an element, else the one it has."""
        shown = self.node_values.get(element_id) or self.branch_values.get(element_id)
        if shown is None:
            return color
        values, value = shown
        return values.color(value, grayscale=self.style.grayscale)

    # ------------------------------------------------------
    # Build
    # ------------------------------------------------------

    def build(self) -> Scene:
        legend_items = self._legend_items() if self.show_legend else []
        self._frame(legend_items)
        self._nodes()
        self._branches()
        if self.show_attachments:
            self._attachments()
        self._flow_arrows()
        self._highlights()
        self._marks()
        self._regions()
        self._braces()
        self._labels()
        self._legend(legend_items)
        self._colorbars()
        self._title()
        self.meta["scale"] = self.scale
        return Scene(self.width, self.height, self.style, self.primitives, self.meta)

    # ------------------------------------------------------
    # Page and transform
    # ------------------------------------------------------

    def _frame(self, legend_items: list[LegendItem]) -> None:
        style = self.style
        margin = style.margin_pt
        width = style.width_in * 72.0
        rows = self._legend_rows(legend_items, width - 2 * margin)
        self.legend_height = len(rows) * self._legend_row_height() + (
            3.0 if rows else 0.0
        )
        self.colorbar_height = len(self.used_values) * self._colorbar_block()
        self.title_height = style.title_size * 1.6 + 2 if self.title else 0.0

        has_attachments = self.show_attachments and bool(self.graph.attachments)
        reserve = max(
            style.node_size * (3.6 if has_attachments else 1.5), self._extra_inset()
        )
        label_x = 0.09 * width if self.label_mode != "none" else 0.0
        label_y = style.font_size * 1.6 if self.label_mode != "none" else 0.0
        brace_room = style.node_size * 7 if self.braces else 0.0
        inset_x, inset_y = reserve + label_x, reserve + label_y + brace_room

        coordinates = [self.layout[n] for n in self.graph.nodes]
        coordinates += [
            p
            for b in self.graph.branches
            if b in self.layout.waypoints
            for p in self.layout.waypoints[b]
        ]
        coordinates += [self.layout[b] for b in self.graph.branches if b in self.layout]
        xs = [x for x, _ in coordinates]
        ys = [y for _, y in coordinates]
        self.x0, self.y0 = min(xs), min(ys)
        span_x = max(xs) - self.x0 or 1.0
        span_y = max(ys) - self.y0 or 1.0

        area_w = width - 2 * margin - 2 * inset_x
        extras = self.legend_height + self.colorbar_height + self.title_height
        wanted = (area_w * span_y / span_x + 2 * inset_y + 2 * margin + extras) / width
        _, height_in = style.figure_size(wanted)
        height = height_in * 72.0
        area_h = max(height - 2 * margin - 2 * inset_y - extras, 1.0)

        self.scale = min(area_w / span_x, area_h / span_y)
        self.ox = margin + inset_x + (area_w - span_x * self.scale) / 2
        self.oy = (
            margin
            + self.legend_height
            + self.colorbar_height
            + inset_y
            + (area_h - span_y * self.scale) / 2
        )
        self.width, self.height = width, height
        self.bottom = margin + self.legend_height + self.colorbar_height
        self.top = margin + self.title_height

    def _extra_inset(self) -> float:
        """Room to leave round the drawing beyond what the node positions need."""
        return 0.0

    def _page(self, point: Point) -> Point:
        return (
            self.ox + (point[0] - self.x0) * self.scale,
            self.oy + (point[1] - self.y0) * self.scale,
        )

    def _reserve(self, centre: Point, size: float) -> None:
        """Keep labels off a square of the given side, centred on a point."""
        self.obstacles.append(square(centre, size))

    def _symbol(
        self,
        name: str,
        at: Point,
        size: float,
        *,
        rotation: float = 0.0,
        color: str = EDGE,
        fill: str | None = "#ffffff",
        width: float = 0.8,
        alpha: float = 1.0,
        z: float = Z_SYMBOL,
        id: str | None = None,
        kind: str,
        reserve: bool = True,
    ) -> None:
        """Place a symbol; ``width`` is its stroke as a share of the style's line width.

        Unless told otherwise, labels are then kept off it.
        """
        self.primitives.append(
            SymbolRef(
                name,
                at,
                size,
                rotation,
                color,
                fill,
                self.style.line_width * width,
                alpha,
                z,
                id,
                kind,
            )
        )
        if reserve:
            self._reserve(at, size)

    # ------------------------------------------------------
    # Nodes
    # ------------------------------------------------------

    def _nodes(self) -> None:
        style = self.style
        for node in self.graph.nodes.values():
            position = self._page(self.layout[node.id])
            self.pos[node.id] = position
            look = style.voltage_style(node.nominal_kv)
            face = self._tint(node.id, look.color)
            self.primitives.append(
                Marker(
                    position,
                    style.node_size,
                    look.marker,
                    face,
                    EDGE,
                    id=node.id,
                    z=Z_NODE,
                )
            )
            self._reserve(position, style.node_size)

    # ------------------------------------------------------
    # Branches
    # ------------------------------------------------------

    def _path(self, branch: GridBranch, offset: float) -> list[Point]:
        ends = [self.pos[n] for n in branch.nodes]
        waypoints = [self._page(p) for p in self.layout.waypoints.get(branch.id, ())]
        points = [ends[0], *waypoints, ends[-1]]
        if offset:
            ux, uy = unit(points[0], points[-1])
            shift = (-uy * offset, ux * offset)
            points = [(x + shift[0], y + shift[1]) for x, y in points]
        return points

    def _branches(self) -> None:
        style = self.style
        parallel: dict[frozenset[str], list[GridBranch]] = defaultdict(list)
        for branch in self.graph.branches.values():
            if len(branch.nodes) == 2:
                parallel[frozenset(branch.nodes)].append(branch)

        gap = max(style.node_size * 0.9, 3.0)
        offsets: dict[str, float] = {}
        for group in parallel.values():
            for index, branch in enumerate(group):
                offsets[branch.id] = (index - (len(group) - 1) / 2) * gap

        for branch in self.graph.branches.values():
            alpha = 1.0 if branch.in_service else FADED
            if len(branch.nodes) > 2:
                self._star(branch, alpha)
                continue
            points = self._path(branch, offsets.get(branch.id, 0.0))
            self.paths[branch.id] = points
            self.segments.extend(pairwise(points))
            self._branch_lines(branch, points, alpha)
            self._branch_symbol(branch, points, alpha)

    def _line(
        self,
        branch: GridBranch,
        points: Sequence[Point],
        kv: float | None,
        alpha: float,
    ) -> Polyline:
        look = self.style.voltage_style(kv)
        color = self._tint(branch.id, look.color)
        return Polyline(
            tuple(points),
            color,
            self.style.line_width * look.width_scale,
            look.dashes,
            alpha,
            Z_LINE,
            branch.id,
            "branch",
        )

    def _middle(self, points: Sequence[Point]) -> tuple[Point, float, int]:
        """Where a branch's symbol sits and which way it faces: halfway along."""
        return along(points)

    def _branch_lines(
        self, branch: GridBranch, points: list[Point], alpha: float
    ) -> None:
        if branch.kind != "transformer":
            self.primitives.append(self._line(branch, points, branch.nominal_kv, alpha))
            return
        # A transformer joins two voltages, so each half takes its own.
        middle, _, index = self._middle(points)
        first = [*points[: index + 1], middle]
        second = [middle, *points[index + 1 :]]
        for half, node_id in ((first, branch.nodes[0]), (second, branch.nodes[-1])):
            kv = self.graph.nodes[node_id].nominal_kv
            self.primitives.append(self._line(branch, half, kv, alpha))

    def _branch_symbol(
        self, branch: GridBranch, points: list[Point], alpha: float
    ) -> None:
        name = {
            "transformer": "transformer",
            "series_compensator": "series_compensator",
        }.get(branch.kind)
        if branch.kind == "switch":
            name = "switch_open" if branch.closed is False else "switch_closed"
        if name is None:
            return

        middle, angle, _ = self._middle(points)
        length = sum(math.dist(a, b) for a, b in pairwise(points))
        size = min(self.style.node_size * 1.8, 0.55 * length)
        if size < 0.6 * self.style.node_size:
            return
        self._symbol(
            name,
            middle,
            size,
            rotation=angle,
            alpha=alpha,
            id=branch.id,
            kind="branch_symbol",
        )

    def _star(self, branch: GridBranch, alpha: float) -> None:
        """A transformer with three or more windings, meeting at a junction."""
        if branch.id in self.layout:
            junction = self._page(self.layout[branch.id])
        else:
            junction = centroid([self.pos[n] for n in branch.nodes])
        self.pos[branch.id] = junction
        for node_id in branch.nodes:
            leg = [self.pos[node_id], junction]
            self.paths[f"{branch.id}/{node_id}"] = leg
            self.segments.append((leg[0], leg[1]))
            kv = self.graph.nodes[node_id].nominal_kv
            self.primitives.append(self._line(branch, leg, kv, alpha))
        self._junction_symbol(branch, junction, alpha)

    def _junction_symbol(
        self, branch: GridBranch, junction: Point, alpha: float
    ) -> None:
        """The transformer symbol where the legs of a three-winding transformer meet."""
        self._symbol(
            "transformer",
            junction,
            self.style.node_size * 1.8,
            alpha=alpha,
            id=branch.id,
            kind="branch_symbol",
        )

    # ------------------------------------------------------
    # Attachments
    # ------------------------------------------------------

    def _incident_angles(self, node_id: str) -> list[float]:
        origin = self.pos[node_id]
        angles = []
        for branch in self.graph.branches_at(node_id):
            if len(branch.nodes) > 2:
                target = self.pos.get(branch.id)
            else:
                path = self.paths.get(branch.id)
                if path is None:
                    continue
                target = (
                    path[1]
                    if math.dist(path[0], origin) < math.dist(path[-1], origin)
                    else path[-2]
                )
            if target is not None and target != origin:
                angles.append(math.atan2(target[1] - origin[1], target[0] - origin[0]))
        return angles

    @staticmethod
    def _choose_angle(taken: list[float]) -> float:
        """The free direction furthest from everything taken, preferring below."""
        candidates = [
            math.radians(a)
            for a in (270, 90, 0, 180, 240, 300, 60, 120, 330, 210, 30, 150)
        ]
        if not taken:
            return candidates[0]

        def clearance(angle: float) -> float:
            return min(
                abs((angle - t + math.pi) % (2 * math.pi) - math.pi) for t in taken
            )

        best = max(clearance(a) for a in candidates)
        return next(a for a in candidates if clearance(a) >= best - 1e-9)

    def _attachment_symbol(self, kind: str) -> str:
        """The symbol that draws an attachment of this kind."""
        return kind

    def _attachments(self) -> None:
        style = self.style
        size = style.node_size * 1.7
        groups: dict[str, dict[str, list[Attachment]]] = defaultdict(
            lambda: defaultdict(list)
        )
        for attachment in self.graph.attachments.values():
            groups[attachment.node][attachment.kind].append(attachment)

        for node_id in sorted(groups):
            origin = self.pos[node_id]
            taken = self._incident_angles(node_id)
            for kind in ("generator", "load", "shunt"):
                members = groups[node_id].get(kind)
                if not members:
                    continue
                angle = self._choose_angle(taken)
                taken.append(angle)
                self._attachment(origin, angle, size, kind, members)

    def _attachment(
        self,
        origin: Point,
        angle: float,
        size: float,
        kind: str,
        members: list[Attachment],
    ) -> None:
        style = self.style
        direction = (math.cos(angle), math.sin(angle))
        reach = style.node_size / 2 + 2.5 + size / 2
        centre = (origin[0] + direction[0] * reach, origin[1] + direction[1] * reach)
        lead = (
            centre[0] - direction[0] * size / 2,
            centre[1] - direction[1] * size / 2,
        )
        start = (
            origin[0] + direction[0] * style.node_size / 2,
            origin[1] + direction[1] * style.node_size / 2,
        )
        count_at = (
            centre[0] + direction[0] * (size / 2 + 4),
            centre[1] + direction[1] * (size / 2 + 4),
        )
        self._hang(
            (start, lead), centre, size, math.degrees(angle) + 90.0, members, count_at
        )

    def _hang(
        self,
        stub: tuple[Point, Point],
        centre: Point,
        size: float,
        rotation: float,
        members: list[Attachment],
        count_at: Point,
    ) -> None:
        """An attachment's stub and symbol, and how many there are if more than one."""
        alpha = 1.0 if any(m.in_service for m in members) else FADED
        first = members[0]
        self.primitives.append(
            Polyline(
                stub,
                ATTACHMENT_COLOR,
                self.style.line_width * 0.8,
                None,
                alpha,
                Z_STUB,
                first.id,
                "stub",
            )
        )
        self.segments.append(stub)
        self._symbol(
            self._attachment_symbol(first.kind),
            centre,
            size,
            rotation=rotation,
            color=ATTACHMENT_COLOR,
            alpha=alpha,
            id=first.id,
            kind="attachment",
        )
        if len(members) > 1:
            text = Text(
                count_at,
                f"×{len(members)}",  # noqa: RUF001 - a multiplication sign, on purpose
                self.style.font_size * 0.8,
                halo=False,
                id=first.id,
                kind="count",
            )
            self.primitives.append(text)
            self.obstacles.append(text.bbox())

    # ------------------------------------------------------
    # Labels
    # ------------------------------------------------------

    def _label_requests(self) -> list[LabelRequest]:
        degree = {n: len(self.graph.neighbors(n)) for n in self.graph.nodes}

        def priority(node: GridNode) -> float:
            return (node.nominal_kv or 0.0) / 100.0 + degree[node.id] * 0.1

        requests: list[LabelRequest] = []
        if self.label_mode == "nodes":
            for node in self.graph.nodes.values():
                requests.append(self._request(node, node.name, priority(node)))
            return requests

        stations: dict[str, list[GridNode]] = defaultdict(list)
        for node in self.graph.nodes.values():
            station = node.substation
            stations[station.id if station else node.id].append(node)
        for members in stations.values():
            best = max(members, key=lambda n: (priority(n), n.id))
            station = best.substation
            requests.append(
                self._request(
                    best, station.name if station else best.name, priority(best)
                )
            )
        return requests

    def _request(self, node: GridNode, text: str, priority: float) -> LabelRequest:
        return LabelRequest(
            node.id,
            text,
            self.pos[node.id],
            self.style.node_size / 2,
            self.style.font_size,
            priority,
        )

    def _labels(self) -> None:
        requests: list[LabelRequest] = []
        if self.label_mode != "none":
            requests = self._label_requests()

        for note in self.annotations:
            point = self._element_point(note.id)
            if point is None:
                continue
            requests.append(
                LabelRequest(
                    f"note:{note.id}",
                    note.text,
                    point,
                    self.style.node_size * 0.9,
                    self.style.font_size * 0.95,
                    1000.0,
                    "annotation",
                    "#000000",
                    False,
                    True,
                )
            )
        callouts = []
        for index, callout in enumerate(self.callouts):
            point = self._element_point(callout.near)
            if point is None:
                continue
            callouts.append((f"callout:{index}", callout))
            requests.append(
                LabelRequest(
                    f"callout:{index}",
                    callout.text,
                    point,
                    self.style.node_size * 0.9,
                    self.style.font_size * 0.95,
                    900.0,
                    "annotation",
                    "#000000",
                    False,
                    True,
                    SIDE_DIRECTIONS.get(callout.side or ""),
                )
            )
        if not requests:
            return

        bounds = (
            self.style.margin_pt,
            self.bottom,
            self.width - self.style.margin_pt,
            self.height - self.top,
        )
        placement = place_labels(
            requests,
            self.obstacles,
            self.segments,
            bounds,
            mode="all" if self.overlap == "keep" else "auto",
        )
        placed = {t.id: t for t in placement.texts}
        for text in placement.texts:
            if str(text.id).startswith("callout:"):
                text = replace(text, kind="callout")
            self.primitives.append(text)
        self.primitives.extend(placement.leaders)
        for key, callout in callouts:
            if callout.to is not None and key in placed:
                self._callout_link(placed[key], callout)
        self.meta["dropped_labels"] = list(placement.dropped)
        if placement.dropped:
            logger.info(
                "{} labels did not fit and were left out", len(placement.dropped)
            )

    def _callout_link(self, box: Text, callout: Callout) -> None:
        """A dotted line from the edge of a callout box to the element it points at."""
        target = self._element_point(callout.to)
        if target is None:
            return
        x0, y0, x1, y1 = box.bbox()
        start = (min(max(target[0], x0), x1), min(max(target[1], y0), y1))
        if start == target:
            return
        self.primitives.append(
            Polyline(
                (start, target),
                "#444444",
                self.style.line_width * 0.8,
                (1.5, 2.0),
                z=2.0,
                id=box.id,
                kind="callout_link",
            )
        )
        if callout.arrow:
            size = self.style.node_size * 1.2
            angle = math.degrees(math.atan2(target[1] - start[1], target[0] - start[0]))
            self._symbol(
                "arrow",
                target,
                size,
                rotation=angle,
                color="#444444",
                fill="#444444",
                width=0.6,
                id=box.id,
                kind="callout_arrow",
                reserve=False,
            )
