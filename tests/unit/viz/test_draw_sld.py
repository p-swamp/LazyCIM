"""draw_sld and the query shortcut."""

from __future__ import annotations

import pytest

from lazycim import F, L
from lazycim.viz import draw_sld, overlay, select
from lazycim.viz.figure import Figure
from lazycim.viz.layout import Layout
from lazycim.viz.scene import Polyline


def bars(figure):
    return {p.id: p for p in figure.scene.of_kind("bar") if isinstance(p, Polyline)}


def test_a_repository_is_drawn_as_a_single_line_diagram(mini_repository):
    figure = draw_sld(mini_repository)

    assert isinstance(figure, Figure)
    assert set(bars(figure)) == {"TN1", "TN2", "TN3", "TN4"}
    assert figure.graph.level == "topological_node"


def test_a_ready_graph_can_be_drawn(small_grid):
    figure = draw_sld(small_grid)

    assert len(bars(figure)) == 5  # F hangs off an open breaker and is left out


def test_the_default_layout_is_snapped_to_a_grid(small_grid):
    figure = draw_sld(small_grid)

    assert figure.layout.coordinate_system == "abstract"
    assert all(x == int(x) and y == int(y) for x, y in figure.layout.positions.values())


def test_a_layout_with_bars_is_used(small_grid):
    given = Layout(
        {"A": (0, 0), "B": (6, 0), "C": (3, 0), "D": (3, -3), "E": (3, -6)},
        bars={"A": ("v", 2.0)},
    )

    figure = draw_sld(small_grid, layout=given)

    (x0, y0), (x1, y1) = bars(figure)["A"].points
    assert x0 == x1 and y1 > y0
    assert figure.layout.bars == {"A": ("v", 2.0)}


def test_a_selection_restricts_the_diagram(small_grid):
    figure = draw_sld(small_grid, select=select.containers("r2"))

    assert set(bars(figure)) == {"C", "D", "E"}


def test_a_connectivity_level_diagram_is_refused(mini_repository):
    with pytest.raises(ValueError, match="bus level"):
        draw_sld(mini_repository, level="connectivity_node")


def test_the_substation_level_is_drawn_with_a_bar_per_substation(mini_repository):
    figure = draw_sld(mini_repository, level="substation")

    assert set(bars(figure)) == {"S1", "S2", "S3"}


def test_overlays_and_names_work_as_in_a_topology(solved_repository):
    figure = draw_sld(solved_repository, overlays=["sv.voltage", "flow_arrows"])

    assert figure.scene.of_kind("flow_arrow")
    assert figure.scene.meta["values"]


def test_a_diagram_layout_gives_bars_from_busbars(diagram_repository):
    figure = draw_sld(
        diagram_repository,
        level="topological_node",
        layout_method="diagram",
        diagram="Station 1",
    )

    assert set(figure.layout.positions) == set(figure.graph.nodes)


def test_a_figure_saves_in_every_format(small_grid, tmp_path):
    figure = draw_sld(small_grid)

    for name in ("a.pdf", "a.svg", "a.png", "a.tex", "a.tikz", "a.html"):
        assert figure.save(tmp_path / name).stat().st_size > 0


def test_the_query_shortcut_draws_a_single_line_diagram(mini_repository):
    figure = (
        mini_repository.query(L.ACLineSegments).where(F.name == "Line 12").draw("sld")
    )

    assert set(bars(figure)) == {"TN1", "TN2"}


def test_the_query_shortcut_still_lists_the_kinds(mini_repository):
    with pytest.raises(ValueError, match="sld"):
        mini_repository.query(L.ACLineSegments).draw("hologram")


def test_an_overlay_object_passes_through(small_grid):
    figure = draw_sld(small_grid, overlays=[overlay.highlight("A")])

    assert figure.scene.of_kind("highlight")
