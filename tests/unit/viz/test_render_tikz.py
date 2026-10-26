"""The TikZ renderer: exact text for small scenes, structure for real ones."""

from __future__ import annotations

import pytest

from lazycim.viz import overlay
from lazycim.viz.figure import Figure
from lazycim.viz.layout import Layout
from lazycim.viz.render.tikz import latex_escape, scene_to_tikz
from lazycim.viz.scene import (
    Colorbar,
    Marker,
    Polyline,
    Region,
    Scene,
    SymbolRef,
    Text,
)
from lazycim.viz.style import Style
from lazycim.viz.topology import build_topology_scene


def scene_of(*primitives, width=100.0, height=60.0) -> Scene:
    return Scene(width, height, Style(), list(primitives))


HEAD = """% LazyCIM figure, 100 x 60 pt
\\begin{tikzpicture}[x=1pt, y=1pt, line cap=butt, line join=round]
"""
BOX = "\\useasboundingbox (0,0) rectangle (100,60);\n"
TAIL = "\\end{tikzpicture}\n"


# ======================================================
# Exact output
# ======================================================


def test_an_empty_scene_is_just_the_frame():
    assert scene_to_tikz(scene_of()) == HEAD + BOX + TAIL


def test_a_line_is_one_draw_command_with_a_named_colour():
    scene = scene_of(Polyline(((0, 0), (10, 5.5)), "#ff0000", 0.8))

    assert scene_to_tikz(scene) == (
        HEAD
        + "\\definecolor{lc0}{HTML}{FF0000}\n"
        + BOX
        + "\\draw[lc0, line width=0.8pt] (0,0) -- (10,5.5);\n"
        + TAIL
    )


@pytest.mark.parametrize(
    ("given", "defined"),
    [
        ("red", "FF0000"),
        ("#f80", "FF8800"),
        ("tab:blue", "1F77B4"),
        ("#FF000080", "FF0000"),
    ],
)
def test_any_colour_matplotlib_reads_is_defined_as_six_hex_digits(given, defined):
    """LaTeX's HTML colour model takes exactly six hex digits, nothing else."""
    out = scene_to_tikz(scene_of(Polyline(((0, 0), (10, 0)), given, 1.0)))

    assert f"\\definecolor{{lc0}}{{HTML}}{{{defined}}}\n" in out


def test_one_colour_written_two_ways_is_defined_once():
    out = scene_to_tikz(
        scene_of(
            Polyline(((0, 0), (10, 0)), "red", 1.0),
            Polyline(((0, 5), (10, 5)), "#FF0000", 1.0),
        )
    )

    assert out.count("\\definecolor") == 1


def test_dashes_and_fading_become_options():
    scene = scene_of(
        Polyline(((0, 0), (10, 0)), "#000000", 1.0, dashes=(6.0, 2.0), alpha=0.35)
    )

    assert (
        "\\draw[lc0, line width=1pt, dash pattern=on 6pt off 2pt, opacity=0.35] "
        "(0,0) -- (10,0);" in scene_to_tikz(scene)
    )


def test_a_marker_is_a_node_of_the_matching_shape():
    scene = scene_of(Marker((5, 5), 4.5, "o", "#ff0000", "#000000"))

    assert (
        "\\node[circle, draw=lc1, fill=lc0, line width=0.5pt, minimum size=4.5pt, "
        "inner sep=0pt] at (5,5) {};" in scene_to_tikz(scene)
    )


@pytest.mark.parametrize(
    ("code", "shape"),
    [
        ("s", "rectangle"),
        ("D", "diamond"),
        ("^", "regular polygon, regular polygon sides=3"),
        ("v", "regular polygon, regular polygon sides=3, shape border rotate=180"),
        ("h", "regular polygon, regular polygon sides=6"),
    ],
)
def test_marker_codes_map_to_shapes(code, shape):
    scene = scene_of(Marker((5, 5), 4.5, code, "#ffffff", "#000000"))

    assert f"\\node[{shape}, draw=" in scene_to_tikz(scene)


def test_text_is_a_node_anchored_as_asked():
    scene = scene_of(Text((10, 20), "NARVIK", 7.0, ha="left", halo=False))

    assert (
        "\\node[anchor=west, text=lc0, font=\\fontsize{7}{8.4}\\selectfont, "
        "inner sep=0pt] at (10,20) {NARVIK};" in scene_to_tikz(scene)
    )


@pytest.mark.parametrize(
    ("ha", "va", "anchor"),
    [
        ("center", "center", "center"),
        ("left", "center", "west"),
        ("right", "center", "east"),
        ("center", "top", "north"),
        ("center", "bottom", "south"),
        ("left", "top", "north west"),
        ("right", "bottom", "south east"),
    ],
)
def test_alignment_maps_to_an_anchor(ha, va, anchor):
    scene = scene_of(Text((10, 20), "A", 7.0, ha=ha, va=va))

    assert f"\\node[anchor={anchor}," in scene_to_tikz(scene)


def test_a_halo_is_a_translucent_white_background():
    scene = scene_of(Text((10, 20), "A", 7.0, halo=True))

    assert "fill=white, fill opacity=0.65, text opacity=1" in scene_to_tikz(scene)


def test_a_boxed_text_gets_a_frame():
    scene = scene_of(Text((10, 20), "N-1", 7.0, boxed=True))

    assert "draw=gray, fill=white, rounded corners=1pt" in scene_to_tikz(scene)


def test_bold_text_is_bold():
    assert "\\bfseries" in scene_to_tikz(scene_of(Text((1, 1), "A", 7.0, bold=True)))


def test_a_region_is_a_dashed_translucent_polygon():
    scene = scene_of(Region(((0, 0), (10, 0), (5, 8)), "#0072B2", alpha=0.1))

    assert (
        "\\filldraw[fill=lc0, fill opacity=0.1, draw=lc0, dash pattern=on 4pt off 2pt, "
        "line width=0.6pt] (0,0) -- (10,0) -- (5,8) -- cycle;" in scene_to_tikz(scene)
    )


def test_a_region_without_an_outline_is_only_filled():
    scene = scene_of(
        Region(((0, 0), (10, 0), (5, 8)), "#0072B2", alpha=1.0, outline=False)
    )

    assert "\\fill[fill=lc0] (0,0) -- (10,0) -- (5,8) -- cycle;" in scene_to_tikz(scene)


def test_a_symbol_is_drawn_from_its_shapes_in_place():
    scene = scene_of(
        SymbolRef("switch_closed", (50, 30), 10.0, 0.0, "#000000", "#ffffff")
    )
    out = scene_to_tikz(scene)

    assert "(46.5,26.5) -- (53.5,26.5) -- (53.5,33.5) -- (46.5,33.5) -- cycle;" in out
    assert "fill=lc0" in out


def test_a_symbol_turns_with_its_rotation():
    scene = scene_of(SymbolRef("switch_closed", (50, 30), 10.0, 90.0))

    assert (
        "(53.5,26.5) -- (53.5,33.5) -- (46.5,33.5) -- (46.5,26.5) -- cycle;"
        in scene_to_tikz(scene)
    )


def test_a_ring_is_a_circle_of_the_scaled_radius():
    scene = scene_of(SymbolRef("outage", (50, 30), 10.0, 0.0, "#000000", None))

    assert "circle (4.5pt)" in scene_to_tikz(scene)


def test_a_glyph_stays_upright():
    scene = scene_of(SymbolRef("generator", (50, 30), 10.0, 45.0))

    assert "{G};" in scene_to_tikz(scene)


def test_a_colour_bar_is_a_run_of_filled_slices_with_labels():
    bar = Colorbar((10, 5), 80.0, 6.0, "cividis", 0.0, 1.0, "Loading", size=7.0)
    out = scene_to_tikz(scene_of(bar))

    assert out.count("\\fill[") >= 20
    assert "{Loading};" in out
    assert "{0};" in out and "{1};" in out


# ======================================================
# Escaping
# ======================================================


@pytest.mark.parametrize(
    ("raw", "escaped"),
    [
        ("A&B", r"A\&B"),
        ("100%", r"100\%"),
        ("a_b", r"a\_b"),
        ("#1", r"\#1"),
        ("$5", r"\$5"),
        ("{x}", r"\{x\}"),
        ("x^2", r"x\textasciicircum{}2"),
        ("a~b", r"a\textasciitilde{}b"),
        ("a\\b", r"a\textbackslash{}b"),
        ("plain", "plain"),
    ],
)
def test_latex_special_characters_are_escaped(raw, escaped):
    assert latex_escape(raw) == escaped


def test_text_in_a_node_is_escaped():
    out = scene_to_tikz(scene_of(Text((1, 1), "ASKER_2 & 50%", 7.0)))

    assert r"{ASKER\_2 \& 50\%};" in out


def test_a_multiplication_sign_becomes_a_latex_command():
    out = scene_to_tikz(scene_of(Text((1, 1), "\u00d73", 7.0)))

    assert r"{\ensuremath{\times}3};" in out


# ======================================================
# A whole figure
# ======================================================


@pytest.fixture
def figure(small_grid):
    positions = {
        "A": (0.0, 3.0),
        "B": (4.0, 3.0),
        "C": (2.0, 3.0),
        "D": (2.0, 1.5),
        "E": (2.0, 0.0),
        "F": (6.0, 3.0),
    }
    scene = build_topology_scene(
        small_grid,
        Layout(positions),
        title="Small grid",
        overlays=[
            overlay.values({"A": 1.0, "B": 3.0}, label="Value"),
            overlay.highlight("BC"),
            overlay.callout("N-1", near="D"),
            overlay.region("D", "E", label="Feeder"),
        ],
    )
    return Figure(small_grid, Layout(positions), lambda overlays, layout: scene)


def test_a_real_figure_is_a_balanced_tikzpicture(figure):
    out = figure.to_tikz()

    assert out.count("\\begin{tikzpicture}") == 1
    assert out.count("\\end{tikzpicture}") == 1
    assert out.count("{") == out.count("}") + out.count("\\{") - out.count("\\}")


def test_every_colour_used_is_defined(figure):
    import re

    out = figure.to_tikz()
    defined = set(re.findall(r"\\definecolor\{(lc\d+)\}", out))
    used = set(re.findall(r"\blc\d+\b", out)) - defined

    assert defined
    assert used == set()


def test_the_output_has_no_python_leftovers(figure):
    out = figure.to_tikz()

    assert "None" not in out
    assert "nan" not in out.replace("\nan", "")


def test_a_standalone_document_loads_what_it_needs(figure):
    out = figure.to_tikz(standalone=True)

    assert out.startswith("\\documentclass[tikz")
    assert "\\usetikzlibrary{shapes.geometric}" in out
    assert out.rstrip().endswith("\\end{document}")


def test_saving_a_tex_file_writes_a_standalone_document(figure, tmp_path):
    path = figure.save(tmp_path / "grid.tex")

    assert "\\documentclass" in path.read_text(encoding="utf-8")


def test_saving_a_tikz_file_writes_the_picture_only(figure, tmp_path):
    path = figure.save(tmp_path / "grid.tikz")

    text = path.read_text(encoding="utf-8")
    assert "\\documentclass" not in text
    assert text.startswith("% LazyCIM figure")


def test_tikz_output_is_reproducible_and_uses_lf(figure, tmp_path):
    first = figure.save(tmp_path / "a.tikz").read_bytes()
    second = figure.save(tmp_path / "b.tikz").read_bytes()

    assert first == second
    assert b"\r" not in first


def test_every_primitive_kind_in_a_real_figure_is_drawn(figure):
    out = figure.to_tikz()

    for marker in ("\\node[circle", "\\draw[lc", "\\filldraw[fill=lc", "N-1", "Feeder"):
        assert marker in out
