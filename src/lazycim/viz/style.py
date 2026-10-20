"""How a drawing looks: figure size presets, fonts and the voltage palette.

A :class:`Style` is immutable. Pick a preset by name, or adjust one with
:meth:`Style.with_`. The palette is the Okabe-Ito set, chosen to stay distinct
under the common forms of colour blindness, and every voltage band also has a
grayscale form that differs in dash pattern and marker, not only in shade, so a
figure survives a black-and-white printer.

Examples
--------
>>> from lazycim.viz.style import resolve_style
>>> style = resolve_style("ieee_2col", grayscale=True)
>>> round(style.width_in, 2), style.grayscale
(7.16, True)
>>> style.voltage_style(420).dashes is None
True
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from dataclasses import dataclass, replace

__all__ = [
    "OKABE_ITO",
    "PRESETS",
    "VOLTAGE_BANDS",
    "Style",
    "VoltageBand",
    "VoltageStyle",
    "colormap_color",
    "gray_shade",
    "resolve_style",
]

_MM_PER_INCH = 25.4

#: The Okabe-Ito colour-blind-safe palette (Okabe and Ito, 2008). Yellow is
#: listed but never used for a voltage: it has too little contrast on white.
OKABE_ITO: dict[str, str] = {
    "black": "#000000",
    "orange": "#E69F00",
    "sky_blue": "#56B4E9",
    "bluish_green": "#009E73",
    "yellow": "#F0E442",
    "blue": "#0072B2",
    "vermillion": "#D55E00",
    "reddish_purple": "#CC79A7",
}

#: Drawn when a voltage is not known, in colour and in grayscale alike.
UNKNOWN_GRAY = "#7f7f7f"


def gray_shade(fraction: float) -> str:
    """A gray for a position on a value scale, light (0) to dark (1), as ``#rrggbb``.

    It stops short of white, so the lowest value still shows on a white page.
    """
    shade = round(255 * (0.85 - 0.8 * fraction))
    return f"#{shade:02x}{shade:02x}{shade:02x}"


def colormap_color(cmap: str, fraction: float) -> str:
    """The colour a matplotlib colormap gives a position from 0 to 1, as ``#rrggbb``."""
    import matplotlib

    return matplotlib.colors.to_hex(matplotlib.colormaps[cmap](fraction))


@dataclass(frozen=True)
class VoltageBand:
    """One class of nominal voltage and how it is drawn.

    Attributes
    ----------
    min_kv : float
        The lowest voltage in the band, in kV. A voltage belongs to the highest
        band whose minimum it reaches.
    color : str
        The colour in colour mode.
    gray, dashes, marker : str, tuple, str
        The shade, dash pattern (``None`` for solid) and node marker in
        grayscale mode.
    width_scale : float
        Line width relative to the style's base width.
    """

    min_kv: float
    color: str
    gray: str
    dashes: tuple[float, ...] | None
    marker: str
    width_scale: float


#: Voltage classes, highest first. Fixed bands rather than ranks among the
#: voltages present, so a 420 kV line has the same colour in every figure.
VOLTAGE_BANDS: tuple[VoltageBand, ...] = (
    VoltageBand(500.0, OKABE_ITO["reddish_purple"], "#000000", None, "D", 1.8),
    VoltageBand(380.0, OKABE_ITO["vermillion"], "#1a1a1a", None, "o", 1.6),
    VoltageBand(220.0, OKABE_ITO["blue"], "#404040", (6.0, 2.0), "s", 1.3),
    VoltageBand(100.0, OKABE_ITO["bluish_green"], "#666666", (1.2, 1.6), "^", 1.0),
    VoltageBand(45.0, OKABE_ITO["orange"], "#8c8c8c", (6.0, 2.0, 1.2, 2.0), "v", 0.9),
    VoltageBand(0.0, OKABE_ITO["sky_blue"], "#b3b3b3", (10.0, 3.0), "h", 0.8),
)


@dataclass(frozen=True)
class VoltageStyle:
    """How one voltage is drawn: colour, dash pattern, node marker and width."""

    color: str
    dashes: tuple[float, ...] | None
    marker: str
    width_scale: float


@dataclass(frozen=True)
class Style:
    """Everything about the look of a drawing that is not the grid itself.

    Sizes of text, lines and markers are in points, at the final printed size
    of the figure: a 7 pt label is 7 pt on the page, whatever the resolution.

    Attributes
    ----------
    width_in : float
        Figure width in inches.
    height_in : float | None
        Figure height in inches; ``None`` follows the shape of the drawing,
        within ``min_aspect`` and ``max_aspect`` times the width.
    font_size, title_size, legend_size : float
        Text sizes in points.
    line_width : float
        Base line width in points, scaled by voltage.
    node_size : float
        Diameter of a node marker in points.
    grayscale : bool
        Draw in shades, dash patterns and marker shapes instead of colour.
    symbol_set : str
        Which equipment symbols to use: ``"iec"`` (IEC 60617) or ``"ansi"``.
    dpi : int
        Resolution for raster output; ignored for PDF and SVG.
    """

    name: str = "custom"
    width_in: float = 3.5
    height_in: float | None = None
    min_aspect: float = 0.45
    max_aspect: float = 1.1
    font_family: str = "sans-serif"
    font_size: float = 7.0
    title_size: float = 8.0
    legend_size: float = 6.5
    line_width: float = 0.8
    node_size: float = 4.5
    margin_pt: float = 6.0
    grayscale: bool = False
    symbol_set: str = "iec"
    dpi: int = 300

    def with_(self, **changes: object) -> Style:
        """A copy with some fields changed."""
        return replace(self, **changes)

    def figure_size(self, aspect: float) -> tuple[float, float]:
        """Width and height in inches for a drawing of the given shape.

        Parameters
        ----------
        aspect : float
            Height over width of the drawing.
        """
        if self.height_in is not None:
            return (self.width_in, self.height_in)
        clamped = min(max(aspect, self.min_aspect), self.max_aspect)
        return (self.width_in, self.width_in * clamped)

    def voltage_style(self, kv: float | None) -> VoltageStyle:
        """How a line or node of the given nominal voltage is drawn."""
        if kv is None:
            if self.grayscale:
                return VoltageStyle(UNKNOWN_GRAY, (2.0, 2.0), "o", 1.0)
            return VoltageStyle(UNKNOWN_GRAY, None, "o", 1.0)

        band = next((b for b in VOLTAGE_BANDS if kv >= b.min_kv), VOLTAGE_BANDS[-1])
        if self.grayscale:
            return VoltageStyle(band.gray, band.dashes, band.marker, band.width_scale)
        return VoltageStyle(band.color, None, "o", band.width_scale)


def _preset(
    name: str, width_mm: float, *, font: float, node: float, line: float
) -> Style:
    return Style(
        name=name,
        width_in=width_mm / _MM_PER_INCH,
        font_size=font,
        title_size=font + 1.0,
        legend_size=font - 0.5,
        line_width=line,
        node_size=node,
    )


#: Named figure presets, sized to the column widths of the publishers.
PRESETS: dict[str, Style] = {
    style.name: style
    for style in (
        _preset("ieee_1col", 88.9, font=7.0, node=4.5, line=0.8),
        _preset("ieee_2col", 181.9, font=8.0, node=6.0, line=1.0),
        _preset("elsevier_1col", 90.0, font=7.0, node=4.5, line=0.8),
        _preset("elsevier_1_5col", 140.0, font=7.5, node=5.5, line=0.9),
        _preset("elsevier_2col", 190.0, font=8.0, node=6.0, line=1.0),
        _preset("screen", 203.2, font=9.0, node=7.0, line=1.2),
    )
}

DEFAULT_PRESET = "ieee_1col"


def resolve_style(style: Style | str | None, grayscale: bool | None = None) -> Style:
    """A :class:`Style` from a preset name, a style or nothing.

    Parameters
    ----------
    style : Style | str | None
        A preset name from :data:`PRESETS`, a style, or ``None`` for the
        default preset (``ieee_1col``).
    grayscale : bool | None
        Force grayscale on or off. ``None`` leaves the style as it is.
    """
    if style is None:
        style = PRESETS[DEFAULT_PRESET]
    elif isinstance(style, str):
        if style not in PRESETS:
            raise ValueError(
                f"Unknown style preset {style!r}; use one of {sorted(PRESETS)}."
            )
        style = PRESETS[style]

    if grayscale is not None and grayscale != style.grayscale:
        style = style.with_(grayscale=grayscale)
    return style
