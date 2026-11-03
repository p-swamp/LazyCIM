"""``add_controllers``: a governor and an exciter for machines the graph gives none."""

import pytest

from lazycim.sim import get_exporter

from ..fixtures.sim_grid import tiny_grid

STEAM0 = (
    "GovSteam0",
    {
        "r": 0.05,
        "t1": 0.5,
        "t2": 2.0,
        "t3": 7.0,
        "vmax": 1.0,
        "vmin": 0.0,
        "dt": 0.1,
        "mwbase": 500.0,
    },
)
DC1A = (
    "ExcIEEEDC1A",
    {
        "ka": 200.0,
        "ta": 0.04,
        "vrmax": 5.0,
        "vrmin": -5.0,
        "ke": 1.0,
        "te": 0.7,
        "kf": 0.03,
        "tf": 1.0,
        "tb": 0.0,
        "tc": 0.0,
    },
)


def _build(*, grid=None, **options):
    options.setdefault("defaults", "kundur")
    return get_exporter("tops", tiny_grid(**(grid or {})), **options).build()


def _rows(table):
    header, *rows = table
    return [dict(zip(header, row, strict=True)) for row in rows]


def test_no_controller_is_added_unless_asked_for():
    sim = _build()

    assert "gov" not in sim.model
    assert "avr" not in sim.model
    assert sim.ids["added"] == {}


def test_a_machine_with_no_controllers_gets_a_governor_and_an_exciter():
    sim = _build(add_controllers=True)

    assert _rows(sim.model["gov"]["TGOV1"]) == [
        {
            "name": "G1",
            "gen": "G1",
            "R": 0.05,
            "T_1": 0.1,
            "V_min": 0,
            "V_max": 1,
            "T_2": 0.09,
            "T_3": 0.2,
            "D_t": 0.02,
        }
    ]
    assert _rows(sim.model["avr"]["SEXS"]) == [
        {
            "name": "G1",
            "gen": "G1",
            "K": 100,
            "T_a": 2.0,
            "T_b": 10.0,
            "T_e": 0.5,
            "E_min": -3,
            "E_max": 3,
        }
    ]
    assert "pss" not in sim.model


def test_an_added_controller_points_at_its_machine_and_is_listed_as_added():
    sim = _build(add_controllers=True)

    assert sim.ids["gov"] == {"G1": "G1"}
    assert sim.ids["avr"] == {"G1": "G1"}
    assert sim.ids["added"] == {"gov/G1": "G1", "avr/G1": "G1"}


def test_a_machine_with_a_governor_of_the_graph_gets_only_an_exciter():
    sim = _build(grid={"governor": STEAM0}, add_controllers=True)

    assert sim.ids["gov"] == {"G1": "GOV-G1"}
    assert sim.ids["avr"] == {"G1": "G1"}
    assert sim.ids["added"] == {"avr/G1": "G1"}
    assert [row["D_t"] for row in _rows(sim.model["gov"]["TGOV1"])] == [0.1]


def test_a_machine_with_an_exciter_of_the_graph_gets_only_a_governor():
    sim = _build(grid={"exciter": DC1A}, add_controllers=True)

    assert sim.ids["avr"] == {"G1": "EXC-G1"}
    assert sim.ids["added"] == {"gov/G1": "G1"}
    assert list(sim.model["avr"]) == ["IEEET1"]


def test_a_machine_with_both_controllers_of_the_graph_gets_nothing():
    sim = _build(grid={"governor": STEAM0, "exciter": DC1A}, add_controllers=True)

    assert sim.ids["added"] == {}
    assert sim.ids["gov"] == {"G1": "GOV-G1"}


def test_the_controllers_come_from_the_preset_that_was_chosen():
    kundur = _build(add_controllers=True, defaults="kundur")
    ieee39 = _build(add_controllers=True, defaults="ieee39")

    (k,), (i,) = (
        _rows(kundur.model["gov"]["TGOV1"]),
        _rows(ieee39.model["gov"]["TGOV1"]),
    )
    assert (k["T_1"], k["T_2"], k["D_t"]) == (0.1, 0.09, 0.02)
    assert (i["T_1"], i["T_2"], i["D_t"]) == (0.2, 1, 0)


def test_a_layer_over_the_preset_changes_what_is_added():
    sim = _build(add_controllers=True, defaults=["kundur", {"TGOV1": {"R": 0.04}}])

    assert [row["R"] for row in _rows(sim.model["gov"]["TGOV1"])] == [0.04]


def test_a_machine_that_is_de_energised_gets_no_controller():
    sim = _build(grid={"line_connected": False}, slack_bus="C", add_controllers=True)

    assert sim.ids["generators"] == {}
    assert "gov" not in sim.model
    assert sim.ids.get("gov", {}) == {}
    assert sim.ids["added"] == {}


@pytest.mark.parametrize("defaults", [None, {"H": 5.0}, lambda name: {}])
def test_added_controllers_need_a_preset_to_take_their_parameters_from(defaults):
    with pytest.raises(
        ValueError, match=r"^add_controllers needs a preset in defaults$"
    ):
        _build(add_controllers=True, defaults=defaults)


def test_added_controllers_need_controllers_to_be_exported():
    with pytest.raises(
        ValueError, match=r"^add_controllers needs controllers to be exported$"
    ):
        _build(add_controllers=True, controllers=False)
