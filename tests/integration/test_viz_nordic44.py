"""Extracting and drawing the real Nordic44 grid.

Counts are exact because the corpus is pinned to a commit SHA.
"""

from __future__ import annotations

import pytest

from lazycim.viz.graph import GridGraph

pytestmark = pytest.mark.integration


@pytest.fixture
def topology(nordic44_repository) -> GridGraph:
    repo, _ = nordic44_repository
    return GridGraph.from_repository(repo)


def test_the_default_level_is_the_topological_node(topology):
    assert topology.level == "topological_node"
    assert len(topology.nodes) == 60


def test_every_line_and_transformer_becomes_a_branch(topology):
    kinds = [b.kind for b in topology.branches.values()]

    assert kinds.count("line") == 68
    assert kinds.count("transformer") == 12


def test_the_equipment_on_the_buses_is_attached(topology):
    kinds = [a.kind for a in topology.attachments.values()]

    assert kinds.count("generator") == 80
    assert kinds.count("load") == 48
    assert kinds.count("shunt") == 8


def test_voltage_levels_come_from_the_base_voltages(topology):
    assert topology.voltages() == [420.0, 300.0, 135.0]
    assert all(node.nominal_kv is not None for node in topology.nodes.values())


def test_every_node_knows_its_substation(topology):
    assert all(node.substation is not None for node in topology.nodes.values())


def test_the_substation_level_has_one_node_per_substation(nordic44_repository):
    repo, _ = nordic44_repository
    graph = GridGraph.from_repository(repo, level="substation")

    assert len(graph.nodes) == 44


def test_extraction_stays_within_a_bounded_number_of_queries(nordic44_repository):
    """Warm the ontology first: its discovery is a one-off cost."""
    repo, _ = nordic44_repository
    GridGraph.from_repository(repo, level="substation")

    with repo.measure() as work:
        GridGraph.from_repository(repo)

    assert work.queries < 40


# ======================================================
# Drawing
# ======================================================


@pytest.mark.parametrize("style", ["ieee_1col", "ieee_2col"])
@pytest.mark.parametrize("grayscale", [False, True])
def test_the_grid_draws_in_the_paper_presets(
    nordic44_repository, tmp_path, style, grayscale
):
    from lazycim.viz import draw_topology

    repo, _ = nordic44_repository

    figure = draw_topology(repo, style=style, grayscale=grayscale, title="Nordic44")
    written = figure.save(tmp_path / "nordic44.pdf")

    assert written.read_bytes().startswith(b"%PDF")
    assert (
        len(figure.scene.of_kind("node")) == 45
    )  # 60 buses, minus those only open switches reached
    assert figure.scene.width == pytest.approx(
        {"ieee_1col": 252.0, "ieee_2col": 515.6}[style], abs=0.5
    )


def test_open_switches_leave_the_default_drawing_but_not_the_graph(nordic44_repository):
    from lazycim.viz import draw_topology

    repo, _ = nordic44_repository

    shown = draw_topology(repo, switches=True)
    hidden = draw_topology(repo)

    assert len(shown.graph.nodes) == 60
    assert len(hidden.graph.nodes) == 45
    assert not any(b.kind == "switch" for b in hidden.graph.branches.values())


def test_a_neighbourhood_can_be_drawn_around_a_substation(nordic44_repository):
    from lazycim.viz import draw_topology, select

    repo, _ = nordic44_repository
    oslo = next(
        n
        for n in draw_topology(repo).graph.nodes.values()
        if n.substation.name == "OSLO"
    )

    figure = draw_topology(repo, select=select.around(oslo.id, hops=1))

    assert 2 <= len(figure.graph.nodes) < 20
    assert oslo.id in figure.graph.nodes


def test_the_high_voltage_backbone_is_a_selection_away(nordic44_repository):
    from lazycim.viz import draw_topology, select

    repo, _ = nordic44_repository

    figure = draw_topology(repo, select=select.voltage(min_kv=400))

    assert {n.nominal_kv for n in figure.graph.nodes.values()} == {420.0}


def test_a_hand_tuned_layout_survives_a_round_trip_through_the_sidecar(
    nordic44_repository, tmp_path
):
    from lazycim.viz import draw_topology

    repo, _ = nordic44_repository
    first = draw_topology(repo)
    node = next(iter(first.graph.nodes))
    first.layout.update({node: (99.0, 99.0)}).save(tmp_path / "n44.layout.json")

    again = draw_topology(repo, layout=tmp_path / "n44.layout.json")

    assert again.layout[node] == (99.0, 99.0)


# ======================================================
# Single-line diagrams
# ======================================================


def test_the_grid_draws_as_a_single_line_diagram(nordic44_repository, tmp_path):
    from lazycim.viz import draw_sld

    repo, _ = nordic44_repository

    figure = draw_sld(repo, style="ieee_2col", title="Nordic44")

    assert len(figure.scene.of_kind("bar")) == 45
    for name in ("sld.pdf", "sld.svg", "sld.tex", "sld.html"):
        assert figure.save(tmp_path / name).stat().st_size > 0


def test_the_models_own_diagram_places_the_substations_as_bars(nordic44_repository):
    from lazycim.viz import draw_sld

    repo, _ = nordic44_repository

    figure = draw_sld(
        repo, level="substation", layout_method="diagram", style="ieee_2col"
    )

    assert len(figure.scene.of_kind("bar")) == 44
    assert figure.layout.coordinate_system == "diagram"
    assert figure.scene.meta["bar_overlaps"] == 0


def test_a_substation_diagram_gives_the_bus_bars_their_lengths(nordic44_repository):
    from lazycim.viz.graph import GridGraph
    from lazycim.viz.layout.dl import dl_layout

    repo, _ = nordic44_repository
    graph = GridGraph.from_repository(repo, level="connectivity_node")

    layout = dl_layout(repo, graph, "Arendal Substation")

    assert layout.bars
    assert all(orientation in ("h", "v") for orientation, _ in layout.bars.values())
