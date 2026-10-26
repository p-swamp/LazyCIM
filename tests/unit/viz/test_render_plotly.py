"""The Plotly renderer: structure of the figure it builds, not its pixels."""

from __future__ import annotations

import json

import pytest

from lazycim.viz import overlay
from lazycim.viz.figure import Figure
from lazycim.viz.layout import Layout
from lazycim.viz.render.plotly import scene_to_plotly
from lazycim.viz.scene import Marker, Polyline, Region, Scene, SymbolRef, Text
from lazycim.viz.style import Style
from lazycim.viz.topology import build_topology_scene

POSITIONS = {
    "A": (0.0, 3.0),
    "B": (4.0, 3.0),
    "C": (2.0, 3.0),
    "D": (2.0, 1.5),
    "E": (2.0, 0.0),
    "F": (6.0, 3.0),
}


@pytest.fixture
def scene(small_grid):
    return build_topology_scene(
        small_grid,
        Layout(POSITIONS),
        title="Small <grid> & co",
        overlays=[
            overlay.values({"A": 1.5, "AB": 0.4}, label="Quantity"),
            overlay.callout("N-1", near="D"),
            overlay.region("D", "E", label="Feeder"),
            overlay.mark("BC", "fault"),
        ],
    )


@pytest.fixture
def plotly_figure(scene, small_grid):
    return scene_to_plotly(scene, small_grid)


def trace(figure, name):
    found = [t for t in figure.data if t.name == name]
    assert len(found) == 1, f"{name}: {[t.name for t in figure.data]}"
    return found[0]


# ======================================================
# The canvas
# ======================================================


def test_the_axes_are_the_page_and_keep_their_proportions(plotly_figure, scene):
    layout = plotly_figure.layout

    assert tuple(layout.xaxis.range) == (0.0, scene.width)
    assert tuple(layout.yaxis.range) == (0.0, scene.height)
    assert layout.yaxis.scaleanchor == "x"
    assert layout.xaxis.visible is False and layout.yaxis.visible is False


def test_the_figure_is_as_large_as_the_page_in_pixels(plotly_figure, scene):
    assert plotly_figure.layout.width == pytest.approx(scene.width * 96 / 72, abs=1)
    assert plotly_figure.layout.height == pytest.approx(scene.height * 96 / 72, abs=1)


def test_the_background_is_white_and_there_is_no_legend_box(plotly_figure):
    assert plotly_figure.layout.plot_bgcolor == "white"
    assert plotly_figure.layout.showlegend is False


# ======================================================
# Hover
# ======================================================


def test_each_node_shows_its_id_name_and_voltage_on_hover(plotly_figure):
    nodes = trace(plotly_figure, "nodes")

    assert len(nodes.x) == 6
    hover = dict(zip(nodes.customdata, nodes.hovertext, strict=True))
    assert "D" in hover["D"] and "132" in hover["D"]
    assert nodes.hoverinfo == "text"


def test_values_appear_in_the_hover_text(plotly_figure):
    nodes = trace(plotly_figure, "nodes")
    hover = dict(zip(nodes.customdata, nodes.hovertext, strict=True))

    assert "Quantity: 1.5" in hover["A"]
    assert "Quantity" not in hover["B"]


def test_each_branch_shows_its_name_kind_and_voltage_on_hover(plotly_figure):
    hover = trace(plotly_figure, "branch hover")
    text = dict(zip(hover.customdata, hover.hovertext, strict=True))

    assert "T1" in text["T1"] and "transformer" in text["T1"]
    assert "Quantity: 0.4" in text["AB"]


def test_hover_text_cannot_inject_markup(small_grid):
    scene = build_topology_scene(small_grid, Layout(POSITIONS))
    named = small_grid.nodes["A"].__class__("A", "<b>X</b> & Y", "bus", 420)
    nodes = dict(small_grid.nodes, A=named)
    graph = small_grid.__class__(
        small_grid.level, nodes, small_grid.branches, small_grid.attachments
    )

    figure = scene_to_plotly(scene, graph)

    hover = dict(
        zip(
            trace(figure, "nodes").customdata,
            trace(figure, "nodes").hovertext,
            strict=True,
        )
    )
    assert "&lt;b&gt;X&lt;/b&gt; &amp; Y" in hover["A"]


# ======================================================
# Drawing
# ======================================================


def test_lines_of_one_style_share_a_trace_with_gaps_between(plotly_figure):
    lines = [t for t in plotly_figure.data if t.name == "lines"]

    assert lines
    assert any(None in t.x for t in lines)


def test_dashes_become_a_pixel_pattern():
    scene = Scene(
        100,
        60,
        Style(),
        [Polyline(((0, 0), (10, 0)), "#000000", 1.0, dashes=(6.0, 2.0))],
    )

    (line,) = [t for t in scene_to_plotly(scene).data if t.name == "lines"]

    assert line.line.dash == "8px,2.67px"


def test_a_marker_keeps_its_colours_and_shape():
    scene = Scene(
        100, 60, Style(), [Marker((5, 5), 6.0, "s", "#ff0000", "#000000", id="n")]
    )

    nodes = trace(scene_to_plotly(scene), "nodes")

    assert nodes.marker.symbol == ("square",)
    assert nodes.marker.color == ("#ff0000",)
    assert nodes.marker.line.color == ("#000000",)


def _drawn(figure):
    """Visible traces in the order Plotly paints them, by name and colour."""
    found = []
    for t in figure.data:
        if t.mode == "lines":
            found.append((t.name, t.line.color))
        elif t.mode == "markers" and t.name in ("nodes", "markers"):
            found.append((t.name, t.marker.color[0]))
    return found


def test_traces_are_painted_in_the_scene_s_drawing_order():
    """Added front first, a line with a lower z must still be painted first."""
    scene = Scene(
        100,
        60,
        Style(),
        [
            Polyline(((0, 0), (10, 0)), "#000000", 1.0, z=1.0),
            Polyline(((0, 0), (10, 0)), "#ff0000", 4.0, z=0.8, kind="highlight"),
            SymbolRef("load", (5, 5), 6.0, z=3.5),
            Marker((5, 5), 6.0, "o", "#00ff00", "#000000", z=3.0, id="n"),
        ],
    )

    drawn = _drawn(scene_to_plotly(scene))

    assert drawn.index(("lines", "#ff0000")) < drawn.index(("lines", "#000000"))
    assert drawn.index(("nodes", "#00ff00")) < drawn.index(("symbols", "#000000"))


def test_a_highlight_halo_is_painted_under_its_branch(small_grid):
    scene = build_topology_scene(
        small_grid, Layout(POSITIONS), overlays=[overlay.highlight("AB", color="red")]
    )

    drawn = _drawn(scene_to_plotly(scene, small_grid))
    branch = next(p.color for p in scene.of_kind("branch") if p.id == "AB")

    assert drawn.index(("lines", "#ff0000")) < drawn.index(("lines", branch))


def test_each_marker_keeps_its_own_opacity():
    """A faded marker must not fade the others that share its trace."""
    scene = Scene(
        100,
        60,
        Style(),
        [
            Marker((5, 5), 6.0, "o", "#ff0000", "#000000", alpha=1.0, kind="legend"),
            Marker((9, 5), 6.0, "o", "#ff0000", "#000000", alpha=0.4, kind="halo"),
        ],
    )

    markers = trace(scene_to_plotly(scene), "markers")

    assert markers.marker.opacity == (1.0, 0.4)


def test_a_symbol_is_drawn_as_filled_polygons_and_lines(plotly_figure):
    symbols = [t for t in plotly_figure.data if t.name == "symbols"]

    assert symbols
    assert any(t.fill == "toself" for t in symbols)


def test_a_glyph_becomes_a_text_annotation():
    scene = Scene(100, 60, Style(), [SymbolRef("generator", (50, 30), 12.0)])

    texts = [a.text for a in scene_to_plotly(scene).layout.annotations]

    assert "G" in texts


def test_text_becomes_annotations_with_escaped_markup(plotly_figure):
    texts = [a.text for a in plotly_figure.layout.annotations]

    assert "<b>Small &lt;grid&gt; &amp; co</b>" in texts
    assert "N-1" in texts


def test_a_boxed_text_has_a_border():
    scene = Scene(100, 60, Style(), [Text((10, 10), "N-1", 7.0, boxed=True)])

    (note,) = scene_to_plotly(scene).layout.annotations

    assert note.bordercolor
    assert note.showarrow is False


def test_a_region_is_a_filled_dashed_polygon(plotly_figure):
    region = trace(plotly_figure, "regions")

    assert region.fill == "toself"
    assert region.line.dash


def test_a_region_without_an_outline_has_no_edge():
    scene = Scene(
        100,
        60,
        Style(),
        [Region(((0, 0), (10, 0), (5, 8)), "#0072B2", 1.0, outline=False)],
    )

    region = trace(scene_to_plotly(scene), "regions")

    assert region.fill == "toself" and region.line.width == 0


def test_a_colour_bar_is_a_hidden_trace_carrying_the_scale(plotly_figure):
    bar = trace(plotly_figure, "colour scale")

    assert bar.marker.showscale is True
    assert (bar.marker.cmin, bar.marker.cmax) == (0.4, 1.5)
    assert bar.marker.colorbar.title.text == "Quantity"
    assert bar.hoverinfo == "skip"


# ======================================================
# Output
# ======================================================


def test_the_figure_serialises_to_json(plotly_figure):
    assert json.loads(plotly_figure.to_json())["data"]


def test_a_figure_gives_plotly_and_saves_as_html(scene, small_grid, tmp_path):
    figure = Figure(small_grid, Layout(POSITIONS), lambda overlays, layout: scene)

    assert figure.to_plotly().data
    path = figure.save(tmp_path / "grid.html")

    text = path.read_text(encoding="utf-8")
    assert "plotly" in text.lower()
    assert "Quantity: 1.5" in text


def test_the_html_is_reproducible(scene, small_grid, tmp_path):
    figure = Figure(small_grid, Layout(POSITIONS), lambda overlays, layout: scene)
    first = figure.save(tmp_path / "a.html").read_text(encoding="utf-8")
    second = figure.save(tmp_path / "b.html").read_text(encoding="utf-8")

    # Plotly gives each div a random id; everything else must match.
    import re

    def strip(text):
        return re.sub(r"[0-9a-f]{8}-[0-9a-f-]{27}", "ID", text)

    assert strip(first) == strip(second)


# ======================================================
# Single-line diagrams
# ======================================================


def test_each_bar_shows_its_id_name_and_voltage_on_hover(small_grid):
    from lazycim.viz.sld.builder import build_sld_scene

    positions = {"A": (0, 3), "C": (4, 3), "B": (8, 3), "D": (4, 1.5), "E": (4, 0)}
    graph = small_grid.subgraph(set(positions))
    scene = build_sld_scene(
        graph, Layout(positions), overlays=[overlay.values({"A": 2.5}, label="Angle")]
    )

    figure = scene_to_plotly(scene, graph)

    bars = trace(figure, "bar hover")
    text = dict(zip(bars.customdata, bars.hovertext, strict=True))
    assert set(text) == set(positions)
    assert "132" in text["D"] and "D" in text["D"]
    assert "Angle: 2.5" in text["A"]
