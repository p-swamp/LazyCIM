"""What can be shown on top of the grid: values, halos, notes, areas and marks.

These are what the :class:`~lazycim.viz.figure.Figure` methods record; add them
with those methods (``figure.highlight(...)``) rather than from here. Each is
plain frozen data naming elements by mRID, resolved against the graph only when
the figure is drawn, so ids the drawing does not contain are ignored.

Examples
--------
>>> from lazycim.viz import overlay
>>> loading = overlay.values({"LINE-1": 0.62, "LINE-2": 0.97}, label="Loading")
>>> loading.limits()
(0.62, 0.97)
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections.abc import Iterable, Mapping
from dataclasses import dataclass
from os import PathLike
from typing import Any

from lazycim.viz.select import _identifiers
from lazycim.viz.style import colormap_color, gray_shade

__all__ = [
    "Brace",
    "Callout",
    "FlowArrows",
    "Highlight",
    "Land",
    "Mark",
    "Outline",
    "Overlay",
    "RegionOverlay",
    "ValueOverlay",
    "brace",
    "callout",
    "flows",
    "highlight",
    "land",
    "mark",
    "outline",
    "region",
    "values",
]

Point = tuple[float, float]

_MARK_KINDS: tuple[str, ...] = ("fault", "outage")
_CALLOUT_SIDES: tuple[str, ...] = ("above", "below", "left", "right")
_TARGETS: tuple[str, ...] = ("auto", "node", "branch")


class Overlay:
    """Base of everything that can be passed to ``overlays=``."""


@dataclass(frozen=True)
class ValueOverlay(Overlay):
    """A number per element, drawn as colour.

    Attributes
    ----------
    data : dict[str, float]
        Element id to value.
    label : str
        Names the quantity on the colour bar.
    cmap : str
        A matplotlib colormap name. Ignored in grayscale, which uses shades of
        gray.
    vmin, vmax : float | None
        The values at the two ends of the colour scale; the range of the data
        when ``None``.
    target : str
        ``"node"`` or ``"branch"`` to colour only that kind of element, or
        ``"auto"`` to colour whichever each id names.
    """

    data: dict[str, float]
    label: str = ""
    cmap: str = "cividis"
    vmin: float | None = None
    vmax: float | None = None
    target: str = "auto"

    def __post_init__(self) -> None:
        # Here rather than in values(), so that dataclasses.replace checks too.
        import matplotlib

        if self.target not in _TARGETS:
            raise ValueError(f"Unknown target {self.target!r}; use one of {_TARGETS}.")
        if self.cmap not in matplotlib.colormaps:
            raise ValueError(f"Unknown colormap {self.cmap!r}.")
        if self.vmin is not None and self.vmax is not None and self.vmin > self.vmax:
            raise ValueError(f"vmin ({self.vmin}) must not exceed vmax ({self.vmax}).")
        if self.data:
            low, high = self.limits()
            if low > high:
                end = "vmin" if self.vmin is not None else "vmax"
                raise ValueError(
                    f"{end} puts the colour scale's ends the wrong way round: "
                    f"{low} to {high}."
                )

    def limits(self) -> tuple[float, float]:
        """The values at the two ends of the colour scale."""
        low = min(self.data.values()) if self.vmin is None else self.vmin
        high = max(self.data.values()) if self.vmax is None else self.vmax
        if low == high:
            return (low - 0.5, high + 0.5)
        return (low, high)

    def fraction(self, value: float) -> float:
        """Where a value falls on the colour scale, from 0 to 1, clipped."""
        low, high = self.limits()
        return min(max((value - low) / (high - low), 0.0), 1.0)

    def color(self, value: float, *, grayscale: bool = False) -> str:
        """The colour for a value, as ``#rrggbb``."""
        fraction = self.fraction(value)
        if grayscale:
            return gray_shade(fraction)
        return colormap_color(self.cmap, fraction)


@dataclass(frozen=True)
class Highlight(Overlay):
    """Emphasise elements. ``color`` defaults to the style's highlight colour."""

    ids: tuple[str, ...]
    color: str | None = None


@dataclass(frozen=True)
class Callout(Overlay):
    """A note next to one element, optionally with a dotted link to another.

    The note sits beside ``near``, in a box unless ``box`` is false. With
    ``to``, a dotted line runs from it to that element, ending in an arrowhead
    unless ``arrow`` is false: "PSS off" beside a generator, or a control
    signal drawn from a box to a measurement point.
    """

    text: str
    near: str
    to: str | None = None
    arrow: bool = True
    side: str | None = None
    box: bool = True


@dataclass(frozen=True)
class Brace(Overlay):
    """A curly brace under (or over) a group of elements, with a name.

    Spans the group from its leftmost to its rightmost element, for marking an
    area of the grid: "Area 1", "Area 2".
    """

    ids: tuple[str, ...]
    label: str | None = None
    side: str = "below"


@dataclass(frozen=True)
class RegionOverlay(Overlay):
    """An outline drawn around a group of elements, with a label.

    ``margin`` is how far it stands off the elements, in points; a little over
    two node widths when ``None``.
    """

    ids: tuple[str, ...]
    label: str | None = None
    margin: float | None = None


@dataclass(frozen=True)
class Outline(Overlay):
    """A soft outline around the whole drawing, from the nodes alone.

    ``margin`` is how far it stands off the outermost nodes, in points; a few
    node widths when ``None``. It needs no map data: it is the hull of what is
    drawn, which is often all a schematic map of a grid wants.
    """

    label: str | None = None
    margin: float | None = None


@dataclass(frozen=True)
class FlowArrows(Overlay):
    """Arrows along branches, pointing the way power flows.

    ``flows`` maps a branch id to a signed number: positive means from the
    branch's first node towards its last, negative the other way. Branches
    with no flow, or a flow of exactly zero, get no arrow.
    """

    flows: dict[str, float]


@dataclass(frozen=True)
class Land(Overlay):
    """Land, and optionally sea, under a map.

    ``countries`` holds each country's name and the outer rings of its outline,
    in longitude and latitude; the scene builder projects them through the
    layout's own projection, so the land always matches the grid. Colours are
    ``#rrggbb``; ``None`` takes the style's.
    """

    countries: tuple[tuple[str, tuple[tuple[Point, ...], ...]], ...]
    fill: str | None = None
    edge: str | None = None
    sea: str | None = None
    colors: tuple[tuple[str, str], ...] = ()


@dataclass(frozen=True)
class Mark(Overlay):
    """A symbol flagging an element: ``"fault"`` or ``"outage"``."""

    id: str
    kind: str


# ======================================================
# Constructors
# ======================================================


def _pairs(data: Any) -> Iterable[tuple[Any, Any]]:
    if isinstance(data, Mapping):
        return data.items()
    if hasattr(data, "items"):  # a pandas Series
        return data.items()
    return data


def _numbers(data: Any, what: str) -> dict[str, float]:
    """A finite number per id, from mRIDs or objects and anything ``float`` reads.

    Missing values (``None``, NaN, and text that reads as NaN) and infinite ones
    are skipped: neither has a place on a colour scale or an arrow.
    """
    cleaned: dict[str, float] = {}
    for key, value in _pairs(data):
        if value is None:
            continue
        try:
            if isinstance(value, bool):
                raise TypeError
            number = float(value)
        except (TypeError, ValueError):
            raise TypeError(
                f"{what} for {key!r} must be a number, got {value!r}."
            ) from None
        if not math.isfinite(number):
            continue
        (identifier,) = _identifiers([key])
        cleaned[identifier] = number
    return cleaned


def values(
    data: Any,
    *,
    label: str = "",
    cmap: str = "cividis",
    vmin: float | None = None,
    vmax: float | None = None,
    target: str = "auto",
) -> ValueOverlay:
    """Colour elements by a number each.

    Parameters
    ----------
    data : Mapping | pandas.Series | Iterable[tuple[object, float]]
        Values keyed by mRID, or pairs of ``(object, value)`` -- repository
        objects cannot be dict keys. Missing (``None``, NaN) and infinite
        values are skipped.
    label : str
        Names the quantity on the colour bar.
    cmap : str
        A matplotlib colormap name; the default, ``cividis``, is perceptually
        uniform and readable with colour blindness.
    vmin, vmax : float | None
        Ends of the colour scale; the range of the data when omitted.
    target : str
        ``"node"``, ``"branch"`` or ``"auto"``.

    Raises
    ------
    ValueError
        For no usable values, inverted limits, or an unknown colormap or target.
    TypeError
        For a value that is not a number.
    """
    cleaned = _numbers(data, "Value")
    if not cleaned:
        raise ValueError("The overlay has no values.")
    return ValueOverlay(cleaned, label, cmap, vmin, vmax, target)


def _colour(value: Any) -> str:
    """A colour as ``#rrggbb``, from anything matplotlib reads.

    Raises
    ------
    ValueError
        For anything else.
    """
    from matplotlib.colors import to_hex

    try:
        return str(to_hex(value, keep_alpha=False))
    except ValueError:
        raise ValueError(f"{value!r} is not a colour.") from None


def highlight(*objects: Any, color: str | None = None) -> Highlight:
    """Emphasise nodes, branches or attachments.

    Raises
    ------
    ValueError
        For a colour matplotlib cannot read; any it can is kept as ``#rrggbb``.
    """
    return Highlight(
        tuple(_identifiers(objects)), None if color is None else _colour(color)
    )


def _outer_rings(geometry: dict[str, Any]) -> list[tuple[Point, ...]]:
    """The outer ring of each polygon in a GeoJSON geometry; holes are left out."""
    kind, coordinates = geometry.get("type"), geometry.get("coordinates") or []
    if kind == "Polygon":
        polygons = [coordinates]
    elif kind == "MultiPolygon":
        polygons = coordinates
    elif kind == "GeometryCollection":
        return [r for g in geometry.get("geometries", []) for r in _outer_rings(g)]
    else:
        return []
    rings = []
    for polygon in polygons:
        if not polygon:
            continue
        ring = [(float(p[0]), float(p[1])) for p in polygon[0]]
        if len(ring) > 1 and ring[0] == ring[-1]:
            ring.pop()
        if len(ring) >= 3:
            rings.append(tuple(ring))
    return rings


def land(
    source: Any,
    *,
    by: str = "NAME",
    fill: Any = None,
    edge: Any = None,
    sea: Any = None,
    colors: Mapping[str, Any] | None = None,
) -> Land:
    """Land from GeoJSON: a path to a file, or the parsed object.

    A ``FeatureCollection``, a ``Feature`` or a bare geometry; ``Polygon`` and
    ``MultiPolygon`` outlines are kept, anything else is skipped. Each feature
    is named by its ``by`` property, which ``colors`` keys its colours by.

    Raises
    ------
    ValueError
        For a colour that cannot be drawn, or a source with no outlines.
    """
    if isinstance(source, str | PathLike):
        import json
        from pathlib import Path

        source = json.loads(Path(source).read_text(encoding="utf-8"))
    if source.get("type") == "FeatureCollection":
        features = source.get("features", [])
    elif source.get("type") == "Feature":
        features = [source]
    else:
        features = [{"type": "Feature", "properties": {}, "geometry": source}]

    countries = []
    for number, feature in enumerate(features):
        properties = feature.get("properties") or {}
        name = str(properties.get(by) or f"land {number + 1}")
        rings = _outer_rings(feature.get("geometry") or {})
        if rings:
            countries.append((name, tuple(rings)))
    if not countries:
        raise ValueError("The land source has no Polygon or MultiPolygon outlines.")

    return Land(
        tuple(countries),
        None if fill is None else _colour(fill),
        None if edge is None else _colour(edge),
        None if sea is None else _colour(sea),
        tuple(sorted((str(k), _colour(v)) for k, v in (colors or {}).items())),
    )


def region(
    *objects: Any, label: str | None = None, margin: float | None = None
) -> RegionOverlay:
    """Outline a group of elements and name the group.

    Raises
    ------
    ValueError
        For a negative margin.
    """
    if margin is not None and margin < 0:
        raise ValueError(f"margin must not be negative, got {margin}.")
    return RegionOverlay(tuple(_identifiers(objects)), label, margin)


def flows(data: Any) -> FlowArrows:
    """Arrows along branches from a signed number each, keyed by mRID or object.

    Missing (``None``, NaN) and infinite flows get no arrow, as values are
    skipped by :func:`values`.

    Raises
    ------
    TypeError
        For a value that is not a number.
    """
    return FlowArrows(_numbers(data, "Flow"))


def mark(obj: Any, kind: str) -> Mark:
    """Flag an element as faulted or out of service."""
    if kind not in _MARK_KINDS:
        raise ValueError(f"Unknown mark {kind!r}; use one of {_MARK_KINDS}.")
    (identifier,) = _identifiers([obj])
    return Mark(identifier, kind)


def outline(label: str | None = None, margin: float | None = None) -> Outline:
    """Wrap the whole drawing in a soft outline, optionally named.

    Raises
    ------
    ValueError
        For a negative margin.
    """
    if margin is not None and margin < 0:
        raise ValueError(f"margin must not be negative, got {margin}.")
    return Outline(label, margin)


def callout(
    text: str,
    near: Any,
    *,
    to: Any = None,
    arrow: bool = True,
    side: str | None = None,
    box: bool = True,
) -> Callout:
    """A note beside ``near``, optionally linked by a dotted line to ``to``.

    Parameters
    ----------
    side : str | None
        ``"above"``, ``"below"``, ``"left"`` or ``"right"`` to put the box
        there; ``None`` lets it go wherever there is room.

    Raises
    ------
    ValueError
        For no text, or an unknown side.
    """
    if side is not None and side not in _CALLOUT_SIDES:
        raise ValueError(f"side must be one of {_CALLOUT_SIDES}, got {side!r}.")
    if not text:
        raise ValueError("A callout needs text.")
    (place,) = _identifiers([near])
    target = None if to is None else _identifiers([to])[0]
    return Callout(text, place, target, arrow, side, box)


def brace(*objects: Any, label: str | None = None, side: str = "below") -> Brace:
    """A brace under (``side="below"``) or over (``"above"``) a group, with a name.

    Raises
    ------
    ValueError
        For any side but ``"above"`` or ``"below"``.
    """
    if side not in ("above", "below"):
        raise ValueError(f"side must be 'above' or 'below', got {side!r}.")
    return Brace(tuple(_identifiers(objects)), label, side)
