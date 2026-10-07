"""Equipment symbols, as shapes in a unit box.

A symbol is a handful of strokes, rings, polygons and letters in local
coordinates, ``-1`` to ``1`` on both axes. Drawing a symbol scales that box to
the size asked for, rotates it, and moves it into place; this module knows
nothing about any renderer.

Attachment symbols (loads, generators, shunts) have their lead at the top,
``(0, 1)``: the renderer turns local ``+y`` toward the node they hang from.

Only the IEC 60617 set exists so far; a set is chosen by
:attr:`~lazycim.viz.style.Style.symbol_set`.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from dataclasses import dataclass

__all__ = [
    "SYMBOL_SETS",
    "Glyph",
    "Poly",
    "Ring",
    "Stroke",
    "Symbol",
    "available_sets",
    "get_symbol",
]

Point = tuple[float, float]


@dataclass(frozen=True)
class Stroke:
    """An open line through points."""

    points: tuple[Point, ...]


@dataclass(frozen=True)
class Poly:
    """A closed polygon, outlined or filled."""

    points: tuple[Point, ...]
    filled: bool = False


@dataclass(frozen=True)
class Ring:
    """A circle, outlined or filled."""

    center: Point
    radius: float
    filled: bool = False


@dataclass(frozen=True)
class Glyph:
    """A letter, which stays upright however the symbol is rotated."""

    text: str
    position: Point
    size: float = 1.0


@dataclass(frozen=True)
class Symbol:
    """A named symbol: the shapes that draw it."""

    name: str
    shapes: tuple[Stroke | Poly | Ring | Glyph, ...]


def _square(half: float) -> tuple[Point, ...]:
    return ((-half, -half), (half, -half), (half, half), (-half, half))


_IEC: dict[str, Symbol] = {
    symbol.name: symbol
    for symbol in (
        # Two interlocking circles: IEC 60617 S00842.
        Symbol("transformer", (Ring((-0.4, 0.0), 0.6), Ring((0.4, 0.0), 0.6))),
        # A square on the line: filled when the switch is closed, hollow when open.
        Symbol("switch_closed", (Poly(_square(0.7), filled=True),)),
        Symbol("switch_open", (Poly(_square(0.7)),)),
        Symbol(
            "series_compensator",
            (
                Stroke(((-1.0, 0.0), (-0.25, 0.0))),
                Stroke(((-0.25, -0.8), (-0.25, 0.8))),
                Stroke(((0.25, -0.8), (0.25, 0.8))),
                Stroke(((0.25, 0.0), (1.0, 0.0))),
            ),
        ),
        # An arrow leaving the node.
        Symbol(
            "load",
            (
                Stroke(((0.0, 1.0), (0.0, -0.1))),
                Poly(((-0.5, -0.1), (0.5, -0.1), (0.0, -1.0)), filled=True),
            ),
        ),
        # A circle with a G.
        Symbol(
            "generator",
            (Ring((0.0, 0.1), 0.9), Glyph("G", (0.0, 0.1), 1.1)),
        ),
        # A circle with a sine wave: an AC generator, as in a one-line diagram.
        Symbol(
            "generator_ac",
            (
                Ring((0.0, 0.0), 1.0),
                Stroke(
                    tuple(
                        (x / 10 - 0.5, 0.28 * math.sin(2 * math.pi * x / 10))
                        for x in range(11)
                    )
                ),
            ),
        ),
        # A capacitor to earth.
        Symbol(
            "shunt",
            (
                Stroke(((0.0, 1.0), (0.0, 0.25))),
                Stroke(((-0.6, 0.25), (0.6, 0.25))),
                Stroke(((-0.6, -0.05), (0.6, -0.05))),
                Stroke(((0.0, -0.05), (0.0, -0.4))),
                Stroke(((-0.6, -0.4), (0.6, -0.4))),
                Stroke(((-0.4, -0.65), (0.4, -0.65))),
                Stroke(((-0.2, -0.9), (0.2, -0.9))),
            ),
        ),
        # An arrowhead pointing along +x, for power flow.
        Symbol(
            "arrow",
            (Poly(((1.0, 0.0), (-0.8, 0.6), (-0.8, -0.6)), filled=True),),
        ),
        # A lightning bolt.
        Symbol(
            "fault",
            (
                Poly(
                    (
                        (0.35, 1.0),
                        (-0.55, -0.05),
                        (-0.05, -0.05),
                        (-0.35, -1.0),
                        (0.55, 0.1),
                        (0.05, 0.1),
                    ),
                    filled=True,
                ),
            ),
        ),
        # A crossed circle.
        Symbol(
            "outage",
            (
                Ring((0.0, 0.0), 0.9),
                Stroke(((-0.64, -0.64), (0.64, 0.64))),
                Stroke(((-0.64, 0.64), (0.64, -0.64))),
            ),
        ),
    )
}

#: Symbol sets by name.
SYMBOL_SETS: dict[str, dict[str, Symbol]] = {"iec": _IEC}


def available_sets() -> list[str]:
    """The names of the symbol sets that exist."""
    return sorted(SYMBOL_SETS)


def get_symbol(symbol_set: str, name: str) -> Symbol:
    """One symbol from a set.

    Raises
    ------
    ValueError
        For an unknown set or an unknown symbol name; the message lists what
        exists.
    """
    try:
        symbols = SYMBOL_SETS[symbol_set]
    except KeyError:
        raise ValueError(
            f"Unknown symbol set {symbol_set!r}; use one of {available_sets()}."
        ) from None
    try:
        return symbols[name]
    except KeyError:
        raise ValueError(
            f"Unknown symbol {name!r}; the {symbol_set} set has {sorted(symbols)}."
        ) from None
