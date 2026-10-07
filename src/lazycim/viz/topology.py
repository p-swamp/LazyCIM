"""Turn a graph and a layout into a topology :class:`~lazycim.viz.scene.Scene`.

The scene is the whole drawing as data: where every node, line, symbol, label
and legend entry goes, and in what colour. Nothing here knows about matplotlib,
so everything can be checked by reading primitives.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections import defaultdict
from collections.abc import Iterable, Sequence
from dataclasses import dataclass, replace
from itertools import pairwise

from loguru import logger

from lazycim.viz.declutter import LabelRequest, place_labels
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
from lazycim.viz.scene import (
    Colorbar,
    Marker,
    Point,
    Polyline,
    Primitive,
    Region,
    Scene,
    SymbolRef,
    Text,
    text_extent,
)
from lazycim.viz.style import OKABE_ITO, Style, resolve_style
from lazycim.viz.symbols import get_symbol

__all__ = ["CROWDED_NODES_PER_INCH", "LABEL_MODES", "build_topology_scene"]

#: Above this many nodes per inch of figure width, attachments are left out by
#: default: at that density their symbols hide more than they tell.
CROWDED_NODES_PER_INCH = 10.0

#: ``"auto"``: one label per station, dropping any that do not fit. ``"all"``:
#: the same, but none dropped. ``"nodes"``: one per node. ``"none"``.
LABEL_MODES: tuple[str, ...] = ("auto", "all", "nodes", "none")

_EDGE = "#1a1a1a"
_ATTACHMENT_COLOR = "#262626"
_REGION_COLORS = (
    OKABE_ITO["sky_blue"],
    OKABE_ITO["bluish_green"],
    OKABE_ITO["orange"],
    OKABE_ITO["reddish_purple"],
)
_FADED = 0.35
_SIDE_DIRECTIONS = {
    "above": ((0, 1),),
    "below": ((0, -1),),
    "left": ((-1, 0),),
    "right": ((1, 0),),
}
_SWATCH = 16.0
_BAR_HEIGHT = 6.0

# Drawing order: back to front.
_Z_REGION, _Z_HALO, _Z_LINE, _Z_STUB = 0.2, 0.8, 1.0, 1.2
_Z_NODE_HALO, _Z_NODE, _Z_SYMBOL, _Z_MARK = 2.5, 3.0, 3.5, 4.0


def _unit(a: Point, b: Point) -> Point:
    length = math.dist(a, b) or 1.0
    return ((b[0] - a[0]) / length, (b[1] - a[1]) / length)


def _along(points: Sequence[Point], fraction: float = 0.5) -> tuple[Point, float, int]:
    """The point a fraction of the way along a polyline, its direction, and segment."""
    lengths = [math.dist(a, b) for a, b in pairwise(points)]
    remaining = sum(lengths) * fraction
    for index, length in enumerate(lengths):
        if remaining <= length or index == len(lengths) - 1:
            share = remaining / length if length else 0.0
            a, b = points[index], points[index + 1]
            point = (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)
            angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            return point, angle, index
        remaining -= length
    raise ValueError("A polyline needs at least two points.")  # pragma: no cover


def _hull(points: Iterable[Point]) -> list[Point]:
    """Convex hull by Andrew's monotone chain, counter-clockwise."""
    ordered = sorted(set(points))
    if len(ordered) <= 2:
        return ordered

    def cross(o: Point, a: Point, b: Point) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[Point] = []
    for point in ordered:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper: list[Point] = []
    for point in reversed(ordered):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return lower[:-1] + upper[:-1]


@dataclass(frozen=True)
class _LegendItem:
    label: str
    kind: str  # "line" or "symbol"
    color: str = "#000000"
    dashes: tuple[float, ...] | None = None
    marker: str = "o"
    symbol: str = ""
    width: float = 1.0


def build_topology_scene(
    graph: GridGraph,
    layout: Layout,
    *,
    style: Style | str | None = None,
    grayscale: bool | None = None,
    overlays: Iterable[Overlay] = (),
    labels: str = "auto",
    title: str | None = None,
    legend: bool = True,
    attachments: bool | None = None,
) -> Scene:
    """Build the drawing of a graph.

    Parameters
    ----------
    graph : GridGraph
        What to draw.
    layout : Layout
        A position for every node, and optionally waypoints for branches.
    style : Style | str | None
        A style or preset name; the default preset when ``None``.
    grayscale : bool | None
        Force grayscale on or off.
    overlays : Iterable[Overlay]
        Values, highlights, notes, regions and marks to draw on top.
    labels : str
        One of :data:`LABEL_MODES`.
    title : str | None
        A title above the drawing.
    legend : bool
        Whether to add a legend of voltages and equipment.
    attachments : bool | None
        Draw loads, generators and shunts beside their nodes. ``None`` draws
        them unless the figure is crowded: more than
        :data:`CROWDED_NODES_PER_INCH` nodes per inch of width.

    Raises
    ------
    ValueError
        For an unknown label mode, or a layout with no position for some node.
    TypeError
        For something in ``overlays`` that is not an overlay.
    """
    if labels not in LABEL_MODES:
        raise ValueError(f"labels must be one of {LABEL_MODES}, got {labels!r}.")
    resolved = resolve_style(style, grayscale)
    get_symbol(resolved.symbol_set, "transformer")  # fail early on an unknown set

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

    return _Builder(
        graph, layout, resolved, chosen, labels, title, legend, attachments
    ).build()


class _Builder:
    """Holds the state of one scene while its parts are added."""

    def __init__(
        self,
        graph: GridGraph,
        layout: Layout,
        style: Style,
        overlays: tuple[Overlay, ...],
        labels: str,
        title: str | None,
        legend: bool,
        attachments: bool,
    ) -> None:
        self.graph = graph
        self.show_attachments = attachments
        self.layout = layout
        self.style = style
        self.label_mode = labels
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

    def _color(self, values: ValueOverlay, value: float) -> str:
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

    def _frame(self, legend_items: list[_LegendItem]) -> None:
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
        half = size / 2
        self.obstacles.append(
            (centre[0] - half, centre[1] - half, centre[0] + half, centre[1] + half)
        )

    # ------------------------------------------------------
    # Nodes
    # ------------------------------------------------------

    def _nodes(self) -> None:
        style = self.style
        for node in self.graph.nodes.values():
            position = self._page(self.layout[node.id])
            self.pos[node.id] = position
            look = style.voltage_style(node.nominal_kv)
            face = look.color
            if node.id in self.node_values:
                values, value = self.node_values[node.id]
                face = self._color(values, value)
            self.primitives.append(
                Marker(
                    position,
                    style.node_size,
                    look.marker,
                    face,
                    _EDGE,
                    id=node.id,
                    z=_Z_NODE,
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
            ux, uy = _unit(points[0], points[-1])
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
            alpha = 1.0 if branch.in_service else _FADED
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
        color = look.color
        if branch.id in self.branch_values:
            values, value = self.branch_values[branch.id]
            color = self._color(values, value)
        return Polyline(
            tuple(points),
            color,
            self.style.line_width * look.width_scale,
            look.dashes,
            alpha,
            _Z_LINE,
            branch.id,
            "branch",
        )

    def _middle(self, points: Sequence[Point]) -> tuple[Point, float, int]:
        """Where a branch's symbol sits and which way it faces: halfway along."""
        return _along(points)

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
        self.primitives.append(
            SymbolRef(
                name,
                middle,
                size,
                angle,
                _EDGE,
                "#ffffff",
                self.style.line_width * 0.8,
                alpha,
                _Z_SYMBOL,
                branch.id,
                "branch_symbol",
            )
        )
        self._reserve(middle, size)

    def _star(self, branch: GridBranch, alpha: float) -> None:
        """A transformer with three or more windings, meeting at a junction."""
        if branch.id in self.layout:
            junction = self._page(self.layout[branch.id])
        else:
            ends = [self.pos[n] for n in branch.nodes]
            junction = (
                sum(x for x, _ in ends) / len(ends),
                sum(y for _, y in ends) / len(ends),
            )
        self.pos[branch.id] = junction
        for node_id in branch.nodes:
            leg = [self.pos[node_id], junction]
            self.paths[f"{branch.id}/{node_id}"] = leg
            self.segments.append((leg[0], leg[1]))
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
        alpha = 1.0 if any(m.in_service for m in members) else _FADED
        first = members[0]
        self.primitives.append(
            Polyline(
                (start, lead),
                _ATTACHMENT_COLOR,
                style.line_width * 0.8,
                None,
                alpha,
                _Z_STUB,
                first.id,
                "stub",
            )
        )
        self.segments.append((start, lead))
        self.primitives.append(
            SymbolRef(
                self._attachment_symbol(first.kind),
                centre,
                size,
                math.degrees(angle) + 90.0,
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
                    centre[0] + direction[0] * (size / 2 + 4),
                    centre[1] + direction[1] * (size / 2 + 4),
                ),
                f"×{len(members)}",  # noqa: RUF001 - a multiplication sign, on purpose
                style.font_size * 0.8,
                halo=False,
                id=first.id,
                kind="count",
            )
            self.primitives.append(text)
            self.obstacles.append(text.bbox())

    # ------------------------------------------------------
    # Overlays on the drawing
    # ------------------------------------------------------

    def _element_point(self, identifier: str) -> Point | None:
        """Where an element is on the page: a node, the middle of a branch, or a group."""
        if identifier in self.graph.branches:
            path = self.paths.get(identifier)
            if path is None:
                path = [self.pos[n] for n in self.graph.branches[identifier].nodes]
            return _along(path)[0]
        found = [
            self.pos[n] for n in sorted(self.graph.resolve(identifier)) if n in self.pos
        ]
        if not found:
            return None
        return (
            sum(x for x, _ in found) / len(found),
            sum(y for _, y in found) / len(found),
        )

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
            point, angle, _ = _along(path, fraction)
            alpha = 1.0 if branch.in_service else _FADED
            self.primitives.append(
                SymbolRef(
                    "arrow",
                    point,
                    size,
                    angle if flow > 0 else angle + 180.0,
                    _EDGE,
                    _EDGE,
                    self.style.line_width * 0.6,
                    alpha,
                    _Z_SYMBOL,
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
                z=_Z_NODE_HALO,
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
                    z=_Z_HALO,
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
                    z=_Z_MARK,
                    id=mark.id,
                    kind="mark",
                )
            )
            self._reserve(point, size)

    def _node_extent(self, node_id: str) -> tuple[float, float, float, float]:
        """The box a node covers on the page."""
        x, y = self.pos[node_id]
        half = self.style.node_size / 2
        return (x - half, y - half, x + half, y + half)

    def _braces(self) -> None:
        style = self.style
        height = style.node_size * 1.2
        gap = style.node_size * (5.0 if self.show_attachments else 2.5)
        for brace in self.braces:
            found: set[str] = set()
            for identifier in brace.ids:
                if identifier in self.graph.branches:
                    found.update(self.graph.branches[identifier].nodes)
                else:
                    found |= self.graph.resolve(identifier)
            boxes = [self._node_extent(n) for n in sorted(found) if n in self.pos]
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
                    z=_Z_SYMBOL,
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
            ring = [
                (
                    position[0] + pad * math.cos(a * math.pi / 8),
                    position[1] + pad * math.sin(a * math.pi / 8),
                )
                for position in self.pos.values()
                for a in range(16)
            ]
            hull = _hull(ring)
            color = "#808080"
            self.primitives.append(
                Region(tuple(hull), color, alpha=0.05, id=outline.label, z=_Z_REGION)
            )
            if outline.label:
                self._region_label(outline.label, hull, color)

    def _regions(self) -> None:
        self._outlines()
        pad = self.style.node_size * 2.4
        for index, region in enumerate(self.regions):
            found: set[str] = set()
            for identifier in region.ids:
                if identifier in self.graph.branches:
                    found.update(self.graph.branches[identifier].nodes)
                else:
                    found |= self.graph.resolve(identifier)
            found = {n for n in found if n in self.pos}
            if not found:
                continue
            ring = [
                (
                    self.pos[n][0] + pad * math.cos(a * math.pi / 4),
                    self.pos[n][1] + pad * math.sin(a * math.pi / 4),
                )
                for n in sorted(found)
                for a in range(8)
            ]
            outline = _hull(ring)
            color = (
                "#808080"
                if self.style.grayscale
                else _REGION_COLORS[index % len(_REGION_COLORS)]
            )
            self.primitives.append(
                Region(tuple(outline), color, id=region.label, z=_Z_REGION)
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
                    _SIDE_DIRECTIONS.get(callout.side or ""),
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
            mode="all" if self.label_mode == "all" else "auto",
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
            self.primitives.append(
                SymbolRef(
                    "arrow",
                    target,
                    size,
                    angle,
                    "#444444",
                    "#444444",
                    self.style.line_width * 0.6,
                    z=_Z_SYMBOL,
                    id=box.id,
                    kind="callout_arrow",
                )
            )

    # ------------------------------------------------------
    # Legend, colour bars and title
    # ------------------------------------------------------

    def _legend_row_height(self) -> float:
        return self.style.legend_size * 1.7

    def _colorbar_block(self) -> float:
        size = self.style.legend_size
        return _BAR_HEIGHT + size * 2.9 + 5.0

    def _legend_items(self) -> list[_LegendItem]:
        style = self.style
        items: list[_LegendItem] = []

        bands: dict[tuple, list[float]] = defaultdict(list)
        looks: dict[tuple, object] = {}
        voltages = {
            *(n.nominal_kv for n in self.graph.nodes.values()),
            *(b.nominal_kv for b in self.graph.branches.values()),
        } - {None}
        colour_only = bool(self.node_values) and bool(self.branch_values)
        if not colour_only:
            for kv in sorted(voltages, reverse=True):
                look = style.voltage_style(kv)
                key = (look.color, look.dashes, look.marker)
                bands[key].append(kv)
                looks[key] = look
            for key, members in bands.items():
                look = looks[key]
                label = (
                    "/".join(f"{kv:g}" for kv in sorted(members, reverse=True)) + " kV"
                )
                items.append(
                    _LegendItem(
                        label,
                        "line",
                        look.color,
                        look.dashes,
                        look.marker,
                        width=style.line_width * look.width_scale,
                    )
                )

        kinds = {b.kind for b in self.graph.branches.values()}
        if "transformer" in kinds:
            items.append(_LegendItem("Transformer", "symbol", symbol="transformer"))
        if "series_compensator" in kinds:
            items.append(
                _LegendItem("Series compensator", "symbol", symbol="series_compensator")
            )
        switches = [b for b in self.graph.branches.values() if b.kind == "switch"]
        if any(b.closed is not False for b in switches):
            items.append(_LegendItem("Closed switch", "symbol", symbol="switch_closed"))
        if any(b.closed is False for b in switches):
            items.append(_LegendItem("Open switch", "symbol", symbol="switch_open"))
        if self.flows:
            items.append(_LegendItem("Power flow", "symbol", symbol="arrow"))
        present = (
            {a.kind for a in self.graph.attachments.values()}
            if self.show_attachments
            else set()
        )
        for kind, label in (
            ("load", "Load"),
            ("generator", "Generator"),
            ("shunt", "Shunt"),
        ):
            if kind in present:
                items.append(
                    _LegendItem(label, "symbol", symbol=self._attachment_symbol(kind))
                )
        return items

    def _legend_rows(
        self, items: list[_LegendItem], available: float
    ) -> list[list[_LegendItem]]:
        rows: list[list[_LegendItem]] = []
        used = 0.0
        for item in items:
            width = self._item_width(item)
            if not rows or used + width > available:
                rows.append([])
                used = 0.0
            rows[-1].append(item)
            used += width
        return rows

    def _item_width(self, item: _LegendItem) -> float:
        return _SWATCH + 3.0 + text_extent(item.label, self.style.legend_size)[0] + 9.0

    def _legend(self, items: list[_LegendItem]) -> None:
        style = self.style
        rows = self._legend_rows(items, self.width - 2 * style.margin_pt)
        row_height = self._legend_row_height()
        for row_index, row in enumerate(reversed(rows)):
            y = style.margin_pt + row_height * (row_index + 0.5)
            x = style.margin_pt
            for item in row:
                self._legend_item(item, x, y)
                x += self._item_width(item)

    def _legend_item(self, item: _LegendItem, x: float, y: float) -> None:
        style = self.style
        centre = x + _SWATCH / 2
        if item.kind == "line":
            self.primitives.append(
                Polyline(
                    ((x, y), (x + _SWATCH, y)),
                    item.color,
                    item.width,
                    item.dashes,
                    z=_Z_LINE,
                    kind="legend",
                )
            )
            self.primitives.append(
                Marker(
                    (centre, y),
                    style.node_size * 0.8,
                    item.marker,
                    item.color,
                    _EDGE,
                    z=_Z_NODE,
                    kind="legend",
                )
            )
        else:
            size = style.legend_size * 1.5
            self.primitives.append(
                SymbolRef(
                    item.symbol,
                    (centre, y),
                    size,
                    90.0
                    if item.symbol in ("load", "generator", "generator_ac", "shunt")
                    else 0.0,
                    _EDGE,
                    "#ffffff",
                    style.line_width * 0.8,
                    z=_Z_SYMBOL,
                    kind="legend",
                )
            )
        self.primitives.append(
            Text(
                (x + _SWATCH + 3.0, y),
                item.label,
                style.legend_size,
                ha="left",
                halo=False,
                kind="legend",
            )
        )

    def _colorbars(self) -> None:
        style = self.style
        width = min(0.6 * (self.width - 2 * style.margin_pt), 170.0)
        x = (self.width - width) / 2
        block = self._colorbar_block()
        for index, values in enumerate(self.used_values):
            low, high = values.limits()
            base = style.margin_pt + self.legend_height + block * index
            self.primitives.append(
                Colorbar(
                    (x, base + style.legend_size * 1.5 + 1.0),
                    width,
                    _BAR_HEIGHT,
                    values.cmap,
                    low,
                    high,
                    values.label,
                    style.grayscale,
                    style.legend_size,
                    id=values.label or None,
                )
            )

    def _title(self) -> None:
        if not self.title:
            return
        self.primitives.append(
            Text(
                (
                    self.width / 2,
                    self.height - self.style.margin_pt - self.style.title_size * 0.7,
                ),
                self.title,
                self.style.title_size,
                bold=True,
                halo=False,
                kind="title",
            )
        )
