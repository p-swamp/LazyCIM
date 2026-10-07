"""Write a :class:`~lazycim.viz.scene.Scene` as TikZ, for a LaTeX paper.

The output is plain TikZ with no package beyond ``tikz`` and its
``shapes.geometric`` library, so it compiles anywhere. Symbols are drawn from
the same strokes, rings and polygons the other renderers use, which is what
keeps the three outputs identical; it is deliberately not circuitikz, whose
component shapes differ from the IEC drawings used elsewhere.

One point in the scene is one point in the picture (``x=1pt, y=1pt``), so the
figure is as large in the document as it is in the scene, and scales with
``\\resizebox`` or ``\\includegraphics``-style scaling like any other.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math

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

__all__ = ["FORMATS", "latex_escape", "scene_to_tikz"]

#: File extensions the TikZ writer handles: a standalone document, and the bare
#: picture to ``\input`` into your own.
FORMATS: tuple[str, ...] = (".tex", ".tikz")

_ESCAPES = {
    "&": r"\&",
    "%": r"\%",
    "$": r"\$",
    "#": r"\#",
    "_": r"\_",
    "{": r"\{",
    "}": r"\}",
    "~": r"\textasciitilde{}",
    "^": r"\textasciicircum{}",
    "\\": r"\textbackslash{}",
    "\u00d7": r"\ensuremath{\times}",
}

_SHAPES = {
    "o": "circle",
    "s": "rectangle",
    "D": "diamond",
    "^": "regular polygon, regular polygon sides=3",
    "v": "regular polygon, regular polygon sides=3, shape border rotate=180",
    "h": "regular polygon, regular polygon sides=6",
}

_ANCHORS = {
    ("center", "center"): "center",
    ("left", "center"): "west",
    ("right", "center"): "east",
    ("center", "top"): "north",
    ("center", "bottom"): "south",
    ("left", "top"): "north west",
    ("left", "bottom"): "south west",
    ("right", "top"): "north east",
    ("right", "bottom"): "south east",
}

_BAR_SLICES = 24


def latex_escape(text: str) -> str:
    """Make text safe to put in a TikZ node."""
    return "".join(_ESCAPES.get(character, character) for character in text)


def _n(value: float) -> str:
    """A number with at most two decimals and no trailing zeros."""
    text = f"{value:.2f}".rstrip("0").rstrip(".")
    return "0" if text in ("-0", "") else text


def _point(point: tuple[float, float]) -> str:
    return f"({_n(point[0])},{_n(point[1])})"


class _Writer:
    """Collects commands, naming each colour the first time it is used."""

    def __init__(self, scene: Scene) -> None:
        self.scene = scene
        self.colors: dict[str, str] = {}
        self.lines: list[str] = []

    def color(self, hex_color: str) -> str:
        key = hex_color.lstrip("#").upper()
        if key not in self.colors:
            self.colors[key] = f"lc{len(self.colors)}"
        return self.colors[key]

    def emit(self, command: str) -> None:
        self.lines.append(command)

    # ------------------------------------------------------

    def polyline(self, line: Polyline) -> None:
        options = [self.color(line.color), f"line width={_n(line.width)}pt"]
        if line.dashes:
            pattern = " ".join(
                f"{'on' if i % 2 == 0 else 'off'} {_n(v)}pt"
                for i, v in enumerate(line.dashes)
            )
            options.append(f"dash pattern={pattern}")
        if line.alpha < 1.0:
            options.append(f"opacity={_n(line.alpha)}")
        path = " -- ".join(_point(p) for p in line.points)
        self.emit(f"\\draw[{', '.join(options)}] {path};")

    def marker(self, marker: Marker) -> None:
        shape = _SHAPES.get(marker.shape, "circle")
        face = self.color(marker.face)
        edge = self.color(marker.edge)
        options = [
            shape,
            f"draw={edge}",
            f"fill={face}",
            f"line width={_n(marker.edge_width)}pt",
            f"minimum size={_n(marker.size)}pt",
            "inner sep=0pt",
        ]
        if marker.alpha < 1.0:
            options.append(f"opacity={_n(marker.alpha)}")
        self.emit(f"\\node[{', '.join(options)}] at {_point(marker.position)} {{}};")

    def text(self, text: Text) -> None:
        size = text.size
        font = f"\\fontsize{{{_n(size)}}}{{{_n(size * 1.2)}}}\\selectfont"
        if text.bold:
            font += "\\bfseries"
        options = [
            f"anchor={_ANCHORS[(text.ha, text.va)]}",
            f"text={self.color(text.color)}",
            f"font={font}",
        ]
        if text.boxed:
            options += [
                "inner sep=1.5pt",
                "draw=gray",
                "fill=white",
                "rounded corners=1pt",
                "line width=0.4pt",
            ]
        elif text.halo:
            options += [
                "inner sep=0.6pt",
                "fill=white",
                "fill opacity=0.65",
                "text opacity=1",
            ]
        else:
            options.append("inner sep=0pt")
        self.emit(
            f"\\node[{', '.join(options)}] at {_point(text.position)} "
            f"{{{latex_escape(text.text)}}};"
        )

    def region(self, region: Region) -> None:
        color = self.color(region.color)
        options = [f"fill={color}", f"fill opacity={_n(region.alpha)}", f"draw={color}"]
        if region.dashed:
            options.append("dash pattern=on 4pt off 2pt")
        options.append("line width=0.6pt")
        path = " -- ".join(_point(p) for p in region.points)
        self.emit(f"\\filldraw[{', '.join(options)}] {path} -- cycle;")

    def symbol(self, ref: SymbolRef) -> None:
        symbol = get_symbol(self.scene.style.symbol_set, ref.symbol)
        scale = ref.size / 2.0
        angle = math.radians(ref.rotation)
        cos, sin = math.cos(angle), math.sin(angle)

        def place(point: tuple[float, float]) -> tuple[float, float]:
            x, y = point[0] * scale, point[1] * scale
            return (
                ref.position[0] + x * cos - y * sin,
                ref.position[1] + x * sin + y * cos,
            )

        ink = self.color(ref.color)
        width = f"line width={_n(ref.width)}pt"
        behind = self.color(ref.fill) if ref.fill is not None else None
        opacity = [f"opacity={_n(ref.alpha)}"] if ref.alpha < 1.0 else []

        for shape in symbol.shapes:
            if isinstance(shape, Stroke):
                path = " -- ".join(_point(place(p)) for p in shape.points)
                self.emit(f"\\draw[{', '.join([ink, width, *opacity])}] {path};")
            elif isinstance(shape, Poly):
                fill = ink if shape.filled else behind
                options = [f"draw={ink}", width, *opacity]
                if fill:
                    options.insert(0, f"fill={fill}")
                path = " -- ".join(_point(place(p)) for p in shape.points)
                self.emit(f"\\filldraw[{', '.join(options)}] {path} -- cycle;")
            elif isinstance(shape, Ring):
                fill = ink if shape.filled else behind
                options = [f"draw={ink}", width, *opacity]
                if fill:
                    options.insert(0, f"fill={fill}")
                centre = _point(place(shape.center))
                radius = _n(shape.radius * scale)
                self.emit(
                    f"\\filldraw[{', '.join(options)}] {centre} circle ({radius}pt);"
                )
            elif isinstance(shape, Glyph):
                font = f"\\fontsize{{{_n(shape.size * scale * 1.15)}}}{{{_n(shape.size * scale * 1.4)}}}\\selectfont"
                self.emit(
                    f"\\node[text={ink}, font={font}, inner sep=0pt] "
                    f"at {_point(place(shape.position))} {{{latex_escape(shape.text)}}};"
                )

    def colorbar(self, bar: Colorbar) -> None:
        x0, y0 = bar.position
        step = bar.width / _BAR_SLICES
        for index in range(_BAR_SLICES):
            fraction = (index + 0.5) / _BAR_SLICES
            color = self.color(_ramp(bar, fraction))
            left = x0 + index * step
            # A touch of overlap hides hairline gaps between slices.
            self.emit(
                f"\\fill[{color}] {_point((left, y0))} rectangle "
                f"{_point((left + step + 0.3, y0 + bar.height))};"
            )
        self.emit(
            f"\\draw[line width=0.4pt] {_point((x0, y0))} rectangle "
            f"{_point((x0 + bar.width, y0 + bar.height))};"
        )
        size = bar.size
        font = f"\\fontsize{{{_n(size)}}}{{{_n(size * 1.2)}}}\\selectfont"
        ticks = (bar.vmin, (bar.vmin + bar.vmax) / 2, bar.vmax)
        for index, value in enumerate(ticks):
            x = x0 + bar.width * index / 2
            self.emit(
                f"\\node[anchor=north, font={font}, inner sep=0pt] "
                f"at {_point((x, y0 - 1.5))} {{{_tick(value)}}};"
            )
        if bar.label:
            self.emit(
                f"\\node[anchor=south, font={font}, inner sep=0pt] "
                f"at {_point((x0 + bar.width / 2, y0 + bar.height + 2))} "
                f"{{{latex_escape(bar.label)}}};"
            )


def _tick(value: float) -> str:
    return f"{value:.3g}"


def _ramp(bar: Colorbar, fraction: float) -> str:
    """The colour a colour bar shows at a fraction of its length."""
    if bar.grayscale:
        shade = round(255 * (0.85 - 0.8 * fraction))
        return f"#{shade:02x}{shade:02x}{shade:02x}"

    import matplotlib

    return matplotlib.colors.to_hex(matplotlib.colormaps[bar.cmap](fraction))


def scene_to_tikz(scene: Scene, *, standalone: bool = False) -> str:
    """Write a scene as a TikZ picture.

    Parameters
    ----------
    scene : Scene
        The drawing.
    standalone : bool
        Wrap the picture in a ``standalone`` document, ready to compile on its
        own. Otherwise the result is the bare ``tikzpicture``, to ``\\input``
        into a paper; that needs ``\\usepackage{tikz}`` and
        ``\\usetikzlibrary{shapes.geometric}`` in its preamble.

    Returns
    -------
    str
        LF-terminated text.
    """
    writer = _Writer(scene)
    for primitive in scene.in_drawing_order():
        if isinstance(primitive, Polyline):
            writer.polyline(primitive)
        elif isinstance(primitive, Marker):
            writer.marker(primitive)
        elif isinstance(primitive, SymbolRef):
            writer.symbol(primitive)
        elif isinstance(primitive, Text):
            writer.text(primitive)
        elif isinstance(primitive, Region):
            writer.region(primitive)
        elif isinstance(primitive, Colorbar):
            writer.colorbar(primitive)

    lines = [
        f"% LazyCIM figure, {_n(scene.width)} x {_n(scene.height)} pt",
        "\\begin{tikzpicture}[x=1pt, y=1pt, line cap=butt, line join=round]",
        *(
            f"\\definecolor{{{name}}}{{HTML}}{{{key}}}"
            for key, name in writer.colors.items()
        ),
        f"\\useasboundingbox (0,0) rectangle ({_n(scene.width)},{_n(scene.height)});",
        *writer.lines,
        "\\end{tikzpicture}",
    ]
    picture = "\n".join(lines) + "\n"
    if not standalone:
        return picture
    return (
        "\\documentclass[tikz, border=2pt]{standalone}\n"
        "\\usetikzlibrary{shapes.geometric}\n"
        "\\begin{document}\n" + picture + "\\end{document}\n"
    )
