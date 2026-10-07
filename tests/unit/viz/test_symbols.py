"""Equipment symbols in local coordinates."""

from __future__ import annotations

import pytest

from lazycim.viz.symbols import (
    SYMBOL_SETS,
    Glyph,
    Poly,
    Ring,
    Stroke,
    available_sets,
    get_symbol,
)

NAMES = [
    "transformer",
    "switch_closed",
    "switch_open",
    "series_compensator",
    "load",
    "generator",
    "generator_ac",
    "shunt",
    "fault",
    "outage",
    "arrow",
]


def points_of(symbol):
    for shape in symbol.shapes:
        if isinstance(shape, Stroke | Poly):
            yield from shape.points
        elif isinstance(shape, Ring):
            cx, cy = shape.center
            yield (cx - shape.radius, cy)
            yield (cx + shape.radius, cy)
            yield (cx, cy - shape.radius)
            yield (cx, cy + shape.radius)
        elif isinstance(shape, Glyph):
            yield shape.position


@pytest.mark.parametrize("name", NAMES)
def test_the_iec_set_has_every_symbol_the_topology_needs(name):
    assert get_symbol("iec", name).name == name


@pytest.mark.parametrize("name", NAMES)
def test_symbols_fit_the_unit_box(name):
    for x, y in points_of(get_symbol("iec", name)):
        assert -1.0001 <= x <= 1.0001
        assert -1.0001 <= y <= 1.0001


@pytest.mark.parametrize("name", NAMES)
def test_every_symbol_has_something_to_draw(name):
    assert get_symbol("iec", name).shapes


@pytest.mark.parametrize("name", ["load", "generator", "generator_ac", "shunt"])
def test_attachment_symbols_connect_at_the_top(name):
    """The renderer turns local +y toward the node, so that is where the lead is."""
    top = max(points_of(get_symbol("iec", name)), key=lambda p: p[1])

    assert top[1] == pytest.approx(1.0, abs=0.12)
    assert abs(top[0]) < 0.1


def test_an_open_switch_is_hollow_and_a_closed_one_is_filled():
    open_square = [
        s for s in get_symbol("iec", "switch_open").shapes if isinstance(s, Poly)
    ]
    closed_square = [
        s for s in get_symbol("iec", "switch_closed").shapes if isinstance(s, Poly)
    ]

    assert open_square and not any(s.filled for s in open_square)
    assert closed_square and any(s.filled for s in closed_square)


def test_the_generator_letter_stays_upright():
    letters = [s for s in get_symbol("iec", "generator").shapes if isinstance(s, Glyph)]

    assert [g.text for g in letters] == ["G"]


def test_the_available_sets_are_listed():
    assert available_sets() == sorted(SYMBOL_SETS)
    assert "iec" in available_sets()


def test_an_unknown_set_lists_the_known_ones():
    with pytest.raises(ValueError, match="iec"):
        get_symbol("jis", "transformer")


def test_an_unknown_symbol_lists_the_known_ones():
    with pytest.raises(ValueError, match="transformer"):
        get_symbol("iec", "teapot")
