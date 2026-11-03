"""Draw a :class:`~lazycim.viz.scene.Scene` as an interactive Plotly figure.

For exploring a grid, not for editing it: pan, zoom and hover. Hovering a node
or a branch shows its mRID, name, voltage and any values drawn on it. Nothing
can be dragged.

Lines of one style share a trace, so a figure of a few hundred branches stays
a few dozen traces and keeps panning smoothly.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections import defaultdict
from html import escape
from itertools import pairwise
from typing import TYPE_CHECKING, Any

import plotly.graph_objects as go

from lazycim.viz.graph import GridGraph
from lazycim.viz.render._common import (
    BOX_EDGE,
    GLYPH_SCALE,
    HALO_OPACITY,
    REGION_DASHES,
    REGION_EDGE_WIDTH,
    face,
    placer,
)
from lazycim.viz.scene import (
    Colorbar,
    Marker,
    Polyline,
    Region,
    Scene,
    SymbolRef,
    Text,
)
from lazycim.viz.symbols import Glyph, Poly, Ring, Stroke, get_symbol

if TYPE_CHECKING:
    from lazycim.viz.scene import Point

__all__ = ["scene_to_plotly"]

#: A point is 1/72 inch and a CSS pixel 1/96 inch.
_PX = 96.0 / 72.0

_SYMBOLS = {
    "o": "circle",
    "s": "square",
    "D": "diamond",
    "^": "triangle-up",
    "v": "triangle-down",
    "h": "hexagon",
}
_ANCHOR_X = {"left": "left", "center": "center", "right": "right"}
_ANCHOR_Y = {"bottom": "bottom", "center": "middle", "top": "top"}
_RING_POINTS = 24
_STOPS = 12


class _Traces:
    """Traces kept with the z of what they draw, then added back to front.

    Plotly paints traces in the order they are added, whatever kind they are,
    so this is what puts a halo under its line and a node under its symbol.
    Traces of equal z keep the order they came in. Hover and scale traces draw
    nothing and go on top.
    """

    def __init__(self) -> None:
        self._kept: list[tuple[float, int, go.Scatter]] = []

    def add_trace(self, trace: go.Scatter, *, z: float = math.inf) -> None:
        self._kept.append((z, len(self._kept), trace))

    def into(self, figure: go.Figure) -> None:
        for _, _, trace in sorted(self._kept, key=lambda kept: kept[:2]):
            figure.add_trace(trace)


def _px(points: float) -> float:
    return round(points * _PX, 3)


def _dash(dashes: tuple[float, ...] | None) -> str | None:
    if not dashes:
        return None
    return ",".join(f"{_px(v):.3g}px" for v in dashes)


def _html(text: object) -> str:
    return escape(str(text), quote=False)


def _number(value: float) -> str:
    return f"{value:.4g}"


# ======================================================
# Hover text
# ======================================================


class _Hover:
    """What to say about a node or a branch when the pointer is on it."""

    def __init__(self, scene: Scene, graph: GridGraph | None) -> None:
        self.graph = graph
        self.values: dict[str, dict[str, float]] = scene.meta.get("values", {})

    def _values(self, identifier: str) -> str:
        return "".join(
            f"<br>{_html(label)}: {_number(value)}"
            for label, value in self.values.get(identifier, {}).items()
        )

    def node(self, identifier: str) -> str:
        node = self.graph.nodes.get(identifier) if self.graph else None
        if node is None:
            return f"{_html(identifier)}{self._values(identifier)}"
        voltage = f"<br>{_number(node.nominal_kv)} kV" if node.nominal_kv else ""
        return (
            f"<b>{_html(node.name)}</b><br>{_html(node.id)}{voltage}"
            f"{self._values(identifier)}"
        )

    def branch(self, identifier: str) -> str:
        branch = self.graph.branches.get(identifier) if self.graph else None
        if branch is None:
            return f"{_html(identifier)}{self._values(identifier)}"
        detail = branch.kind
        if branch.nominal_kv:
            detail += f", {_number(branch.nominal_kv)} kV"
        if branch.closed is not None:
            detail += ", closed" if branch.closed else ", open"
        if not branch.in_service:
            detail += ", out of service"
        return (
            f"<b>{_html(branch.name)}</b><br>{_html(branch.id)}<br>{detail}"
            f"{self._values(identifier)}"
        )


# ======================================================
# The figure
# ======================================================


def scene_to_plotly(scene: Scene, graph: GridGraph | None = None) -> go.Figure:
    """Draw a scene as a Plotly figure.

    Parameters
    ----------
    scene : Scene
        The drawing, in page coordinates (points).
    graph : GridGraph | None
        What was drawn. With it, hovering shows names, kinds and voltages;
        without, just the mRID.

    Returns
    -------
    plotly.graph_objects.Figure
    """
    figure = go.Figure()
    traces = _Traces()
    hover = _Hover(scene, graph)
    annotations: list[dict[str, Any]] = []

    for region in scene.of_type(Region):
        _region(traces, region)
    _lines(traces, scene.of_type(Polyline))
    _branch_hover(traces, scene.of_type(Polyline), hover)
    _bar_hover(traces, scene.of_type(Polyline), hover)
    _symbols(traces, scene, annotations)
    _markers(traces, scene.of_type(Marker), hover)
    for text in scene.of_type(Text):
        annotations.append(_annotation(text, scene))
    for bar in scene.of_type(Colorbar):
        _colorbar(traces, bar, scene)
    traces.into(figure)

    figure.update_layout(
        width=round(scene.width * _PX),
        height=round(scene.height * _PX),
        margin={"l": 0, "r": 0, "t": 0, "b": 0},
        plot_bgcolor="white",
        paper_bgcolor="white",
        showlegend=False,
        hovermode="closest",
        dragmode="pan",
        font={"family": scene.style.font_family},
        xaxis={"range": [0.0, scene.width], "visible": False},
        yaxis={
            "range": [0.0, scene.height],
            "visible": False,
            "scaleanchor": "x",
            "scaleratio": 1,
        },
        annotations=annotations,
    )
    return figure


def _region(traces: _Traces, region: Region) -> None:
    xs, ys = zip(*region.points, strict=True)
    traces.add_trace(
        go.Scatter(
            x=[*xs, xs[0]],
            y=[*ys, ys[0]],
            mode="lines",
            fill="toself",
            fillcolor=_with_alpha(region.color, region.alpha),
            line=(
                {
                    "color": region.color,
                    "width": _px(REGION_EDGE_WIDTH),
                    "dash": _dash(REGION_DASHES),
                }
                if region.outline
                else {"width": 0}
            ),
            hoverinfo="skip",
            name="regions",
        ),
        z=region.z,
    )


def _with_alpha(color: str, alpha: float) -> str:
    red, green, blue = (int(color[i : i + 2], 16) for i in (1, 3, 5))
    return f"rgba({red},{green},{blue},{alpha})"


def _lines(traces: _Traces, lines: list[Polyline]) -> None:
    groups: dict[tuple, list[Polyline]] = defaultdict(list)
    for line in lines:
        groups[(line.z, line.color, line.width, line.dashes, line.alpha)].append(line)

    for (z, color, width, dashes, alpha), members in groups.items():
        xs: list[float | None] = []
        ys: list[float | None] = []
        for line in members:
            xs += [p[0] for p in line.points] + [None]
            ys += [p[1] for p in line.points] + [None]
        traces.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="lines",
                line={"color": color, "width": _px(width), "dash": _dash(dashes)},
                opacity=alpha,
                hoverinfo="skip",
                name="lines",
            ),
            z=z,
        )


def _middle(paths: list[list[Point]]) -> Point:
    """The point halfway along the joined length of a branch's polylines."""
    segments = [(a, b) for path in paths for a, b in pairwise(path)]
    half = sum(math.dist(a, b) for a, b in segments) / 2
    for a, b in segments:
        length = math.dist(a, b)
        if half <= length:
            share = half / length if length else 0.0
            return (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)
        half -= length
    return segments[-1][1]


def _branch_hover(traces: _Traces, lines: list[Polyline], hover: _Hover) -> None:
    by_branch: dict[str, list[list[Point]]] = defaultdict(list)
    for line in lines:
        if line.kind == "branch" and line.id is not None:
            by_branch[line.id].append(list(line.points))
    if not by_branch:
        return

    ids = list(by_branch)
    middles = [_middle(by_branch[i]) for i in ids]
    traces.add_trace(
        go.Scatter(
            x=[m[0] for m in middles],
            y=[m[1] for m in middles],
            mode="markers",
            marker={"size": 14, "opacity": 0},
            customdata=ids,
            hovertext=[hover.branch(i) for i in ids],
            hoverinfo="text",
            name="branch hover",
        )
    )


def _bar_hover(traces: _Traces, lines: list[Polyline], hover: _Hover) -> None:
    """Hover on busbars: the middle of each bar says what it is."""
    bars = [line for line in lines if line.kind == "bar" and line.id is not None]
    if not bars:
        return
    middles = [_middle([list(bar.points)]) for bar in bars]
    traces.add_trace(
        go.Scatter(
            x=[m[0] for m in middles],
            y=[m[1] for m in middles],
            mode="markers",
            marker={"size": 14, "opacity": 0},
            customdata=[bar.id for bar in bars],
            hovertext=[hover.node(str(bar.id)) for bar in bars],
            hoverinfo="text",
            name="bar hover",
        )
    )


def _markers(traces: _Traces, markers: list[Marker], hover: _Hover) -> None:
    nodes = [m for m in markers if m.kind == "node"]
    others = [m for m in markers if m.kind != "node"]

    for members, name in ((others, "markers"), (nodes, "nodes")):
        by_z: dict[float, list[Marker]] = defaultdict(list)
        for marker in members:
            by_z[marker.z].append(marker)
        for z, group in by_z.items():
            _marker_trace(traces, group, name, hover, z)


def _marker_trace(
    traces: _Traces, group: list[Marker], name: str, hover: _Hover, z: float
) -> None:
    """One trace of markers at one z; each keeps its own opacity."""
    texts = [hover.node(str(m.id)) for m in group] if name == "nodes" else None
    traces.add_trace(
        go.Scatter(
            x=[m.position[0] for m in group],
            y=[m.position[1] for m in group],
            mode="markers",
            marker={
                "symbol": [_SYMBOLS.get(m.shape, "circle") for m in group],
                "size": [_px(m.size) for m in group],
                "color": [m.face for m in group],
                "line": {
                    "color": [m.edge for m in group],
                    "width": [_px(m.edge_width) for m in group],
                },
                "opacity": [m.alpha for m in group],
            },
            customdata=[m.id for m in group],
            hovertext=texts,
            hoverinfo="text" if texts else "skip",
            name=name,
        ),
        z=z,
    )


def _symbols(traces: _Traces, scene: Scene, annotations: list[dict[str, Any]]) -> None:
    strokes: dict[tuple, tuple[list, list]] = defaultdict(lambda: ([], []))
    fills: dict[tuple, tuple[list, list]] = defaultdict(lambda: ([], []))

    for ref in scene.of_type(SymbolRef):
        symbol = get_symbol(ref.symbol)
        scale = ref.size / 2.0
        place = placer(ref)

        for shape in symbol.shapes:
            if isinstance(shape, Stroke):
                key = (ref.z, ref.color, ref.width, ref.alpha)
                xs, ys = strokes[key]
                xs += [place(p)[0] for p in shape.points] + [None]
                ys += [place(p)[1] for p in shape.points] + [None]
            elif isinstance(shape, Poly | Ring):
                if isinstance(shape, Poly):
                    outline = [place(p) for p in shape.points]
                else:
                    outline = [
                        place(
                            (
                                shape.center[0]
                                + shape.radius
                                * math.cos(2 * math.pi * i / _RING_POINTS),
                                shape.center[1]
                                + shape.radius
                                * math.sin(2 * math.pi * i / _RING_POINTS),
                            )
                        )
                        for i in range(_RING_POINTS)
                    ]
                fill_key = (
                    ref.z,
                    face(ref, shape.filled),
                    ref.color,
                    ref.width,
                    ref.alpha,
                )
                xs, ys = fills[fill_key]
                xs += [p[0] for p in [*outline, outline[0]]] + [None]
                ys += [p[1] for p in [*outline, outline[0]]] + [None]
            elif isinstance(shape, Glyph):
                x, y = place(shape.position)
                annotations.append(
                    {
                        "x": x,
                        "y": y,
                        "xref": "x",
                        "yref": "y",
                        "text": _html(shape.text),
                        "showarrow": False,
                        "font": {
                            "size": _px(shape.size * scale * GLYPH_SCALE),
                            "color": ref.color,
                        },
                        "xanchor": "center",
                        "yanchor": "middle",
                    }
                )

    for (z, inside, edge, width, alpha), (xs, ys) in fills.items():
        traces.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="lines",
                fill="toself" if inside else "none",
                fillcolor=inside,
                line={"color": edge, "width": _px(width)},
                opacity=alpha,
                hoverinfo="skip",
                name="symbols",
            ),
            z=z,
        )
    for (z, color, width, alpha), (xs, ys) in strokes.items():
        traces.add_trace(
            go.Scatter(
                x=xs,
                y=ys,
                mode="lines",
                line={"color": color, "width": _px(width)},
                opacity=alpha,
                hoverinfo="skip",
                name="symbols",
            ),
            z=z + 1e-9,
        )


def _annotation(text: Text, scene: Scene) -> dict[str, Any]:
    body = _html(text.text)
    if text.bold:
        body = f"<b>{body}</b>"
    note: dict[str, Any] = {
        "x": text.position[0],
        "y": text.position[1],
        "xref": "x",
        "yref": "y",
        "text": body,
        "showarrow": False,
        "font": {"size": _px(text.size), "color": text.color},
        "xanchor": _ANCHOR_X[text.ha],
        "yanchor": _ANCHOR_Y[text.va],
        "borderpad": 1,
    }
    if text.boxed:
        note.update(bgcolor="white", bordercolor=BOX_EDGE, borderwidth=0.7, borderpad=3)
    elif text.halo:
        note["bgcolor"] = f"rgba(255,255,255,{HALO_OPACITY})"
    return note


def _colorbar(traces: _Traces, bar: Colorbar, scene: Scene) -> None:
    stops = [[i / (_STOPS - 1), bar.color_at(i / (_STOPS - 1))] for i in range(_STOPS)]
    traces.add_trace(
        go.Scatter(
            x=[0, 0],
            y=[0, 0],
            mode="markers",
            marker={
                "color": [bar.vmin, bar.vmax],
                "colorscale": stops,
                "cmin": bar.vmin,
                "cmax": bar.vmax,
                "showscale": True,
                "opacity": 0,
                "colorbar": {
                    "orientation": "h",
                    "x": (bar.position[0] + bar.width / 2) / scene.width,
                    "y": (bar.position[1] + bar.height / 2) / scene.height,
                    "xanchor": "center",
                    "yanchor": "middle",
                    "len": bar.width / scene.width,
                    "lenmode": "fraction",
                    "thickness": _px(bar.height),
                    "title": {"text": _html(bar.label), "side": "top"},
                    "tickfont": {"size": _px(bar.size)},
                    "outlinewidth": 0.5,
                },
            },
            hoverinfo="skip",
            name="colour scale",
        )
    )
