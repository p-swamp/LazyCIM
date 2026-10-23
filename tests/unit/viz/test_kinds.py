"""Kinds of drawing: viz.draw(kind=...), the registry, and the thin wrappers."""

from __future__ import annotations

import pytest

from lazycim import F, L
from lazycim.viz import draw, draw_sld, draw_topology, register_kind, unregister_kind
from lazycim.viz.kinds import DrawingKind, get_kind, kinds
from lazycim.viz.scene import Scene

# ======================================================
# The registry
# ======================================================


def test_the_built_in_kinds_are_topology_and_sld():
    assert {"topology", "sld"} <= set(kinds())


def test_kinds_are_listed_in_name_order():
    assert kinds() == sorted(kinds())


def test_an_unknown_kind_names_the_known_ones():
    with pytest.raises(ValueError, match=r"'hologram'.*sld.*topology"):
        get_kind("hologram")


def test_each_kind_carries_its_own_defaults():
    assert get_kind("topology").labels == "stations"
    assert get_kind("sld").labels == "nodes"
    assert get_kind("sld").snap_to_grid is True
    assert get_kind("topology").snap_to_grid is False


@pytest.fixture
def scratch_kind():
    """Register a throwaway kind and remove it afterwards."""
    calls: list[dict] = []

    @register_kind("scratch", labels="none")
    def build_scratch(graph, layout, **options) -> Scene:
        calls.append({"graph": graph, "layout": layout, **options})
        return Scene(10.0, 10.0, options["style"])

    yield calls
    unregister_kind("scratch")


def test_a_registered_kind_is_drawn_by_draw(small_grid, scratch_kind):
    figure = draw(small_grid, kind="scratch")

    assert figure.scene.width == 10.0
    assert scratch_kind[0]["graph"] is figure.graph
    assert scratch_kind[0]["labels"] == "none"  # the kind's own default


def test_a_registered_kind_is_a_plain_drawing_kind(scratch_kind):
    kind = get_kind("scratch")

    assert isinstance(kind, DrawingKind)
    assert kind.name == "scratch"


def test_a_kind_cannot_be_registered_twice(scratch_kind):
    with pytest.raises(ValueError, match="scratch"):
        register_kind("scratch")(lambda graph, layout, **options: None)


def _sketch_cell():
    """What running a notebook cell gives each time: a new function, one name."""

    def build_sketch(graph, layout, **options):
        return Scene(20.0, 20.0, options["style"])

    return build_sketch


def test_running_the_cell_that_registers_a_kind_again_is_fine(small_grid):
    first, again = _sketch_cell(), _sketch_cell()
    try:
        register_kind("sketch", labels="none")(first)
        register_kind("sketch", labels="nodes")(again)

        assert get_kind("sketch").build is again
        assert get_kind("sketch").labels == "nodes"
    finally:
        unregister_kind("sketch")


def test_replace_puts_another_builder_under_a_taken_name(scratch_kind):
    def other(graph, layout, **options):
        return Scene(30.0, 30.0, options["style"])

    register_kind("scratch", replace=True)(other)

    assert get_kind("scratch").build is other


def test_a_kind_can_be_unregistered():
    register_kind("brief")(_sketch_cell())

    unregister_kind("brief")

    assert "brief" not in kinds()


def test_unregistering_an_unknown_kind_names_the_known_ones():
    with pytest.raises(ValueError, match="topology"):
        unregister_kind("nothing")


@pytest.mark.parametrize("name", ["topology", "sld"])
def test_the_built_in_kinds_stay(name):
    with pytest.raises(ValueError, match="built in"):
        unregister_kind(name)


# ======================================================
# draw and its wrappers
# ======================================================


def test_draw_defaults_to_a_topology(small_grid):
    assert draw(small_grid).scene.of_kind("node")
    assert not draw(small_grid).scene.of_kind("bar")


def test_draw_with_kind_sld_draws_bars(small_grid):
    assert draw(small_grid, kind="sld").scene.of_kind("bar")


def test_the_wrappers_are_draw_with_a_kind(small_grid):
    def dump(figure):
        return [(type(p).__name__, p.kind, p.id) for p in figure.scene.primitives]

    assert dump(draw_topology(small_grid)) == dump(draw(small_grid))
    assert dump(draw_sld(small_grid)) == dump(draw(small_grid, kind="sld"))


def test_an_sld_refuses_to_draw_switches(small_grid):
    with pytest.raises(ValueError, match="switches"):
        draw(small_grid, kind="sld", switches=True)


def test_auto_draws_an_sld_at_the_finest_level_it_can_draw(mini_repository):
    """The mini grid has buses: an SLD of it is one bar per bus."""
    assert draw(mini_repository, kind="sld").graph.level == "bus"
    assert draw(mini_repository).graph.level == "bus"


def test_an_sld_of_a_model_without_buses_is_drawn_by_substation(mini_repository):
    from lazycim.viz.extract import _resolve_level

    assert _resolve_level(mini_repository, "auto", ("substation",)) == "substation"


def test_a_model_with_nothing_an_sld_can_draw_is_told_so_plainly():
    """The toy model has connectivity nodes only: its substations hold none of them."""
    from lazycim.demo import load_toy

    toy = load_toy()

    with pytest.raises(ValueError, match="substation level") as raised:
        draw(toy, kind="sld")
    assert "selection" not in str(raised.value)
    assert draw(toy).graph.level == "node"  # a topology still draws the finest


def test_a_level_the_kind_cannot_draw_says_which_it_can(mini_repository):
    with pytest.raises(ValueError, match=r"'bus' or 'substation'"):
        draw(mini_repository, kind="sld", level="node")


def test_a_kind_says_which_levels_it_draws():
    assert get_kind("sld").levels == ("bus", "substation")
    assert get_kind("topology").levels is None


# ======================================================
# What to draw: one select= argument
# ======================================================


def test_select_takes_a_query(mini_repository):
    lines = mini_repository.query(L.ACLineSegments).where(F.name == "Line 12")

    figure = draw(mini_repository, select=lines)

    assert set(figure.graph.nodes) == {"TN1", "TN2"}


def test_select_takes_mrids_and_joins_them(mini_repository):
    figure = draw(mini_repository, select=["TN1", "TN3"])

    assert {"TN1", "TN3"} <= set(figure.graph.nodes)


def test_select_takes_a_single_mrid(mini_repository):
    figure = draw(mini_repository, select="L12")

    assert set(figure.graph.nodes) == {"TN1", "TN2"}


def test_the_query_shortcut_takes_any_registered_kind(mini_repository, scratch_kind):
    figure = mini_repository.query(L.ACLineSegments).draw(kind="scratch")

    assert figure.scene.width == 10.0


def test_the_query_shortcut_names_the_known_kinds(mini_repository):
    with pytest.raises(ValueError, match=r"sld.*topology"):
        mini_repository.query(L.ACLineSegments).draw("hologram")


@pytest.fixture
def switching_kind():
    """A kind that draws switches unless told not to."""
    from lazycim.viz.topology import build_topology_scene

    register_kind("switching", switches=True)(build_topology_scene)
    yield
    unregister_kind("switching")


def test_a_kind_decides_whether_switches_are_drawn_by_default(
    small_grid, switching_kind
):
    assert "BF" in draw(small_grid, kind="switching").graph.branches
    assert "BF" not in draw(small_grid).graph.branches


def test_a_bad_option_is_reported_by_draw_itself(small_grid):
    with pytest.raises(ValueError, match="labels"):
        draw(small_grid, labels="everything")
