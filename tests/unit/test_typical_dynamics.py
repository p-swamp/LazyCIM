"""Typical machine and controller data, copied from the models TOPS ships."""

import subprocess
import sys

import pytest

from lazycim._typical_dynamics import PRESETS
from lazycim.sim.controllers import SPECS
from lazycim.sim.tops import _DYNAMICS

SEXS = {"K": 100, "T_a": 2.0, "T_b": 10.0, "T_e": 0.5, "E_min": -3, "E_max": 3}
STAB1 = {
    "K": 50,
    "T": 10.0,
    "T_1": 0.5,
    "T_2": 0.5,
    "T_3": 0.05,
    "T_4": 0.05,
    "H_lim": 0.03,
}


def test_there_is_a_preset_for_each_model_tops_ships_with_controllers():
    assert set(PRESETS) == {"kundur", "ieee39"}


def test_a_machine_is_given_every_column_the_exporter_writes():
    for preset in PRESETS.values():
        assert set(preset.machine(900.0)) == set(_DYNAMICS)


def test_kundurs_machine_is_the_same_whatever_its_rating():
    k2a = {
        "H": 6.5,
        "D": 0,
        "X_d": 1.8,
        "X_q": 1.7,
        "X_d_t": 0.3,
        "X_q_t": 0.55,
        "X_d_st": 0.25,
        "X_q_st": 0.25,
        "T_d0_t": 8.0,
        "T_q0_t": 0.4,
        "T_d0_st": 0.03,
        "T_q0_st": 0.05,
    }

    assert PRESETS["kundur"].machine(100.0) == k2a
    assert PRESETS["kundur"].machine(900.0) == k2a
    assert PRESETS["kundur"].machine(2000.0) == k2a


@pytest.mark.parametrize(
    ("rated_s", "inertia"),
    [
        (310.0, 4.333),  # G5, the only 300 MVA machine
        (690.0, 4.329),  # nearest 700 MVA, and G2 is the first of three listed
        (790.0, 4.475),  # nearest 800 MVA, and G3 is the first of three listed
        (990.0, 3.45),  # nearest 1000 MVA, and G9 is the first of two listed
        (5000.0, 3.45),  # 4000 from 1000 and 5000 from 10000
        (12000.0, 5.0),  # only the equivalent of the rest of the system is near
    ],
)
def test_an_ieee39_machine_takes_the_set_of_the_nearest_rated_power(rated_s, inertia):
    assert PRESETS["ieee39"].machine(rated_s)["H"] == inertia


def test_an_ieee39_machine_takes_all_the_columns_of_the_set_it_matches():
    assert PRESETS["ieee39"].machine(1000.0) == {
        "H": 3.45,
        "D": 0,
        "X_d": 2.106,
        "X_q": 2.05,
        "X_d_t": 0.57,
        "X_q_t": 0.587,
        "X_d_st": 0.45,
        "X_q_st": 0.45,
        "T_d0_t": 4.79,
        "T_q0_t": 1.96,
        "T_d0_st": 0.05,
        "T_q0_st": 0.035,
    }


def test_the_controllers_are_the_ones_of_the_models_they_come_from():
    k2a, ieee39 = PRESETS["kundur"].controllers, PRESETS["ieee39"].controllers

    assert k2a["TGOV1"] == {
        "R": 0.05,
        "D_t": 0.02,
        "V_min": 0,
        "V_max": 1,
        "T_1": 0.1,
        "T_2": 0.09,
        "T_3": 0.2,
    }
    assert ieee39["TGOV1"] == {
        "R": 0.05,
        "D_t": 0,
        "V_min": 0,
        "V_max": 1,
        "T_1": 0.2,
        "T_2": 1,
        "T_3": 2,
    }
    for controllers in (k2a, ieee39):
        assert controllers["SEXS"] == SEXS
        assert controllers["STAB1"] == STAB1


def test_every_controller_has_the_columns_its_tops_model_is_written_with():
    columns = {spec.model: set(spec.columns) for spec in SPECS.values()}

    for preset in PRESETS.values():
        for model, values in preset.controllers.items():
            assert set(values) == columns[model]


def test_the_data_needs_no_simulator():
    """The exporter stays free of TOPS, so reading its models costs nothing."""
    code = "import sys, lazycim._typical_dynamics; assert 'tops' not in sys.modules"

    subprocess.run([sys.executable, "-I", "-c", code], check=True)
