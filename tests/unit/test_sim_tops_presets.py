"""The ``defaults`` of the TOPS exporter: presets, layers and the typical ``T_r``."""

import pytest
from rdflib import URIRef

from lazycim.sim import SimExportError, get_exporter

from ..fixtures.sim_grid import CIM, tiny_grid

#: The columns of a TOPS ``GEN`` after its operating point.
COLUMNS = (
    "H",
    "D",
    "X_d",
    "X_q",
    "X_d_t",
    "X_q_t",
    "X_d_st",
    "X_q_st",
    "T_d0_t",
    "T_q0_t",
    "T_d0_st",
    "T_q0_st",
)
KUNDUR = {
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
WITHOUT_DT = ("GovSteam0", {k: v for k, v in STEAM0[1].items() if k != "dt"})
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


def _machine(sim):
    """The dynamics of the one machine, as ``{column: value}``."""
    header, row = sim.model["generators"]["GEN"]
    return dict(zip(header, row, strict=True))


def _dynamics(sim):
    machine = _machine(sim)
    return {column: machine[column] for column in COLUMNS}


def _build(*, grid=None, **options):
    return get_exporter("tops", tiny_grid(**(grid or {})), **options).build()


def test_a_preset_gives_a_machine_with_no_dynamics_its_typical_set():
    sim = _build(grid={"with_dynamics": False}, defaults="kundur")

    assert _dynamics(sim) == KUNDUR


def test_a_machine_takes_the_set_of_the_ieee39_machine_nearest_in_rated_power():
    # 500 MVA is as near 300 as 700, and the 300 MVA machine is listed first.
    sim = _build(grid={"with_dynamics": False}, defaults="ieee39")

    machine = _dynamics(sim)
    assert machine["H"] == 4.333
    assert machine["X_d"] == 2.01


def test_the_graph_wins_over_a_preset():
    sim = _build(defaults="kundur")

    assert _machine(sim)["H"] == 4.5


def test_a_preset_fills_what_the_graph_lacks():
    repo = tiny_grid()
    repo.db.graph.remove(
        (
            URIRef("http://grid/DYN-G1"),
            URIRef(f"{CIM}SynchronousMachineTimeConstantReactance.xDirectSync"),
            None,
        )
    )

    sim = get_exporter("tops", repo, defaults="kundur").build()

    machine = _machine(sim)
    assert machine["X_d"] == 1.8  # the preset's
    assert machine["H"] == 4.5  # the graph's


def test_a_dict_over_a_preset_overrides_it():
    sim = _build(
        grid={"with_dynamics": False}, defaults=["kundur", {"H": 5.0, "X_d": 2.0}]
    )

    assert _dynamics(sim) == {**KUNDUR, "H": 5.0, "X_d": 2.0}


def test_a_function_over_a_preset_overrides_it():
    sim = _build(
        grid={"with_dynamics": False},
        defaults=["kundur", lambda name: {"H": float(len(name))}],
    )

    assert _dynamics(sim) == {**KUNDUR, "H": 2.0}


def test_a_preset_over_a_dict_overrides_it_in_turn():
    sim = _build(grid={"with_dynamics": False}, defaults=[{"H": 5.0}, "kundur"])

    assert _machine(sim)["H"] == 6.5


def test_a_dict_or_a_function_alone_works_as_before():
    by_dict = _build(grid={"with_dynamics": False}, defaults=KUNDUR)
    by_function = _build(grid={"with_dynamics": False}, defaults=lambda name: KUNDUR)

    assert _dynamics(by_dict) == _dynamics(by_function) == KUNDUR


def test_an_unknown_preset_is_an_error_that_lists_the_known_ones():
    with pytest.raises(
        ValueError,
        match=r"^defaults names no preset 'nordic', which are \('kundur', 'ieee39'\)$",
    ):
        _build(defaults="nordic")


@pytest.mark.parametrize("value", [5, [1.5], ["kundur", 7]])
def test_defaults_must_be_a_name_a_dict_a_function_or_a_list_of_them(value):
    with pytest.raises(
        ValueError,
        match=r"^defaults must be a preset name, a dict, a function or a list of them$",
    ):
        _build(defaults=value)


def test_a_preset_fills_the_parameter_a_graph_controller_lacks():
    sim = _build(grid={"governor": WITHOUT_DT}, defaults="kundur")

    assert sim.model["gov"]["TGOV1"][1][-1] == 0.02  # D_t of K2A's TGOV1


def test_the_graph_wins_over_a_preset_for_a_controller():
    sim = _build(grid={"governor": STEAM0}, defaults="kundur")

    assert sim.model["gov"]["TGOV1"][1][-1] == 0.1  # dt of the graph


def test_a_dict_over_a_preset_overrides_the_parameters_of_a_controller_by_column():
    sim = _build(
        grid={"governor": WITHOUT_DT},
        defaults=["kundur", {"TGOV1": {"D_t": 0.5}}],
    )

    header, row = sim.model["gov"]["TGOV1"]
    values = dict(zip(header, row, strict=True))
    assert values["D_t"] == 0.5  # the dict's
    assert values["R"] == 0.05  # the graph's, which is also the preset's


def test_an_ieeet1_has_a_typical_transducer_time_that_nothing_else_gives_it():
    sim = _build(grid={"exciter": DC1A})

    header, row = sim.model["avr"]["IEEET1"]
    assert dict(zip(header, row, strict=True))["T_r"] == 0.02


def test_the_defaults_win_over_the_typical_transducer_time():
    sim = _build(grid={"exciter": DC1A}, defaults={"IEEET1": {"T_r": 0.05}})

    header, row = sim.model["avr"]["IEEET1"]
    assert dict(zip(header, row, strict=True))["T_r"] == 0.05


def test_a_machine_with_no_dynamics_and_no_defaults_is_still_an_error():
    with pytest.raises(SimExportError):
        _build(grid={"with_dynamics": False})
