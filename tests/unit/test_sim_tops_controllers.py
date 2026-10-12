"""Governors, AVRs and PSSs of the CIM Dynamics profile, as TOPS controllers."""

import pytest

from lazycim.sim import SimExportError, get_exporter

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
HYDRO1 = (
    "GovHydro1",
    {
        "rperm": 0.05,
        "rtemp": 0.3,
        "tr": 5.0,
        "tf": 0.05,
        "tg": 0.5,
        "tw": 1.0,
        "at": 1.2,
        "qnl": 0.1,
        "gmin": 0.0,
        "gmax": 1.0,
        "dturb": 0.5,
        "velm": 0.2,
        "hdam": 1.0,
        "mwbase": 500.0,
    },
)
SGO = (
    "GovSteamSGO",
    {
        "t1": 0.1,
        "t2": 0.2,
        "t3": 0.3,
        "t4": 0.4,
        "t5": 0.5,
        "t6": 0.6,
        "k1": 20.0,
        "k2": 0.3,
        "k3": 0.4,
        "pmin": 0.0,
        "pmax": 1.0,
        "mwbase": 500.0,
    },
)
SEXS = (
    "ExcSEXS",
    {
        "tatb": 0.1,
        "tb": 10.0,
        "k": 100.0,
        "te": 0.1,
        "emin": -5.0,
        "emax": 5.0,
        "kc": 0.0,
        "tc": 0.0,
    },
)
SCRX = (
    "ExcSCRX",
    {
        "tatb": 0.1,
        "tb": 10.0,
        "k": 200.0,
        "te": 0.02,
        "emin": -3.0,
        "emax": 4.0,
        "cswitch": True,
        "rcrfd": 10.0,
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
SPEED = "http://iec.ch/TC57/CIM100#InputSignalKind.rotorAngularFrequencyDeviation"
PSS1A = (
    "PssIEEE1A",
    {
        "ks": 5.0,
        "t1": 0.2,
        "t2": 0.05,
        "t3": 0.3,
        "t4": 0.06,
        "t5": 10.0,
        "t6": 0.0,
        "a1": 0.0,
        "a2": 0.0,
        "vrmax": 0.05,
        "vrmin": -0.05,
        "inputSignalType": SPEED,
    },
)


def _export(**grid_and_options):
    grid = {
        k: grid_and_options.pop(k)
        for k in ("governor", "exciter", "stabilizer")
        if k in grid_and_options
    }
    return get_exporter("tops", tiny_grid(**grid), **grid_and_options).build()


def _problems(**grid_and_options):
    with pytest.raises(SimExportError) as error:
        _export(**grid_and_options)
    return error.value.problems


# ----------------------------------------------------------------------
# Governors
# ----------------------------------------------------------------------


def test_a_steam_governor_is_a_tgov1():
    sim = _export(governor=STEAM0)

    assert sim.model["gov"] == {
        "TGOV1": [
            ["name", "gen", "R", "T_1", "V_min", "V_max", "T_2", "T_3", "D_t"],
            ["G1", "G1", 0.05, 0.5, 0.0, 1.0, 2.0, 7.0, 0.1],
        ]
    }
    assert sim.ids["gov"] == {"G1": "GOV-G1"}


def test_a_hydro_governor_is_a_hygov():
    sim = _export(governor=HYDRO1)

    assert sim.model["gov"] == {
        "HYGOV": [
            [
                "name",
                "gen",
                "R",
                "r",
                "T_r",
                "T_f",
                "T_g",
                "T_w",
                "A_t",
                "q_nl",
                "g_min",
                "g_max",
            ],
            ["G1", "G1", 0.05, 0.3, 5.0, 0.05, 0.5, 1.0, 1.2, 0.1, 0.0, 1.0],
        ]
    }


def test_a_simplified_steam_governor_is_an_ieesgo():
    sim = _export(governor=SGO)

    assert sim.model["gov"] == {
        "IEESGO": [
            [
                "name",
                "gen",
                "T_1",
                "T_2",
                "T_3",
                "T_4",
                "T_5",
                "T_6",
                "K_1",
                "K_2",
                "K_3",
                "P_min",
                "P_max",
                "P_N",
            ],
            ["G1", "G1", 0.1, 0.2, 0.3, 0.4, 0.5, 0.6, 20.0, 0.3, 0.4, 0.0, 1.0, 500.0],
        ]
    }


# ----------------------------------------------------------------------
# AVRs
# ----------------------------------------------------------------------


def test_a_simplified_excitation_system_is_a_sexs_with_the_lead_time_from_the_ratio():
    sim = _export(exciter=SEXS)

    assert sim.model["avr"] == {
        "SEXS": [
            ["name", "gen", "T_a", "T_b", "K", "T_e", "E_min", "E_max"],
            # CIM gives Ta / Tb and Tb; TOPS wants Ta itself.
            ["G1", "G1", 1.0, 10.0, 100.0, 0.1, -5.0, 5.0],
        ]
    }
    assert sim.ids["avr"] == {"G1": "EXC-G1"}


def test_an_scrx_takes_its_power_source_as_a_flag():
    fixed = _export(exciter=SCRX).model["avr"]["SCRX"]
    bus_fed = _export(exciter=("ExcSCRX", {**SCRX[1], "cswitch": False})).model["avr"][
        "SCRX"
    ]

    assert fixed[0] == [
        "name",
        "gen",
        "T_a",
        "T_b",
        "K",
        "T_e",
        "E_min",
        "E_max",
        "C_switch",
    ]
    assert fixed[1] == ["G1", "G1", 1.0, 10.0, 200.0, 0.02, -3.0, 4.0, 1]
    assert bus_fed[1][-1] == 0


DEFAULT_TR = {"IEEET1": {"T_r": 0.02}}


def test_a_dc1a_is_an_ieeet1_with_its_transducer_time_from_the_defaults():
    sim = _export(exciter=DC1A, defaults=DEFAULT_TR)

    assert sim.model["avr"] == {
        "IEEET1": [
            [
                "name",
                "gen",
                "T_r",
                "K_a",
                "T_a",
                "V_rmin",
                "V_rmax",
                "K_e",
                "T_e",
                "K_f",
                "T_f",
            ],
            ["G1", "G1", 0.02, 200.0, 0.04, -5.0, 5.0, 1.0, 0.7, 0.03, 1.0],
        ]
    }


def test_a_dc1a_without_a_transducer_time_is_an_error():
    problems = _problems(exciter=DC1A)

    assert len(problems) == 1
    mrid, why = problems[0]
    assert mrid == "EXC-G1"
    assert "T_r" in why


@pytest.mark.parametrize("dropped", ["tb", "tc"])
def test_a_dc1a_with_a_lead_lag_cannot_be_an_ieeet1(dropped):
    exciter = ("ExcIEEEDC1A", {**DC1A[1], dropped: 2.0})

    problems = _problems(exciter=exciter, defaults=DEFAULT_TR)

    assert [m for m, _ in problems] == ["EXC-G1"]
    assert dropped in problems[0][1]


# ----------------------------------------------------------------------
# PSSs
# ----------------------------------------------------------------------


def _with_pss(**attrs):
    return {
        "exciter": SEXS,
        "stabilizer": ("PssIEEE1A", {**PSS1A[1], **attrs}),
    }


def test_a_pss1a_is_a_stab1_with_the_lead_lags_in_tops_order():
    sim = _export(**_with_pss())

    assert sim.model["pss"] == {
        "STAB1": [
            ["name", "gen", "K", "T", "T_1", "T_2", "T_3", "T_4", "H_lim"],
            # TOPS pairs (T_1, T_3) and (T_2, T_4); CIM pairs (t1, t2) and (t3, t4).
            ["G1", "G1", 5.0, 10.0, 0.2, 0.3, 0.05, 0.06, 0.05],
        ]
    }
    assert sim.ids["pss"] == {"G1": "PSS-G1"}


@pytest.mark.parametrize(
    ("attrs", "named"),
    [
        ({"a1": 0.061}, "a1"),
        ({"a2": 0.002}, "a2"),
        ({"t6": 0.01}, "t6"),
        ({"vrmin": -0.01}, "vrmin"),
        (
            {
                "inputSignalType": "http://iec.ch/TC57/CIM100#InputSignalKind.generatorElectricalPower"
            },
            "inputSignalType",
        ),
    ],
)
def test_a_pss1a_stab1_cannot_represent_is_an_error(attrs, named):
    problems = _problems(**_with_pss(**attrs))

    assert [m for m, _ in problems] == ["PSS-G1"]
    assert named in problems[0][1]


# ----------------------------------------------------------------------
# All of them
# ----------------------------------------------------------------------


def test_a_graph_with_no_controllers_exports_none():
    sim = _export()

    assert not {"gov", "avr", "pss"} & sim.model.keys()
    assert not {"gov", "avr", "pss"} & sim.ids.keys()


def test_controllers_can_be_left_out():
    sim = _export(governor=STEAM0, exciter=SEXS, controllers=False)

    assert not {"gov", "avr", "pss"} & sim.model.keys()


def test_a_controller_class_with_no_tops_model_is_an_error_naming_the_class():
    problems = _problems(governor=("GovCT1", {"mwbase": 500.0}))

    assert problems == [("GOV-G1", "is a GovCT1, which has no TOPS model")]


def test_a_missing_parameter_is_an_error_unless_the_defaults_have_it():
    governor = ("GovSteam0", {k: v for k, v in STEAM0[1].items() if k != "dt"})

    problems = _problems(governor=governor)

    assert [m for m, _ in problems] == ["GOV-G1"]
    assert "D_t" in problems[0][1]
    sim = _export(governor=governor, defaults={"TGOV1": {"D_t": 0.0}})
    assert sim.model["gov"]["TGOV1"][1][-1] == 0.0


def test_the_graph_wins_over_the_defaults_for_a_controller():
    sim = _export(governor=STEAM0, defaults={"TGOV1": {"D_t": 9.9}})

    assert sim.model["gov"]["TGOV1"][1][-1] == 0.1


def test_controller_defaults_can_depend_on_the_machine():
    governor = ("GovSteam0", {k: v for k, v in STEAM0[1].items() if k != "dt"})

    sim = _export(
        governor=governor, defaults=lambda name: {"TGOV1": {"D_t": len(name)}}
    )

    assert sim.model["gov"]["TGOV1"][1][-1] == 2


def test_a_machine_dynamics_default_next_to_controller_defaults_still_works():
    sim = _export(
        governor=STEAM0,
        defaults={"H": 3.0, "TGOV1": {"D_t": 0.5}},
    )

    assert sim.model["gov"]["TGOV1"][1][-1] == 0.1
