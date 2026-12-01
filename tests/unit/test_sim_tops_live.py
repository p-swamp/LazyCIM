"""Applying what a refresh changed to a running TOPS system, with a fake ``ps``.

The fake holds what ``lazycim.sim.tops_live`` reads and calls on a TOPS
``PowerSystemModel``: ``dyn_mdls_dict``, ``x0``, ``v0`` and ``apply_event``.
The real one is exercised in ``tests/integration/test_sim_tops_live.py``.
"""

import numpy as np
import pytest

from lazycim.sim import RowChange, SimDelta, SimModel
from lazycim.sim.tops_live import Baseline, apply


class FakeModel:
    """A TOPS model with the inputs a machine's controllers expose."""

    def __init__(self, names, **par):
        self.par = {"name": np.array(names), **{k: np.array(v) for k, v in par.items()}}
        self._input_values = {}
        self.set_calls = []

    def set_input(self, name, value, idx=None):
        self.set_calls.append((name, value, idx))
        if idx is None:
            self._input_values[name] = value
        else:
            self._input_values[name][idx] = value

    def bias(self, x, v):
        return self._input_values["bias"]

    def P_m(self, x, v):
        return self._input_values["P_m"]

    def P_nom(self, x, v):
        return self.par["S_n"]


class FakePs:
    def __init__(self, **categories):
        self.dyn_mdls_dict = categories
        self.x0, self.v0 = np.zeros(1), np.ones(1)
        self.events = []

    def apply_event(self, category, model, unit, action, **kwargs):
        self.events.append((category, model, unit, action, kwargs))


def machines(*, governor=None, exciter=True, p_m=0.5):
    """A fake system of two machines, G1 with the given governor and G2 with none."""
    gen = FakeModel(["G1", "G2"], S_n=[200.0, 100.0])
    gen._input_values["P_m"] = np.array([p_m, 0.4])
    categories = {"gen": {"GEN": gen}}
    if exciter:
        avr = FakeModel(["G1"])
        avr._input_values["bias"] = np.array([0.25])
        categories["avr"] = {"SEXS": avr}
    if governor:
        model, par = governor
        gov = FakeModel(["G1"], **par)
        gov._input_values["bias"] = np.array([0.5])
        categories["gov"] = {model: gov}
    return FakePs(**categories)


def sim_of(*, gov=None, avr=True):
    ids = {
        "generators": {"G1": "m1", "G2": "m2"},
        "gov": {"G1": "g1"} if gov else {},
        "avr": {"G1": "a1"} if avr else {},
    }
    model = {
        "generators": {
            "GEN": [
                ["name", "bus", "S_n", "V_n", "P", "V"],
                ["G1", "B1", 200.0, 20.0, 100.0, 1.0],
                ["G2", "B2", 100.0, 20.0, 40.0, 1.0],
            ]
        }
    }
    if gov:
        model["gov"] = {gov: [["name", "gen"], ["G1", "G1"]]}
    if avr:
        model["avr"] = {"SEXS": [["name", "gen"], ["G1", "G1"]]}
    return SimModel(model, ids)


def delta_of(*changes, **kwargs):
    return SimDelta(changes=list(changes), **kwargs)


def change(component, name, column, old, new):
    return RowChange(component, name, name, column, old, new)


# ======================================================
# Branches, switches and loads: events
# ======================================================


@pytest.mark.parametrize(
    ("component", "category", "model", "kind"),
    [
        ("lines", "lines", "Line", "line"),
        ("transformers", "trafos", "Trafo", "transformer"),
    ],
)
@pytest.mark.parametrize(
    ("now", "action", "said"),
    [(False, "disconnect", "disconnected"), (True, "connect", "connected")],
)
def test_a_branch_is_connected_or_disconnected_as_an_event(
    component, category, model, kind, now, action, said
):
    ps = machines()
    delta = delta_of(change(component, "X1", "connected", not now, now))

    messages = apply(ps, delta, Baseline.capture(ps, sim_of()))

    assert ps.events == [(category, model, "X1", action, {})]
    assert messages == [f"{kind} X1 {said}"]


@pytest.mark.parametrize(
    ("closed", "action", "said"), [(False, "open", "opened"), (True, "close", "closed")]
)
def test_a_switch_is_opened_or_closed_as_an_event(closed, action, said):
    ps = machines()
    delta = delta_of(change("switches/Switch", "B1", "closed", not closed, closed))

    messages = apply(ps, delta, Baseline.capture(ps, sim_of()))

    assert ps.events == [("switches", "Switch", "B1", action, {})]
    assert messages == [f"switch B1 {said}"]


def test_a_load_that_draws_other_power_is_set_to_it():
    ps = machines()
    delta = delta_of(
        change("loads", "LD1", "P", 50.0, 60.0), change("loads", "LD1", "Q", 5.0, 7.0)
    )

    messages = apply(ps, delta, Baseline.capture(ps, sim_of()))

    assert ps.events == [
        ("loads", "Load", "LD1", "set_power", {"P": 60.0}),
        ("loads", "Load", "LD1", "set_power", {"Q": 7.0}),
    ]
    assert messages == ["load LD1: P set to 60", "load LD1: Q set to 7"]


# ======================================================
# What no event covers
# ======================================================


def test_a_value_with_no_live_counterpart_is_reported_and_left_alone():
    ps = machines()
    delta = delta_of(change("lines", "L1", "X", 0.1, 0.2))

    messages = apply(ps, delta, Baseline.capture(ps, sim_of()))

    assert ps.events == []
    assert messages == ["lines L1: X 0.1 -> 0.2 is not followed live"]


def test_a_model_that_has_to_be_built_again_is_not_applied():
    ps = machines()
    delta = delta_of(
        change("loads", "LD1", "P", 50.0, 60.0),
        rebuilt=True,
        reason="rows were added or removed",
    )

    messages = apply(ps, delta, Baseline.capture(ps, sim_of()))

    assert ps.events == []
    assert messages == [
        "not applied: the model has to be built again (rows were added or removed)"
    ]


def test_nothing_changed_is_nothing_done():
    ps = machines()

    assert apply(ps, SimDelta(), Baseline.capture(ps, sim_of())) == []
    assert ps.events == []


# ======================================================
# A machine's set-points
# ======================================================

TGOV1 = ("TGOV1", {"R": [0.05]})
HYGOV = ("HYGOV", {"R": [0.04], "A_t": [2.0]})
IEESGO = ("IEESGO", {"P_N": [100.0]})
IEESGO_FREE = ("IEESGO", {"P_N": [0.0]})


def test_the_voltage_of_a_machine_moves_the_bias_of_its_exciter():
    ps = machines()
    baseline = Baseline.capture(ps, sim_of())

    messages = apply(
        ps, delta_of(change("generators/GEN", "G1", "V", 1.0, 1.03)), baseline
    )

    avr = ps.dyn_mdls_dict["avr"]["SEXS"]
    assert avr.set_calls == [("bias", pytest.approx(0.28), 0)]
    assert messages == ["machine G1: V set to 1.03"]


def test_the_voltage_is_taken_from_the_baseline_not_from_the_last_change():
    """Two changes in a row end where the second says, however the first went."""
    ps = machines()
    baseline = Baseline.capture(ps, sim_of())
    avr = ps.dyn_mdls_dict["avr"]["SEXS"]

    apply(ps, delta_of(change("generators/GEN", "G1", "V", 1.0, 1.03)), baseline)
    apply(ps, delta_of(change("generators/GEN", "G1", "V", 1.03, 1.0)), baseline)

    assert avr.bias(None, None)[0] == pytest.approx(0.25)


def test_a_machine_without_an_exciter_cannot_follow_its_voltage():
    ps = machines(exciter=False)
    baseline = Baseline.capture(ps, sim_of(avr=False))

    messages = apply(
        ps, delta_of(change("generators/GEN", "G1", "V", 1.0, 1.03)), baseline
    )

    assert messages == ["machine G1: V is not followed live, it has no exciter"]


@pytest.mark.parametrize(
    ("governor", "gain"),
    [
        (TGOV1, 0.05),  # P_m = (bias - speed) / R
        (HYGOV, 0.04 / 2.0),  # P_m = A_t (c - q_nl), c = (bias - speed) / R
        (IEESGO, 200.0 / 100.0),  # the chain has unit gain, scaled by P_N / P_n_gen
        (IEESGO_FREE, 1.0),  # P_N = 0 leaves it unscaled
    ],
)
def test_the_power_of_a_machine_moves_the_bias_of_its_governor(governor, gain):
    ps = machines(governor=governor)
    baseline = Baseline.capture(ps, sim_of(gov=governor[0]))

    # 20 MW more, on a machine of 200 MVA
    messages = apply(
        ps, delta_of(change("generators/GEN", "G1", "P", 100.0, 120.0)), baseline
    )

    gov = ps.dyn_mdls_dict["gov"][governor[0]]
    assert gov.set_calls == [("bias", pytest.approx(0.5 + gain * 0.1), 0)]
    assert messages == ["machine G1: P set to 120"]


def test_a_machine_without_a_governor_has_its_mechanical_power_set():
    ps = machines()
    baseline = Baseline.capture(ps, sim_of())

    # 10 MW more, on a machine of 100 MVA
    apply(ps, delta_of(change("generators/GEN", "G2", "P", 40.0, 50.0)), baseline)

    gen = ps.dyn_mdls_dict["gen"]["GEN"]
    assert gen.set_calls == [("P_m", pytest.approx(0.5), 1)]


def test_the_power_is_taken_from_the_baseline_not_from_the_last_change():
    ps = machines()
    baseline = Baseline.capture(ps, sim_of())
    gen = ps.dyn_mdls_dict["gen"]["GEN"]

    apply(ps, delta_of(change("generators/GEN", "G2", "P", 40.0, 50.0)), baseline)
    apply(ps, delta_of(change("generators/GEN", "G2", "P", 50.0, 40.0)), baseline)

    assert gen.P_m(None, None)[1] == pytest.approx(0.4)


def test_a_governor_the_exporter_cannot_translate_is_reported():
    ps = machines(governor=("GOVX", {}))
    baseline = Baseline.capture(ps, sim_of(gov="GOVX"))

    messages = apply(
        ps, delta_of(change("generators/GEN", "G1", "P", 100.0, 120.0)), baseline
    )

    assert messages == [
        "machine G1: P is not followed live, its governor GOVX has no set-point"
    ]
    assert ps.dyn_mdls_dict["gov"]["GOVX"].set_calls == []


def test_a_row_the_simulation_does_not_hold_is_reported():
    ps = machines()
    baseline = Baseline.capture(ps, sim_of())

    messages = apply(
        ps, delta_of(change("generators/GEN", "G9", "P", 1.0, 2.0)), baseline
    )

    assert messages == ["generators/GEN G9 is not in the simulation"]


def test_the_baseline_is_what_the_system_was_built_with():
    ps = machines(governor=TGOV1)

    baseline = Baseline.capture(ps, sim_of(gov="TGOV1"))

    g1 = baseline.machines["G1"]
    assert (g1.p, g1.v, g1.p_nom) == (100.0, 1.0, 200.0)
    assert g1.avr.bias == 0.25
    assert (g1.gov.model, g1.gov.bias, g1.gov.gain) == ("TGOV1", 0.5, 0.05)
    assert baseline.machines["G2"].gov is None
    assert baseline.machines["G2"].avr is None
    assert baseline.machines["G2"].p_m == 0.4


# ======================================================
# A converter's set-points
# ======================================================


def converters():
    """A fake system of two converters, PV0 and PV1, and the machines."""
    vsc = FakeModel(["PV0", "PV1"])
    vsc._input_values["P_setp"] = np.array([10.0, 40.0])
    vsc._input_values["Q_setp"] = np.array([0.0, 5.0])
    ps = machines()
    ps.dyn_mdls_dict["vsc"] = {"VSC": vsc}
    return ps


@pytest.mark.parametrize(("column", "old"), [("P_setp", 40.0), ("Q_setp", 5.0)])
def test_a_converter_setpoint_is_set_on_its_vsc(column, old):
    ps = converters()
    baseline = Baseline.capture(ps, sim_of())

    messages = apply(
        ps, delta_of(change("vsc/VSC", "PV1", column, old, 20.5)), baseline
    )

    assert ps.dyn_mdls_dict["vsc"]["VSC"].set_calls == [(column, 20.5, 1)]
    assert messages == [f"converter PV1: {column} set to 20.5"]


def test_a_converter_the_simulation_does_not_hold_is_reported():
    ps = converters()
    baseline = Baseline.capture(ps, sim_of())

    messages = apply(
        ps, delta_of(change("vsc/VSC", "PV9", "P_setp", 1.0, 2.0)), baseline
    )

    assert messages == ["vsc/VSC PV9 is not in the simulation"]
    assert ps.dyn_mdls_dict["vsc"]["VSC"].set_calls == []


def test_a_system_with_no_converter_reports_the_setpoint_as_not_held():
    ps = machines()
    baseline = Baseline.capture(ps, sim_of())

    messages = apply(
        ps, delta_of(change("vsc/VSC", "PV1", "P_setp", 40.0, 20.0)), baseline
    )

    assert messages == ["vsc/VSC PV1 is not in the simulation"]


def test_a_converter_parameter_that_is_not_a_setpoint_is_not_followed():
    ps = converters()
    baseline = Baseline.capture(ps, sim_of())

    messages = apply(
        ps, delta_of(change("vsc/VSC", "PV1", "T_pll", 0.1, 0.2)), baseline
    )

    assert messages == ["vsc/VSC PV1: T_pll 0.1 -> 0.2 is not followed live"]
    assert ps.dyn_mdls_dict["vsc"]["VSC"].set_calls == []
