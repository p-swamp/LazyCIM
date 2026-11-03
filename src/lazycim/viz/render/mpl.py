"""Draw a :class:`~lazycim.viz.scene.Scene` with matplotlib.

The figure is built directly with ``matplotlib.figure.Figure``, never through
``pyplot``, so rendering opens no window, registers no global figure, and
leaves matplotlib's settings as it found them. Page coordinates map one to one
onto the axes, which fill the whole figure, so a point in the scene is a point
on the page.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from pathlib import Path
from typing import IO, Any

import matplotlib
import matplotlib.patheffects as effects
from matplotlib.colors import LinearSegmentedColormap, Normalize
from matplotlib.figure import Figure as MplFigure
from matplotlib.lines import Line2D
from matplotlib.patches import Circle, Polygon

from lazycim.viz.render._common import (
    BOX_EDGE,
    GLYPH_SCALE,
    HALO_COLOR,
    REGION_DASHES,
    REGION_EDGE_WIDTH,
    drawing_order,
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
from lazycim.viz.style import gray_shade
from lazycim.viz.symbols import Glyph, Poly, Ring, Stroke, get_symbol

__all__ = ["render_scene", "write_scene"]

#: Settings that matter for a figure going into a paper. TrueType (type 42)
#: fonts are embedded as real fonts, where the default type 3 is rejected by
#: IEEE's PDF checker; dashes are exact in points, not scaled by line width.
_RC: dict[Any, Any] = {
    "pdf.fonttype": 42,
    "ps.fonttype": 42,
    "svg.fonttype": "path",
    "svg.hashsalt": "lazycim",
    "lines.scale_dashes": False,
}

#: No creation date, so writing the same scene twice gives identical files.
_UNDATED: dict[str, dict[str, Any]] = {
    "pdf": {"Creator": "LazyCIM", "CreationDate": None},
    "svg": {"Creator": "LazyCIM", "Date": None},
    "png": {"Creator": "LazyCIM"},
}


def render_scene(scene: Scene, into: MplFigure | None = None) -> MplFigure:
    """Draw a scene as a matplotlib figure.

    Parameters
    ----------
    scene : Scene
        The drawing, in page coordinates (points).
    into : matplotlib.figure.Figure, optional
        A figure to draw on, such as one ``pyplot`` manages for a window. A new
        one, of exactly the page's size, by default.

    Returns
    -------
    matplotlib.figure.Figure
        A figure exactly as large as the page, with no canvas of its own yet:
        write it through :func:`write_scene`, or ``Figure.savefig``.
    """
    with matplotlib.rc_context(_RC):
        figure = into or MplFigure(figsize=(scene.width / 72.0, scene.height / 72.0))
        axes = figure.add_axes((0.0, 0.0, 1.0, 1.0))
        axes.set_xlim(0.0, scene.width)
        axes.set_ylim(0.0, scene.height)
        axes.axis("off")

        for z, primitive in drawing_order(scene):
            if isinstance(primitive, Polyline):
                _polyline(axes, primitive, z)
            elif isinstance(primitive, Marker):
                _marker(axes, primitive, z)
            elif isinstance(primitive, SymbolRef):
                _symbol(axes, primitive, scene, z)
            elif isinstance(primitive, Text):
                _text(axes, primitive, scene, z)
            elif isinstance(primitive, Region):
                _region(axes, primitive, z)
            elif isinstance(primitive, Colorbar):
                _colorbar(figure, primitive, scene)
    return figure


def write_scene(
    scene: Scene,
    target: str | Path | IO[bytes],
    file_format: str,
    *,
    dpi: int | None = None,
    transparent: bool = False,
) -> None:
    """Render a scene and write it as ``"pdf"``, ``"svg"`` or ``"png"``.

    Output is reproducible: no creation dates are written, so writing the same
    scene twice gives identical files.
    """
    figure = render_scene(scene)
    with matplotlib.rc_context(_RC):
        figure.savefig(
            target,
            format=file_format,
            dpi=dpi or scene.style.dpi,
            transparent=transparent,
            metadata=_UNDATED[file_format],
        )


# ======================================================
# Primitives
# ======================================================


def _polyline(axes: Any, line: Polyline, z: float) -> None:
    xs, ys = zip(*line.points, strict=True)
    artist = Line2D(
        xs,
        ys,
        color=line.color,
        linewidth=line.width,
        alpha=line.alpha,
        solid_capstyle="butt",
        dash_capstyle="butt",
        zorder=z,
    )
    if line.dashes:
        artist.set_linestyle((0, line.dashes))
    axes.add_line(artist)


def _marker(axes: Any, marker: Marker, z: float) -> None:
    axes.add_line(
        Line2D(
            [marker.position[0]],
            [marker.position[1]],
            linestyle="none",
            marker=marker.shape,
            markersize=marker.size,
            markerfacecolor=marker.face,
            markeredgecolor=marker.edge,
            markeredgewidth=marker.edge_width,
            alpha=marker.alpha,
            zorder=z,
        )
    )


def _symbol(axes: Any, ref: SymbolRef, scene: Scene, z: float) -> None:
    symbol = get_symbol(ref.symbol)
    scale = ref.size / 2.0
    place = placer(ref)

    for shape in symbol.shapes:
        if isinstance(shape, Stroke):
            xs, ys = zip(*(place(p) for p in shape.points), strict=True)
            axes.add_line(
                Line2D(
                    xs,
                    ys,
                    color=ref.color,
                    linewidth=ref.width,
                    alpha=ref.alpha,
                    zorder=z,
                )
            )
        elif isinstance(shape, Poly):
            axes.add_patch(
                Polygon(
                    [place(p) for p in shape.points],
                    closed=True,
                    facecolor=face(ref, shape.filled) or "none",
                    edgecolor=ref.color,
                    linewidth=ref.width,
                    alpha=ref.alpha,
                    zorder=z,
                )
            )
        elif isinstance(shape, Ring):
            axes.add_patch(
                Circle(
                    place(shape.center),
                    shape.radius * scale,
                    facecolor=face(ref, shape.filled) or "none",
                    edgecolor=ref.color,
                    linewidth=ref.width,
                    alpha=ref.alpha,
                    zorder=z,
                )
            )
        elif isinstance(shape, Glyph):
            x, y = place(shape.position)
            axes.text(
                x,
                y,
                shape.text,
                fontsize=shape.size * scale * GLYPH_SCALE,
                fontfamily=scene.style.font_family,
                color=ref.color,
                alpha=ref.alpha,
                ha="center",
                va="center",
                zorder=z + 1e-7,
            )


def _text(axes: Any, text: Text, scene: Scene, z: float) -> None:
    artist = axes.text(
        text.position[0],
        text.position[1],
        text.text,
        fontsize=text.size,
        fontfamily=scene.style.font_family,
        fontweight="bold" if text.bold else "normal",
        color=text.color,
        ha=text.ha,
        va=text.va,
        zorder=z,
    )
    if text.boxed:
        artist.set_bbox(
            {"boxstyle": "round,pad=0.25", "fc": "white", "ec": BOX_EDGE, "lw": 0.4}
        )
    elif text.halo:
        artist.set_path_effects(
            [effects.withStroke(linewidth=1.8, foreground=HALO_COLOR)]
        )


def _region(axes: Any, region: Region, z: float) -> None:
    axes.add_patch(
        Polygon(
            list(region.points),
            closed=True,
            facecolor=region.color,
            edgecolor=region.color,
            alpha=region.alpha,
            linewidth=0.0,
            zorder=z,
        )
    )
    if not region.outline:
        return
    axes.add_patch(
        Polygon(
            list(region.points),
            closed=True,
            fill=False,
            edgecolor=region.color,
            linewidth=REGION_EDGE_WIDTH,
            linestyle=(0, REGION_DASHES),
            zorder=z,
        )
    )


def _colorbar(figure: MplFigure, bar: Colorbar, scene: Scene) -> None:
    cax = figure.add_axes(
        (
            bar.position[0] / scene.width,
            bar.position[1] / scene.height,
            bar.width / scene.width,
            bar.height / scene.height,
        )
    )
    cmap = (
        LinearSegmentedColormap.from_list(
            "gray_ramp", (gray_shade(0.0), gray_shade(1.0))
        )
        if bar.grayscale
        else matplotlib.colormaps[bar.cmap]
    )
    mappable = matplotlib.cm.ScalarMappable(Normalize(bar.vmin, bar.vmax), cmap)
    colorbar = figure.colorbar(mappable, cax=cax, orientation="horizontal")
    colorbar.outline.set_linewidth(0.4)
    cax.tick_params(labelsize=bar.size, length=2.0, width=0.4, pad=1.5)
    if bar.label:
        cax.set_title(
            bar.label, fontsize=bar.size, pad=2.0, fontfamily=scene.style.font_family
        )
