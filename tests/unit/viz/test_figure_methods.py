"""Adding to a figure: overlay methods, in place, one by one or chained, and draw()."""

from __future__ import annotations

import sys

import pytest

from lazycim import L
from lazycim.viz import draw, select
from lazycim.viz.figure import Figure
from lazycim.viz.scene import Marker, Polyline, Region, SymbolRef, Text

# ======================================================
# Calling convention
# ======================================================

METHODS = [
    ("values", ({"A": 1.0, "B": 2.0},), {}),
    ("flows", ({"AB": 1.0},), {}),
    ("highlight", ("A",), {}),
    ("mark", ("A",), {}),
    ("callout", ("Note", "A"), {}),
    ("region", ("A", "B"), {}),
    ("brace", ("A", "B"), {}),
]


@pytest.mark.parametrize(("name", "args", "kwargs"), METHODS)
def test_every_method_returns_the_figure_itself(small_grid, name, args, kwargs):
    figure = draw(small_grid)

    assert getattr(figure, name)(*args, **kwargs) is figure


def test_chained_calls_and_separate_calls_draw_the_same(small_grid):
    def dump(figure: Figure):
        return [(type(p).__name__, p.kind, p.id) for p in figure.scene.primitives]

    chained = draw(small_grid).highlight("AB").callout("N-1", "D").mark("E")
    separate = draw(small_grid)
    separate.highlight("AB")
    separate.callout("N-1", "D")
    separate.mark("E")

    assert dump(chained) == dump(separate)


def test_overlays_are_drawn_whenever_they_are_added(small_grid):
    figure = draw(small_grid)
    before = figure.scene

    figure.highlight("AB")

    assert not before.of_kind("highlight")
    assert figure.scene.of_kind("highlight")


# ======================================================
# draw()
# ======================================================


def test_draw_builds_the_scene_and_returns_the_figure(small_grid):
    figure = draw(small_grid)

    assert figure.draw() is figure


def test_drawing_again_without_a_change_keeps_the_same_scene(small_grid):
    figure = draw(small_grid).draw()
    scene = figure.scene

    assert figure.draw().scene is scene


def test_a_new_overlay_makes_the_next_draw_build_afresh(small_grid):
    figure = draw(small_grid).draw()
    scene = figure.scene

    figure.mark("A").draw()

    assert figure.scene is not scene


def test_saving_draws_what_was_added(small_grid, tmp_path):
    figure = draw(small_grid).callout("Hello", "A")

    figure.save(tmp_path / "grid.tikz")

    assert "Hello" in (tmp_path / "grid.tikz").read_text(encoding="utf-8")


def _where(figure, node_id):
    (marker,) = [m for m in figure.scene.of_kind("node") if m.id == node_id]
    return marker.position


def test_moving_a_node_after_drawing_redraws_the_figure(small_grid):
    figure = draw(small_grid)
    node = next(iter(figure.graph.nodes))
    before = _where(figure, node)

    x, y = figure.layout[node]
    figure.layout.update({node: (x + 50.0, y + 50.0)})

    assert _where(figure, node) != before


def test_editing_the_layout_in_place_redraws_the_figure_too(small_grid):
    """As a notebook does: ``figure.layout.positions[...] = ...``."""
    figure = draw(small_grid)
    node = next(iter(figure.graph.nodes))
    before = _where(figure, node)

    x, y = figure.layout[node]
    figure.layout.positions[node] = (x - 50.0, y - 50.0)

    assert _where(figure, node) != before


def test_a_layout_put_in_place_of_the_old_one_is_drawn(small_grid):
    figure = draw(small_grid)
    node = next(iter(figure.graph.nodes))
    before = _where(figure, node)

    moved = figure.layout.copy()
    x, y = moved[node]
    figure.layout = moved.update({node: (x + 50.0, y)})

    assert _where(figure, node) != before


def test_the_matplotlib_figure_follows_a_layout_edit(small_grid):
    pytest.importorskip("matplotlib")
    figure = draw(small_grid)
    first = figure.to_matplotlib()

    node = next(iter(figure.graph.nodes))
    x, y = figure.layout[node]
    figure.layout.update({node: (x + 50.0, y)})

    assert figure.to_matplotlib() is not first


def test_the_matplotlib_figure_is_kept_until_something_changes(small_grid):
    pytest.importorskip("matplotlib")
    figure = draw(small_grid)

    first = figure.to_matplotlib()
    assert figure.to_matplotlib() is first

    figure.highlight("A")
    assert figure.to_matplotlib() is not first


def test_show_outside_a_notebook_opens_a_window(small_grid, monkeypatch):
    shown = []
    import matplotlib.pyplot as plt

    monkeypatch.setattr(plt, "show", lambda *a, **k: shown.append(True))

    figure = draw(small_grid)
    assert figure.show() is figure
    assert shown == [True]


# ======================================================
# Targets: mRIDs, objects, queries, selections
# ======================================================


def test_a_highlight_takes_mrids(small_grid):
    figure = draw(small_grid).highlight("A", "AB")

    assert {p.id for p in figure.scene.of_kind("highlight")} == {"A", "AB"}


def test_a_highlight_takes_a_query(mini_repository):
    lines = mini_repository.query(L.ACLineSegments)

    figure = draw(mini_repository).highlight(lines)

    assert {p.id for p in figure.scene.of_kind("highlight")} == {"L12", "L13", "L23"}


def test_a_highlight_of_a_selection_covers_its_nodes_and_the_branches_between(
    small_grid,
):
    figure = draw(small_grid).highlight(select.voltage(max_kv=200))

    ids = {p.id for p in figure.scene.of_kind("highlight")}
    assert ids == {"D", "E", "DE"}


def test_a_highlight_colour_can_be_chosen(small_grid):
    figure = draw(small_grid).highlight("A", color="#ff0000")

    halo = next(p for p in figure.scene.of_kind("highlight") if p.id == "A")
    assert isinstance(halo, Marker)
    assert halo.face == "#ff0000"


def test_a_target_that_is_not_drawn_is_left_out_with_a_warning(small_grid):
    figure = draw(small_grid)

    with pytest.warns(UserWarning, match="NOT-THERE"):
        figure.highlight("NOT-THERE")
    assert figure.scene.of_kind("highlight") == []


@pytest.mark.parametrize(
    ("method", "args", "kwargs"),
    [
        ("highlight", ("A", "TYPO"), {}),
        ("mark", ("TYPO",), {}),
        ("region", ("A", "TYPO"), {}),
        ("brace", ("A", "TYPO"), {}),
        ("callout", ("note", "TYPO"), {}),
        ("callout", ("note", "A"), {"to": "TYPO"}),
    ],
)
def test_every_method_says_which_targets_are_not_drawn(
    small_grid, method, args, kwargs
):
    with pytest.warns(UserWarning, match="'TYPO'"):
        getattr(draw(small_grid), method)(*args, **kwargs)


def test_targets_that_are_drawn_raise_no_warning(small_grid, recwarn):
    """A node, a branch, an attachment or a container all stand for something drawn."""
    draw(small_grid).highlight("A", "AB", "vl2").region("D", "E").callout("x", "A")

    assert not [w for w in recwarn if issubclass(w.category, UserWarning)]


def test_one_warning_sums_up_many_missing_targets(small_grid):
    with pytest.warns(UserWarning) as caught:
        draw(small_grid).highlight("A", *[f"X{i}" for i in range(10)])

    (warning,) = [w for w in caught if issubclass(w.category, UserWarning)]
    assert "10 of 11" in str(warning.message)


def test_a_target_that_cannot_be_identified_is_refused(small_grid):
    with pytest.raises(TypeError, match="Cannot tell"):
        draw(small_grid).highlight(object())


# ======================================================
# Values and flows
# ======================================================


def test_values_by_mrid_colour_their_elements(small_grid):
    figure = draw(small_grid).values({"A": 1.0, "B": 3.0}, label="Angle")

    assert [c.label for c in figure.scene.of_kind("colorbar")] == ["Angle"]


@pytest.mark.parametrize("name", ["voltage", "angle"])
def test_a_named_result_is_read_from_the_model(solved_repository, name):
    figure = draw(solved_repository).values(name)

    assert len(figure.scene.of_kind("colorbar")) == 1


def test_loading_is_read_from_the_model(solved_repository):
    figure = draw(solved_repository).values("loading")

    assert figure.scene.meta["values"]["L12"]


def test_an_unknown_result_name_lists_the_known_ones(solved_repository):
    with pytest.raises(ValueError, match=r"voltage.*angle.*loading"):
        draw(solved_repository).values("sv.voltage")


def test_values_for_elements_not_drawn_say_so(small_grid):
    with pytest.warns(UserWarning, match="NOPE"):
        draw(small_grid).values({"A": 1.0, "NOPE": 2.0})


def test_values_aimed_at_the_wrong_kind_of_element_say_so(small_grid):
    """Branch values with target="node" colour nothing."""
    with pytest.warns(UserWarning, match="node"):
        draw(small_grid).values({"AB": 1.0, "BC": 2.0}, target="node")


def test_a_named_result_honours_its_target(solved_repository):
    figure = draw(solved_repository)

    with pytest.warns(UserWarning, match="branch"):
        figure.values("voltage", target="branch")
    assert figure.scene.of_kind("colorbar") == []


@pytest.mark.parametrize(
    "options",
    [{"cmap": "no_such_map"}, {"vmin": 500.0, "vmax": 300.0}, {"target": "bus"}],
)
def test_a_named_result_checks_its_options_at_once(solved_repository, options):
    with pytest.raises(ValueError):
        draw(solved_repository).values("voltage", **options)


def test_a_named_result_needs_the_repository(small_grid):
    with pytest.raises(ValueError, match="repository"):
        draw(small_grid).values("voltage")


def test_flows_are_read_from_the_model_when_none_are_given(solved_repository):
    figure = draw(solved_repository).flows()

    assert {p.id for p in figure.scene.of_kind("flow_arrow")} == {"L12", "L23"}


def test_flows_can_be_given_by_branch(small_grid):
    figure = draw(small_grid).flows({"AB": 5.0, "BC": -1.0})

    arrows = {p.id: p for p in figure.scene.of_kind("flow_arrow")}
    assert set(arrows) == {"AB", "BC"}
    assert isinstance(arrows["AB"], SymbolRef)


# ======================================================
# Notes, groups and marks
# ======================================================


def test_a_callout_is_a_boxed_note(small_grid):
    figure = draw(small_grid).callout("PSS off", "A")

    (note,) = figure.scene.of_kind("callout")
    assert note.text == "PSS off"
    assert note.boxed is True


def test_a_callout_without_a_box_is_plain_text(small_grid):
    figure = draw(small_grid).callout("N-1", "D", box=False)

    (note,) = figure.scene.of_kind("callout")
    assert isinstance(note, Text)
    assert note.boxed is False


def test_a_callout_can_point_at_another_element(small_grid):
    figure = draw(small_grid).callout("P-POD", "C", to="T1")

    assert figure.scene.of_kind("callout_link")
    assert figure.scene.of_kind("callout_arrow")


def test_a_callout_can_keep_to_one_side(small_grid):
    figure = draw(small_grid).callout("Above", "C", side="above")

    (note,) = figure.scene.of_kind("callout")
    node = next(m for m in figure.scene.of_kind("node") if m.id == "C")
    assert note.position[1] > node.position[1]


def test_a_region_outlines_a_group(small_grid):
    figure = draw(small_grid).region("D", "E", label="Feeder")

    (region,) = figure.scene.of_type(Region)
    assert region.id == "Feeder"


def test_a_region_with_no_targets_outlines_the_whole_drawing(small_grid):
    whole = draw(small_grid).region(label="Grid")
    part = draw(small_grid).region("D", "E", label="Feeder")

    (outline,) = whole.scene.of_type(Region)
    (feeder,) = part.scene.of_type(Region)
    assert outline.alpha < feeder.alpha  # the whole drawing is outlined softly
    xs = [x for x, _ in outline.points]
    assert max(xs) - min(xs) > max(x for x, _ in feeder.points) - min(
        x for x, _ in feeder.points
    )


def test_a_brace_spans_its_group(small_grid):
    figure = draw(small_grid).brace("A", "B", label="Area 1")

    (brace,) = figure.scene.of_kind("brace")
    assert isinstance(brace, Polyline)
    assert [t.text for t in figure.scene.of_kind("brace_label")] == ["Area 1"]


@pytest.mark.parametrize("kind", ["fault", "outage"])
def test_marks_flag_every_target(small_grid, kind):
    figure = draw(small_grid).mark("A", "AB", kind=kind)

    marks = figure.scene.of_kind("mark")
    assert {m.id for m in marks} == {"A", "AB"}
    assert {m.symbol for m in marks} == {kind}


def test_a_mark_defaults_to_a_fault(small_grid):
    (mark,) = draw(small_grid).mark("A").scene.of_kind("mark")

    assert mark.symbol == "fault"


def test_an_unknown_mark_lists_the_known_ones(small_grid):
    with pytest.raises(ValueError, match=r"fault.*outage"):
        draw(small_grid).mark("A", kind="explosion")


def test_the_overlays_argument_is_gone(small_grid):
    with pytest.raises(TypeError, match="overlays"):
        draw(small_grid, overlays=["voltage"])


# ======================================================
# Output details
# ======================================================


@pytest.mark.parametrize("name", ["grid.html", "grid.tex", "grid.tikz"])
def test_transparency_is_refused_where_the_format_cannot_have_it(
    small_grid, tmp_path, name
):
    with pytest.raises(ValueError, match="transparent"):
        draw(small_grid).save(tmp_path / name, transparent=True)


def test_a_notebook_shows_the_figure_at_the_style_resolution(small_grid):
    import struct

    from lazycim.viz.style import PRESETS

    data = draw(small_grid, style=PRESETS["ieee_1col"].with_(dpi=72))._repr_png_()

    width = struct.unpack(">I", data[16:20])[0]
    assert width == pytest.approx(PRESETS["ieee_1col"].width_in * 72, abs=2)


# ======================================================
# Options reach the drawing (found by mutation testing)
# ======================================================


def test_targets_of_every_sort_add_up(small_grid):
    figure = draw(small_grid).highlight("AB", select.voltage(max_kv=200))

    assert {p.id for p in figure.scene.of_kind("highlight")} == {"AB", "D", "E", "DE"}


def test_a_named_result_takes_its_own_scale_and_label(solved_repository):
    figure = draw(solved_repository).values(
        "voltage", label="U (kV)", cmap="viridis", vmin=390.0, vmax=410.0
    )

    (bar,) = figure.scene.of_kind("colorbar")
    assert (bar.label, bar.cmap, bar.vmin, bar.vmax) == (
        "U (kV)",
        "viridis",
        390.0,
        410.0,
    )


def test_values_of_your_own_take_their_scale_and_target(small_grid):
    with pytest.warns(UserWarning, match="'AB'"):  # a branch, and target="node"
        figure = draw(small_grid).values(
            {"A": 1.0, "AB": 2.0}, cmap="viridis", vmin=0.0, vmax=10.0, target="node"
        )

    (bar,) = figure.scene.of_kind("colorbar")
    assert (bar.cmap, bar.vmin, bar.vmax) == ("viridis", 0.0, 10.0)
    assert set(figure.scene.meta["values"]) == {"A"}


def test_a_callout_can_do_without_its_arrowhead(small_grid):
    figure = draw(small_grid).callout("P-POD", "C", to="T1", arrow=False)

    assert figure.scene.of_kind("callout_link")
    assert figure.scene.of_kind("callout_arrow") == []


def test_a_callout_can_keep_below(small_grid):
    figure = draw(small_grid).callout("Below", "C", side="below")

    (note,) = figure.scene.of_kind("callout")
    node = next(m for m in figure.scene.of_kind("node") if m.id == "C")
    assert note.position[1] < node.position[1]


def _width(region):
    xs = [x for x, _ in region.points]
    return max(xs) - min(xs)


def test_a_region_margin_makes_it_stand_further_off(small_grid):
    close = draw(small_grid).region("D", "E", margin=2.0).scene.of_type(Region)[0]
    far = draw(small_grid).region("D", "E", margin=30.0).scene.of_type(Region)[0]

    assert _width(far) - _width(close) == pytest.approx(56.0, abs=1.0)


def test_an_outline_margin_makes_it_stand_further_off(small_grid):
    close = draw(small_grid).region(margin=2.0).scene.of_type(Region)[0]
    far = draw(small_grid).region(margin=30.0).scene.of_type(Region)[0]

    assert _width(far) - _width(close) == pytest.approx(56.0, abs=1.0)


def test_the_kept_matplotlib_figure_is_a_figure_again_after_a_change(small_grid):
    from matplotlib.figure import Figure as MplFigure

    figure = draw(small_grid)
    figure.to_matplotlib()

    figure.highlight("A")

    assert isinstance(figure.to_matplotlib(), MplFigure)


@pytest.fixture
def ipython(monkeypatch):
    """A stand-in IPython, so these tests run whether or not it is installed.

    IPython comes with Jupyter (the ``dev`` extra), not with ``tests``, which is
    all CI installs. ``ipython.shell`` is what ``get_ipython()`` returns, and
    ``ipython.shown`` what ``display()`` was given.
    """
    import types

    fake = types.ModuleType("IPython")
    display = types.ModuleType("IPython.display")
    fake.display = display
    # matplotlib reads this from any IPython it finds when it opens a window;
    # a recent version tells it there is nothing to patch.
    fake.version_info = (9, 0, 0)
    fake.shell = None
    fake.shown = []
    fake.get_ipython = lambda: fake.shell
    display.display = fake.shown.append
    monkeypatch.setitem(sys.modules, "IPython", fake)
    monkeypatch.setitem(sys.modules, "IPython.display", display)
    return fake


@pytest.fixture
def windows(monkeypatch):
    """The matplotlib windows show() opens, without opening any."""
    import matplotlib.pyplot as plt

    opened = []
    real_figure = plt.figure

    def figure_of(*args, **kwargs):
        opened.append(real_figure(*args, **kwargs))
        return opened[-1]

    monkeypatch.setattr(plt, "figure", figure_of)
    monkeypatch.setattr(plt, "show", lambda *a, **k: None)
    yield opened
    for window in opened:
        plt.close(window)


def test_show_in_a_notebook_displays_the_figure_inline(small_grid, ipython, windows):
    class Kernel:
        kernel = object()

    ipython.shell = Kernel()

    figure = draw(small_grid)
    figure.show()

    assert ipython.shown == [figure]
    assert windows == []


def test_show_outside_a_notebook_draws_into_a_window_the_size_of_the_page(
    small_grid, ipython, windows
):
    ipython.shell = None  # IPython installed, but no kernel: a plain script

    figure = draw(small_grid)
    figure.show()

    (window,) = windows
    width, height = window.get_size_inches()
    assert width == pytest.approx(figure.scene.width / 72.0)
    assert height == pytest.approx(figure.scene.height / 72.0)
    assert window.axes


def test_show_without_ipython_installed_draws_into_a_window(
    small_grid, monkeypatch, windows
):
    monkeypatch.setitem(sys.modules, "IPython", None)  # `import IPython` fails

    draw(small_grid).show()

    assert len(windows) == 1


def test_the_interactive_figure_names_what_it_shows(small_grid):
    hover = " ".join(
        str(t)
        for trace in draw(small_grid).to_plotly().data
        for t in (trace.hovertext or ())
    )

    assert "AB" in hover and "A-B" in hover  # the branch's id and its name


def test_tikz_is_the_bare_picture_unless_asked_for_a_document(small_grid):
    figure = draw(small_grid)

    assert figure.to_tikz().startswith("% LazyCIM figure")
    assert figure.to_tikz(standalone=True).startswith(r"\documentclass")
