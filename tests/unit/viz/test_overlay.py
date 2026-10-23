"""Overlays: what to show on top of the grid."""

from __future__ import annotations

import math

import pandas as pd
import pytest

from lazycim import L
from lazycim.demo import load_toy
from lazycim.viz import overlay
from lazycim.viz.overlay import Highlight, Mark, RegionOverlay, ValueOverlay

# ======================================================
# Values
# ======================================================


def test_values_can_be_a_dict_keyed_by_id():
    result = overlay.values({"A": 1.0, "B": 3.0})

    assert isinstance(result, ValueOverlay)
    assert result.data == {"A": 1.0, "B": 3.0}


def test_values_can_be_a_series():
    result = overlay.values(pd.Series({"A": 1.0, "B": 3.0}))

    assert result.data == {"A": 1.0, "B": 3.0}


def test_values_can_be_pairs_of_repository_object_and_value():
    """Repository objects are not hashable, so they cannot be dict keys."""
    repo = load_toy()
    line = repo.query(L.ACLineSegments).first()

    result = overlay.values([(line, 7.5)])

    assert result.data == {line.mRID: 7.5}


def test_missing_values_are_dropped():
    result = overlay.values({"A": 1.0, "B": math.nan, "C": None})

    assert result.data == {"A": 1.0}


def test_non_numeric_values_are_refused():
    with pytest.raises(TypeError, match="number"):
        overlay.values({"A": "high"})


def test_a_lower_end_above_all_the_data_is_refused():
    """vmin=10 on data that tops out at 5 would turn the colour bar upside down."""
    with pytest.raises(ValueError, match="vmin"):
        overlay.values({"A": 1.0, "B": 5.0}, vmin=10.0)


def test_a_value_overlay_checks_itself_however_it_is_made():
    """dataclasses.replace, as a named result's options use, checks again."""
    from dataclasses import replace

    made = overlay.values({"A": 1.0})

    with pytest.raises(ValueError, match="colormap"):
        replace(made, cmap="no_such_map")
    with pytest.raises(ValueError, match="target"):
        replace(made, target="bus")


def test_the_limits_default_to_the_data_range():
    assert overlay.values({"A": 2.0, "B": 6.0}).limits() == (2.0, 6.0)


def test_given_limits_win():
    result = overlay.values({"A": 2.0, "B": 6.0}, vmin=0.0, vmax=10.0)

    assert result.limits() == (0.0, 10.0)


def test_constant_data_still_gives_a_usable_range():
    low, high = overlay.values({"A": 5.0, "B": 5.0}).limits()

    assert low < 5.0 < high


def test_empty_values_are_refused():
    with pytest.raises(ValueError, match="no values"):
        overlay.values({})


def test_inverted_limits_are_refused():
    with pytest.raises(ValueError, match="vmin"):
        overlay.values({"A": 1.0}, vmin=5.0, vmax=1.0)


def test_a_value_maps_into_the_unit_interval():
    result = overlay.values({"A": 0.0, "B": 10.0})

    assert result.fraction(0.0) == 0.0
    assert result.fraction(5.0) == 0.5
    assert result.fraction(10.0) == 1.0


def test_values_outside_the_limits_are_clipped():
    result = overlay.values({"A": 0.0, "B": 10.0}, vmin=2.0, vmax=8.0)

    assert result.fraction(0.0) == 0.0
    assert result.fraction(10.0) == 1.0


def test_a_value_becomes_a_hex_colour():
    result = overlay.values({"A": 0.0, "B": 10.0})

    low, high = result.color(0.0), result.color(10.0)

    assert low.startswith("#") and len(low) == 7
    assert low != high


def test_grayscale_colours_are_gray():
    result = overlay.values({"A": 0.0, "B": 10.0})

    for value in (0.0, 5.0, 10.0):
        colour = result.color(value, grayscale=True)
        assert colour[1:3] == colour[3:5] == colour[5:7]


def test_an_unknown_colormap_is_refused():
    with pytest.raises(ValueError, match="colormap"):
        overlay.values({"A": 1.0}, cmap="not-a-colormap")


def test_the_target_must_be_known():
    with pytest.raises(ValueError, match="target"):
        overlay.values({"A": 1.0}, target="edges")


# ======================================================
# Highlights, annotations, regions and marks
# ======================================================


def test_highlight_collects_ids():
    result = overlay.highlight("A", "B", color="#ff0000")

    assert isinstance(result, Highlight)
    assert result.ids == ("A", "B")
    assert result.color == "#ff0000"


def test_highlight_accepts_a_list():
    assert overlay.highlight(["A", "B"]).ids == ("A", "B")


def test_region_groups_objects_under_a_label():
    result = overlay.region("A", "B", label="Area 1")

    assert isinstance(result, RegionOverlay)
    assert result.ids == ("A", "B")
    assert result.label == "Area 1"
    assert result.margin is None


def test_a_region_may_stand_further_off():
    assert overlay.region("A", margin=12.0).margin == 12.0


def test_a_region_refuses_a_negative_margin():
    with pytest.raises(ValueError, match="margin"):
        overlay.region("A", margin=-1.0)


@pytest.mark.parametrize("kind", ["fault", "outage"])
def test_mark_flags_an_object(kind):
    result = overlay.mark("A", kind)

    assert isinstance(result, Mark)
    assert result.kind == kind


def test_an_unknown_mark_is_refused():
    with pytest.raises(ValueError, match="mark"):
        overlay.mark("A", "explosion")


def test_overlays_are_immutable():
    with pytest.raises(AttributeError):
        overlay.highlight("A").ids = ("B",)


def test_a_value_that_reads_as_not_a_number_is_skipped():
    assert overlay.values({"A": 1.0, "B": "nan"}).data == {"A": 1.0}


def test_an_outline_has_a_label_and_a_margin():
    result = overlay.outline(label="Nordic grid", margin=12.0)

    assert isinstance(result, overlay.Outline)
    assert (result.label, result.margin) == ("Nordic grid", 12.0)


def test_an_outline_needs_no_arguments():
    result = overlay.outline()

    assert result.label is None and result.margin is None


def test_a_negative_margin_is_refused():
    with pytest.raises(ValueError, match="margin"):
        overlay.outline(margin=-1.0)


# ======================================================
# Callouts and braces
# ======================================================


def test_a_callout_names_what_it_is_next_to_and_what_it_points_at():
    result = overlay.callout("PSS off", near="G8", to="BUS25")

    assert isinstance(result, overlay.Callout)
    assert (result.text, result.near, result.to, result.arrow) == (
        "PSS off",
        "G8",
        "BUS25",
        True,
    )


def test_a_callout_need_not_point_at_anything():
    result = overlay.callout("TCSC", near="L26-27")

    assert result.to is None


def test_a_callout_can_do_without_the_arrowhead():
    assert overlay.callout("P-POD", near="A", to="B", arrow=False).arrow is False


def test_a_callout_is_boxed_unless_told_otherwise():
    assert overlay.callout("N-1", near="A").box is True
    assert overlay.callout("N-1", near="A", box=False).box is False


def test_flows_are_a_signed_number_per_branch():
    assert overlay.flows({"AB": 5, "BC": -2.5}).flows == {"AB": 5.0, "BC": -2.5}


def test_a_flow_must_be_a_number():
    with pytest.raises(TypeError, match="AB"):
        overlay.flows({"AB": "lots"})


def test_a_highlight_colour_is_kept_as_hex():
    assert overlay.highlight("A", color="red").color == "#ff0000"
    assert overlay.highlight("A").color is None


def test_a_highlight_colour_nobody_can_draw_is_refused_at_once():
    with pytest.raises(ValueError, match="colour"):
        overlay.highlight("A", color="reddish")


def test_infinite_values_are_dropped_like_missing_ones():
    """An infinite value would stretch the colour scale to infinity."""
    data = {"A": 1.0, "B": math.inf, "C": -math.inf, "D": 3.0}

    assert overlay.values(data).data == {"A": 1.0, "D": 3.0}


def test_missing_and_infinite_flows_get_no_arrow():
    data = {"AB": 5.0, "BC": math.nan, "CD": None, "DE": math.inf, "EF": "nan"}

    assert overlay.flows(data).flows == {"AB": 5.0}


def test_flows_take_any_number_values_take():
    np = pytest.importorskip("numpy")
    from decimal import Decimal

    data = {"AB": np.float32(2.5), "BC": Decimal("-1.5"), "CD": np.int64(3)}

    assert overlay.flows(data).flows == {"AB": 2.5, "BC": -1.5, "CD": 3.0}
    assert overlay.values(data).data == {"AB": 2.5, "BC": -1.5, "CD": 3.0}


@pytest.mark.parametrize("build", [overlay.values, overlay.flows])
def test_a_truth_value_is_not_a_number(build):
    with pytest.raises(TypeError, match="number"):
        build({"AB": True})


def test_a_callout_needs_text():
    with pytest.raises(ValueError, match="text"):
        overlay.callout("", near="A")


def test_a_brace_spans_a_group_and_may_be_named():
    result = overlay.brace("A", "B", label="Area 1")

    assert isinstance(result, overlay.Brace)
    assert result.ids == ("A", "B")
    assert (result.label, result.side) == ("Area 1", "below")


@pytest.mark.parametrize("side", ["above", "below"])
def test_a_brace_goes_above_or_below(side):
    assert overlay.brace("A", side=side).side == side


def test_a_brace_cannot_go_sideways():
    with pytest.raises(ValueError, match="side"):
        overlay.brace("A", side="left")


@pytest.mark.parametrize("side", ["above", "below", "left", "right"])
def test_a_callout_can_be_asked_to_sit_on_a_side(side):
    assert overlay.callout("X", near="A", side=side).side == side


def test_a_callout_goes_anywhere_by_default():
    assert overlay.callout("X", near="A").side is None


def test_a_callout_cannot_sit_on_a_diagonal():
    with pytest.raises(ValueError, match="side"):
        overlay.callout("X", near="A", side="northeast")


# ======================================================
# Value edges
# ======================================================


def test_a_value_range_may_be_a_single_point():
    result = overlay.values({"A": 1.0}, vmin=2.0, vmax=2.0)

    assert result.limits() == (1.5, 2.5)


def test_values_after_a_missing_one_are_kept():
    assert overlay.values({"A": None, "B": 2.0, "C": 3.0}).data == {"B": 2.0, "C": 3.0}
    assert overlay.values({"A": "nan", "B": 2.0}).data == {"B": 2.0}


def test_the_default_label_is_empty():
    assert overlay.values({"A": 1.0}).label == ""


def test_a_constant_range_is_widened_by_half_a_unit_each_way():
    assert overlay.values({"A": 5.0}).limits() == (4.5, 5.5)


def test_the_lightest_gray_is_d9():
    result = overlay.values({"A": 0.0, "B": 1.0})

    assert result.color(0.0, grayscale=True) == "#d9d9d9"
    assert result.color(1.0, grayscale=True) == "#0d0d0d"
