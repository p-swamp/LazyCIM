"""The matplotlib renderer: smoke tests on the Agg backend, not pixel checks."""

from __future__ import annotations

import matplotlib
import pytest

from lazycim.viz import overlay
from lazycim.viz.figure import Figure
from lazycim.viz.layout import Layout
from lazycim.viz.render.mpl import render_scene
from lazycim.viz.scene import Colorbar, Marker, Polyline, Region, Scene, SymbolRef, Text
from lazycim.viz.style import Style
from lazycim.viz.topology import build_topology_scene

matplotlib.use("Agg", force=True)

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
        title="Small grid",
        overlays=[
            overlay.values({"A": 1.0, "B": 3.0}, label="Value"),
            overlay.highlight("BC"),
            overlay.callout("N-1", near="D"),
            overlay.region("D", "E", label="Feeder"),
            overlay.mark("AB", "fault"),
        ],
    )


@pytest.fixture
def figure(small_grid, scene):
    return Figure(small_grid, Layout(POSITIONS), lambda overlays, layout: scene)


# ======================================================
# Rendering
# ======================================================


def test_the_matplotlib_figure_has_the_size_of_the_scene(scene):
    fig = render_scene(scene)

    assert fig.get_size_inches() == pytest.approx((scene.width / 72, scene.height / 72))


def test_every_text_primitive_becomes_a_text_artist(scene):
    fig = render_scene(scene)
    drawn = {t.get_text() for t in fig.axes[0].texts}

    assert {t.text for t in scene.of_type(Text)} <= drawn


def test_every_line_and_marker_is_drawn(scene):
    fig = render_scene(scene)
    ax = fig.axes[0]

    assert len(ax.lines) >= len(scene.of_type(Polyline)) + len(scene.of_type(Marker))


def test_regions_are_filled_polygons(scene):
    fig = render_scene(scene)

    assert len(scene.of_type(Region)) == 1
    assert any(p.get_fill() for p in fig.axes[0].patches)


def test_a_colour_bar_gets_its_own_axes(scene):
    fig = render_scene(scene)

    assert len(scene.of_type(Colorbar)) == 1
    assert len(fig.axes) == 2


def test_grayscale_scenes_render(small_grid):
    gray = build_topology_scene(
        small_grid,
        Layout(POSITIONS),
        style="ieee_1col_gray",
        overlays=[overlay.values({"A": 1.0, "B": 3.0})],
    )

    assert render_scene(gray).axes


def test_every_symbol_in_the_set_can_be_drawn():
    from lazycim.viz.symbols import SYMBOLS

    names = sorted(SYMBOLS)
    scene = Scene(
        200,
        60,
        Style(),
        [
            SymbolRef(name, (15.0 + 18 * i, 30.0), 12.0, 30.0)
            for i, name in enumerate(names)
        ],
    )

    assert render_scene(scene).axes


def test_an_unfilled_symbol_leaves_what_is_behind_it_visible():
    scene = Scene(50, 50, Style(), [SymbolRef("outage", (25, 25), 20.0, fill=None)])

    assert render_scene(scene).axes[0].patches[0].get_facecolor()[3] == 0.0


def test_rendering_does_not_touch_global_matplotlib_state(scene):
    before = dict(matplotlib.rcParams)

    render_scene(scene)

    assert dict(matplotlib.rcParams) == before


# ======================================================
# Saving
# ======================================================


def test_a_pdf_is_written_with_embedded_fonts(figure, tmp_path):
    path = figure.save(tmp_path / "grid.pdf")

    data = path.read_bytes()
    assert data.startswith(b"%PDF")
    assert b"/Type3" not in data  # IEEE rejects Type 3 fonts


def test_an_svg_is_written(figure, tmp_path):
    path = figure.save(tmp_path / "grid.svg")

    assert b"<svg" in path.read_bytes()


def test_a_png_is_written_at_the_style_resolution(figure, tmp_path):
    path = figure.save(tmp_path / "grid.png")

    data = path.read_bytes()
    assert data.startswith(b"\x89PNG")
    width = int.from_bytes(data[16:20], "big")
    assert width == pytest.approx(
        figure.scene.width / 72 * figure.scene.style.dpi, abs=2
    )


def test_the_resolution_can_be_chosen(figure, tmp_path):
    path = figure.save(tmp_path / "low.png", dpi=72)

    assert int.from_bytes(path.read_bytes()[16:20], "big") == pytest.approx(
        figure.scene.width, abs=2
    )


def test_save_returns_the_path_it_wrote(figure, tmp_path):
    assert figure.save(str(tmp_path / "x.png")) == tmp_path / "x.png"


def test_the_extension_decides_the_format_without_regard_to_case(figure, tmp_path):
    assert figure.save(tmp_path / "grid.PDF").read_bytes().startswith(b"%PDF")


def test_an_unsupported_extension_lists_the_supported_ones(figure, tmp_path):
    with pytest.raises(ValueError, match=r"\.pdf.*\.png.*\.svg"):
        figure.save(tmp_path / "grid.bmp")


def test_a_missing_extension_is_refused(figure, tmp_path):
    with pytest.raises(ValueError, match="extension"):
        figure.save(tmp_path / "grid")


def test_saving_twice_gives_the_same_svg_and_pdf(figure, tmp_path):
    """No timestamps, so a figure under version control does not churn."""
    for extension in ("svg", "pdf"):
        first = figure.save(tmp_path / f"one.{extension}").read_bytes()
        second = figure.save(tmp_path / f"two.{extension}").read_bytes()
        assert first == second


def test_a_notebook_shows_the_figure_as_png(figure):
    assert figure._repr_png_().startswith(b"\x89PNG")


def test_the_figure_gives_back_a_matplotlib_figure(figure):
    assert figure.to_matplotlib().axes


def test_the_figure_keeps_what_it_was_made_from(figure, small_grid):
    assert figure.graph is small_grid
    assert figure.layout.positions == POSITIONS | {}


def test_to_svg_gives_markup_ready_to_embed_in_a_page(figure):
    """No XML prolog or doctype, so it can sit inside HTML."""
    text = figure.to_svg()

    assert text.lstrip().startswith("<svg")
    assert "<?xml" not in text and "<!DOCTYPE" not in text
    assert text.rstrip().endswith("</svg>")


def test_to_svg_is_reproducible(figure):
    assert figure.to_svg() == figure.to_svg()


def test_a_region_without_an_outline_is_one_filled_patch():
    from lazycim.viz.render.mpl import render_scene
    from lazycim.viz.scene import Region, Scene

    scene = Scene(
        100,
        60,
        Style(),
        [Region(((0, 0), (10, 0), (5, 8)), "#0072B2", 1.0, outline=False)],
    )

    (patch,) = render_scene(scene).axes[0].patches
    assert patch.get_fill() and patch.get_linewidth() == 0.0
