"""Figure presets and the voltage palette."""

from __future__ import annotations

import dataclasses

import pytest

from lazycim.viz.style import (
    OKABE_ITO,
    PRESETS,
    VOLTAGE_BANDS,
    Style,
    resolve_style,
)

MM_PER_INCH = 25.4

# ======================================================
# Presets
# ======================================================


@pytest.mark.parametrize(
    ("name", "width_mm"),
    [
        ("ieee_1col", 88.9),
        ("ieee_2col", 181.9),
        ("elsevier_1col", 90.0),
        ("elsevier_1_5col", 140.0),
        ("elsevier_2col", 190.0),
    ],
)
def test_presets_match_the_column_widths_of_the_publishers(name, width_mm):
    assert PRESETS[name].width_in * MM_PER_INCH == pytest.approx(width_mm, abs=1.0)


@pytest.mark.parametrize("name", sorted(PRESETS))
def test_text_stays_legible_at_print_size(name):
    style = PRESETS[name]

    assert style.font_size >= 6.0
    assert style.title_size >= style.font_size
    assert style.line_width >= 0.5


@pytest.mark.parametrize("name", sorted(PRESETS))
def test_every_preset_carries_its_own_name(name):
    assert PRESETS[name].name == name


def test_a_wider_figure_gets_a_larger_marker():
    assert PRESETS["ieee_2col"].node_size >= PRESETS["ieee_1col"].node_size


def test_only_the_gray_twins_are_in_grayscale():
    assert all(
        style.grayscale == name.endswith("_gray") for name, style in PRESETS.items()
    )


# ======================================================
# Resolving
# ======================================================


def test_a_preset_is_found_by_name():
    assert resolve_style("ieee_1col") is PRESETS["ieee_1col"]


def test_none_gives_the_default_preset():
    assert resolve_style(None).name == "ieee_1col"


def test_a_style_object_passes_through():
    style = Style(name="mine", width_in=5.0)

    assert resolve_style(style) is style


def test_an_unknown_preset_lists_the_known_ones():
    with pytest.raises(ValueError, match="ieee_1col"):
        resolve_style("nature")


@pytest.mark.parametrize(
    "name", ["ieee_1col", "ieee_2col", "elsevier_1col", "elsevier_2col", "screen"]
)
def test_every_preset_has_a_grayscale_twin(name):
    gray = resolve_style(f"{name}_gray")

    assert gray.grayscale is True
    assert gray.width_in == PRESETS[name].width_in
    assert gray.font_size == PRESETS[name].font_size
    assert PRESETS[name].grayscale is False


def test_a_style_object_keeps_its_own_grayscale_setting():
    assert resolve_style(Style(grayscale=True)).grayscale is True


def test_grayscale_is_a_style_not_an_argument():
    with pytest.raises(TypeError):
        resolve_style("ieee_1col", grayscale=True)


def test_a_style_can_be_adjusted_without_changing_the_original():
    base = PRESETS["ieee_1col"]

    wider = base.with_(width_in=4.0)

    assert wider.width_in == 4.0
    assert base.width_in != 4.0


def test_styles_are_immutable():
    with pytest.raises(dataclasses.FrozenInstanceError):
        PRESETS["ieee_1col"].width_in = 1.0


# ======================================================
# Figure size
# ======================================================


def test_the_height_follows_the_aspect_of_the_drawing():
    style = Style(width_in=4.0)

    assert style.figure_size(0.5) == (4.0, 2.0)


def test_a_very_flat_drawing_is_given_a_minimum_height():
    style = Style(width_in=4.0)

    assert style.figure_size(0.05)[1] == pytest.approx(4.0 * style.min_aspect)


def test_a_very_tall_drawing_is_capped():
    style = Style(width_in=4.0)

    assert style.figure_size(5.0)[1] == pytest.approx(4.0 * style.max_aspect)


def test_a_fixed_height_wins():
    style = Style(width_in=4.0, height_in=3.0)

    assert style.figure_size(0.5) == (4.0, 3.0)


# ======================================================
# Voltage colours
# ======================================================


def test_the_palette_is_colourblind_safe():
    """Every colour comes from the Okabe-Ito set, designed for this."""
    colours = {Style().voltage_style(kv).color for kv in (750, 420, 300, 135, 66, 20)}

    assert colours <= set(OKABE_ITO.values())


def test_each_voltage_band_has_its_own_colour():
    colours = [Style().voltage_style(band.min_kv).color for band in VOLTAGE_BANDS]

    assert len(set(colours)) == len(colours)


def test_the_bands_cover_typical_grid_voltages_in_order():
    style = Style()
    order = [style.voltage_style(kv) for kv in (750, 420, 300, 135, 66, 20)]

    assert len({s.color for s in order}) == 6


def test_voltages_in_the_same_band_share_a_colour():
    style = Style()

    assert style.voltage_style(380).color == style.voltage_style(420).color
    assert style.voltage_style(300).color == style.voltage_style(330).color


def test_an_unknown_voltage_is_gray():
    assert Style().voltage_style(None).color == "#7f7f7f"


def test_higher_voltages_are_drawn_heavier():
    style = Style()

    assert style.voltage_style(420).width_scale > style.voltage_style(132).width_scale


def test_colour_mode_uses_solid_lines_and_round_markers():
    sample = Style().voltage_style(300)

    assert sample.dashes is None
    assert sample.marker == "o"


def test_grayscale_colours_are_gray():
    style = Style(grayscale=True)

    for band in VOLTAGE_BANDS:
        colour = style.voltage_style(band.min_kv).color
        red, green, blue = colour[1:3], colour[3:5], colour[5:7]
        assert red == green == blue


def test_grayscale_bands_differ_by_more_than_shade():
    """On a black-and-white printer shade alone is not enough to tell them apart."""
    style = Style(grayscale=True)

    marks = [
        (style.voltage_style(b.min_kv).dashes, style.voltage_style(b.min_kv).marker)
        for b in VOLTAGE_BANDS
    ]

    assert len(set(marks)) == len(marks)


def test_the_highest_voltage_is_solid_in_grayscale():
    assert Style(grayscale=True).voltage_style(750).dashes is None


def test_an_unknown_voltage_is_still_drawable_in_grayscale():
    sample = Style(grayscale=True).voltage_style(None)

    assert sample.color.startswith("#")
    assert sample.marker


# ======================================================
# Unknown and out-of-range voltages
# ======================================================


def test_an_unknown_voltage_is_a_plain_gray_in_colour():
    sample = Style().voltage_style(None)

    assert (sample.color, sample.dashes, sample.marker, sample.width_scale) == (
        "#7f7f7f",
        None,
        "o",
        1.0,
    )


def test_an_unknown_voltage_is_a_short_dashed_gray_in_grayscale():
    sample = Style(grayscale=True).voltage_style(None)

    assert (sample.color, sample.dashes, sample.marker, sample.width_scale) == (
        "#7f7f7f",
        (2.0, 2.0),
        "o",
        1.0,
    )


def test_a_voltage_below_every_band_takes_the_lowest_band():
    lowest = VOLTAGE_BANDS[-1]

    assert Style().voltage_style(-5.0).color == lowest.color
    assert Style(grayscale=True).voltage_style(-5.0).dashes == lowest.dashes
