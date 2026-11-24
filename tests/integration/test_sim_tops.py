"""Nordic44, exported to TOPS and simulated.

The dynamics are the ones ``load_nordic44(create_dynamic=True)`` takes from the
TOPS Nordic44 model, so this checks the whole chain: graph, exporter, TOPS.
"""

from __future__ import annotations

from copy import deepcopy

import numpy as np
import pytest
from rdflib import Literal, URIRef

from lazycim import CachePolicy, F, L
from lazycim.demo import load_nordic44
from lazycim.sim import get_exporter
from lazycim.sim.topology import out_of_service_branches
from lazycim.sim.tops_live import Baseline, LiveTops, apply

from ..fixtures.sim_grid import CIM, tiny_grid, uri

dps = pytest.importorskip("tops.dynamic")
solvers = pytest.importorskip("tops.solvers")

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def exported():
    repo = load_nordic44(create_dynamic=True)
    return repo, get_exporter("tops", repo, topology="bus_branch").build()


@pytest.fixture
def ps(exported):
    system = dps.PowerSystemModel(model=deepcopy(exported[1].model))
    system.init_dyn_sim()
    return system


def make_solver(ps, t_end):
    """The solver every simulation here steps, from the power flow's solution."""
    return solvers.ModifiedEulerDAE(
        ps.state_derivatives,
        ps.solve_algebraic,
        0,
        ps.x_0.copy(),
        v0=ps.v0.copy(),
        t_end=t_end,
        max_step=5e-3,
    )


def simulate(ps, t_end, trip=None, *, open_switch=None):
    """Run to ``t_end`` seconds, tripping line ``trip`` or opening switch
    ``open_switch`` at 0.5 s; return the speeds of every generator at each step."""
    solver = make_solver(ps, t_end)
    speeds, t, tripped = [], 0.0, False
    while t < t_end:
        if (trip or open_switch) and t > 0.5 and not tripped:
            tripped = True
            if trip:
                ps.apply_event("lines", "Line", trip, "disconnect")
            else:
                ps.apply_event("switches", "Switch", open_switch, "open")
        solver.step()
        t = solver.t
        speeds.append(ps.gen["GEN"].speed(solver.y, solver.v).copy())

    return np.array(speeds)


def test_the_model_has_every_component_of_the_grid(exported):
    model = exported[1].model

    counts = {
        key: len(model[key]) - 1
        for key in ("buses", "lines", "transformers", "loads", "shunts")
    }
    assert counts == {
        "buses": 44,
        "lines": 67,
        "transformers": 12,
        "loads": 48,
        "shunts": 8,
    }
    assert len(model["generators"]["GEN"]) - 1 == 80


def test_the_power_flow_agrees_with_the_voltages_of_the_state_variables(exported, ps):
    """A bus with a machine is held at the machine's target, which the state
    variables met. The other buses come out within 3% of them: the source's
    state variables are not quite the solution of its own network.
    """
    repo, sim = exported
    buses = dict(sim.model["buses"][1:])
    with_machine = {row[1] for row in sim.model["generators"]["GEN"][1:]}
    nodes = repo.query(L.Terminals).to_dataframe(
        node=F.ConnectivityNode.mRID, topological=F.TopologicalNode.mRID
    )
    topological = {r.node: r.topological for r in nodes.itertuples() if r.topological}
    state = repo.query(L.SvVoltages).to_dataframe(
        topological=F.TopologicalNode.mRID, v=F.v
    )
    measured = dict(zip(state["topological"], state["v"], strict=True))

    held, others = [], []
    for index, name in enumerate(ps.buses["name"]):
        expected = measured.get(topological.get(sim.ids["buses"][name]))
        if expected and expected > 1:
            error = abs(abs(ps.v_0[index]) * buses[name] - expected) / expected
            (held if name in with_machine else others).append(error)

    assert len(held) + len(others) == 42
    assert max(held) < 1e-5
    assert max(others) < 0.03


def test_the_initial_state_is_an_equilibrium(ps):
    assert np.abs(ps.state_derivatives(0, ps.x_0, ps.v_0)).max() < 1e-8


def test_the_solver_starts_from_the_power_flow_and_stops_at_its_end_time(ps):
    """TOPS 0.4 put ``v0`` before the solvers' other arguments, so a call written
    for older TOPS runs without an error, with its end time as the voltage guess
    and no end time at all."""
    power_flow = ps.v0.copy()

    solver = make_solver(ps, 2.0)

    assert solver.t_end == 2.0
    assert np.allclose(solver.v, power_flow, atol=1e-6)


def test_an_undisturbed_simulation_stays_at_equilibrium(ps):
    speeds = simulate(ps, 2.0)

    assert np.abs(speeds).max() < 1e-6


def test_a_line_trip_is_survived(ps):
    speeds = simulate(ps, 3.0, trip="420DAGALI-HAGAFOSS")

    assert np.isfinite(speeds).all()
    assert 1e-6 < np.abs(speeds).max() < 1e-2


@pytest.fixture(scope="module")
def node_breaker():
    repo = load_nordic44(create_dynamic=True)
    return repo, get_exporter("tops", repo).build()


def test_node_breaker_keeps_a_bus_per_node_and_a_switch_per_breaker(node_breaker):
    repo, sim = node_breaker
    switches = sim.model["switches"]["Switch"][1:]

    # 89 nodes, of which the bays between open breakers are not joined to the
    # slack bus: 15 are left out, with the 26 open breakers that bound them.
    assert len(sim.model["buses"]) - 1 == 74
    assert len(sim.ids["de_energised"]) == 15
    assert len(sim.model["lines"]) - 1 == 67
    # The breakers and disconnectors that join energised nodes, and the line
    # with no impedance.
    assert len(switches) == 30
    assert all(row[3] for row in switches)
    # Every branch the graph has out of service, which is every one of the 26
    # open breakers, is gone with the bays it bounded.
    assert not set(out_of_service_branches(repo)) & set(sim.ids["switches"].values())


def test_the_node_breaker_model_starts_at_an_equilibrium(node_breaker):
    system = dps.PowerSystemModel(model=deepcopy(node_breaker[1].model))
    system.init_dyn_sim()

    assert np.abs(system.state_derivatives(0, system.x_0, system.v_0)).max() < 1e-8


def test_a_breaker_can_be_opened_live_through_its_switch(node_breaker):
    repo, sim = node_breaker
    breakers = set(repo.query(L.Breakers).to_dataframe(mRID=F.mRID)["mRID"])
    closed = [
        row[0]
        for row in sim.model["switches"]["Switch"][1:]
        if row[3] and sim.ids["switches"][row[0]] in breakers
    ]
    system = dps.PowerSystemModel(model=deepcopy(sim.model))
    system.init_dyn_sim()

    speeds = simulate(system, 3.0, open_switch=closed[0])

    assert np.isfinite(speeds).all()


def test_a_switch_is_opened_and_closed_live_on_a_small_grid():
    sim = get_exporter("tops", tiny_grid()).build()
    system = dps.PowerSystemModel(model=deepcopy(sim.model))
    system.init_dyn_sim()
    switch = system.switches["Switch"]
    before = system.y_bus_red.copy()

    assert list(switch.connected) == [True]
    system.apply_event("switches", "Switch", "B1", "open")
    assert list(switch.connected) == [False]
    assert abs(system.y_bus_red - before).max() == pytest.approx(
        abs(switch.admittance[0])
    )
    system.apply_event("switches", "Switch", "B1", "close")
    assert list(switch.connected) == [True]
    assert abs(system.y_bus_red - before).max() == 0


def test_a_branch_out_of_service_is_a_row_that_can_be_connected_live():
    repo = tiny_grid(parallel_line=False, parallel_transformer=False)
    sim = get_exporter("tops", repo).build()
    system = dps.PowerSystemModel(model=deepcopy(sim.model))
    system.init_dyn_sim()
    line, trafo = system.lines["Line"], system.trafos["Trafo"]
    before = system.y_bus_red.copy()

    assert dict(zip(line.par["name"], line.connected, strict=True)) == {
        "L1": True,
        "L1b": False,
    }
    assert dict(zip(trafo.par["name"], trafo.connected, strict=True)) == {
        "T1": True,
        "T1b": False,
    }
    system.apply_event("lines", "Line", "L1b", "connect")
    system.apply_event("trafos", "Trafo", "T1b", "connect")
    assert line.connected.all() and trafo.connected.all()
    assert abs(system.y_bus_red - before).max() > 0
    system.apply_event("lines", "Line", "L1b", "disconnect")
    system.apply_event("trafos", "Trafo", "T1b", "disconnect")
    assert abs(system.y_bus_red - before).max() < 1e-9


def _tripped_speed(**options):
    """The mean speed deviation of the machines in Hz 20 s after a line trip, and
    how far the model started from an equilibrium."""
    repo = load_nordic44(create_dynamic=True)
    sim = get_exporter("tops", repo, topology="bus_branch", **options).build()
    system = dps.PowerSystemModel(model=deepcopy(sim.model))
    system.init_dyn_sim()
    start = np.abs(system.state_derivatives(0, system.x_0, system.v_0)).max()

    speeds = simulate(system, 20.0, trip="420DAGALI-HAGAFOSS")

    return speeds[-1].mean() * sim.model["f"], start


def test_without_controllers_a_line_trip_leaves_the_frequency_off_for_good():
    """The graph carries no governor, so nothing brings the frequency back."""
    deviation, start = _tripped_speed()

    assert start < 1e-8
    assert abs(deviation) > 0.05


@pytest.mark.parametrize("preset", ["kundur", "ieee39"])
def test_added_controllers_bring_the_frequency_back_after_a_line_trip(preset):
    deviation, start = _tripped_speed(defaults=preset, add_controllers=True)

    assert start < 1e-8
    assert abs(deviation) < 1e-3


def test_the_sv_fallback_regulates_machines_without_a_target_to_the_solved_voltage(
    exported,
):
    _, with_targets = exported
    wanted = {row[0]: row[5] for row in with_targets.model["generators"]["GEN"][1:]}
    bare = load_nordic44(create_dynamic=True)
    controls = bare.query(L.RegulatingControls).to_dataframe(mRID=F.mRID)
    for mrid in controls["mRID"]:
        bare.delete(bare.from_mRID(mrid))
    bare.commit()

    sim = get_exporter("tops", bare, voltage_fallback="sv").build()

    got = {row[0]: row[5] for row in sim.model["generators"]["GEN"][1:]}
    assert got.keys() == wanted.keys()
    # The targets and the solved state agree to within a few per cent.
    assert max(abs(got[n] - wanted[n]) for n in got) < 0.05


def test_plls_measure_the_frequency_at_every_bus():
    repo = load_nordic44(create_dynamic=True)
    sim = get_exporter("tops", repo, plls=True, topology="bus_branch").build()
    ps = dps.PowerSystemModel(model=deepcopy(sim.model))
    ps.init_dyn_sim()

    pll = ps.pll["PLL1"]
    assert len(sim.model["pll"]["PLL1"]) - 1 == 44
    assert list(pll.par["bus"]) == list(ps.buses["name"])
    # At the load flow the angles are steady, so no bus sees a frequency offset.
    assert np.abs(pll.freq_est(ps.x_0, ps.v_0)).max() < 1e-9


@pytest.fixture(scope="module")
def controlled():
    """Nordic44 with a governor, an exciter and a stabilizer on every machine.

    The TOPS Nordic44 model has none, so the parameters are typical values.
    """
    repo = load_nordic44(create_dynamic=True)
    for dynamics in repo.query(L.SynchronousMachineTimeConstantReactances).all():
        repo.L.GovSteam0(
            SynchronousMachineDynamics=dynamics,
            r=0.05,
            t1=0.5,
            t2=2.0,
            t3=7.0,
            vmax=1.0,
            vmin=0.0,
            dt=0.0,
            mwbase=100.0,
        )
        exciter = repo.L.ExcSEXS(
            SynchronousMachineDynamics=dynamics,
            tatb=0.1,
            tb=10.0,
            k=100.0,
            te=0.1,
            emin=-3.0,
            emax=3.0,
            kc=0.0,
            tc=0.0,
            efdmin=-3.0,
            efdmax=3.0,
        )
        repo.L.PssIEEE1A(
            ExcitationSystemDynamics=exciter,
            ks=5.0,
            t1=0.2,
            t2=0.05,
            t3=0.2,
            t4=0.05,
            t5=10.0,
            t6=0.0,
            a1=0.0,
            a2=0.0,
            vrmax=0.05,
            vrmin=-0.05,
        )
    repo.commit()
    return get_exporter("tops", repo, topology="bus_branch").build()


@pytest.fixture
def controlled_ps(controlled):
    system = dps.PowerSystemModel(model=deepcopy(controlled.model))
    system.init_dyn_sim()
    return system


def test_every_machine_gets_its_governor_exciter_and_stabilizer(controlled):
    assert len(controlled.model["gov"]["TGOV1"]) - 1 == 80
    assert len(controlled.model["avr"]["SEXS"]) - 1 == 80
    assert len(controlled.model["pss"]["STAB1"]) - 1 == 80
    assert set(controlled.ids["gov"]) == set(controlled.ids["generators"])


def test_the_controlled_model_starts_at_an_equilibrium(controlled_ps):
    assert (
        np.abs(
            controlled_ps.state_derivatives(0, controlled_ps.x_0, controlled_ps.v_0)
        ).max()
        < 1e-8
    )


def test_a_line_trip_is_survived_with_the_controllers(controlled_ps):
    speeds = simulate(controlled_ps, 3.0, trip="420DAGALI-HAGAFOSS")

    assert np.isfinite(speeds).all()
    assert 1e-6 < np.abs(speeds).max() < 1e-2


# ======================================================
# Islands, live
# ======================================================

#: The lines that join the north of Nordic44 (Trondheim, Mo, Narvik) to the rest,
#: by the bus numbers of their descriptions: 3244-6500, 5100-6500, 3115-6701 and
#: 3701-6700.
NORTH_TIES = (
    "300HOGASEN-TRONDHEIM",
    "300TRETTEN-TRONDHEIM",
    "420PORJUS-NARVIK",
    "300AJAURE-MO",
)


def test_the_north_cut_off_live_runs_on_as_an_island_and_joins_again():
    repo = load_nordic44(create_dynamic=True)
    live = LiveTops.from_repo(repo, plls=True)
    ids = live.sim.ids
    bays = set(ids["de_energised"])
    ties = {ids["lines"][name] for name in NORTH_TIES}
    lines = repo.query(L.ACLineSegments).to_dataframe(mRID=F.mRID, d=F.description)
    numbers = {d.split("'")[0].strip() for d in lines[lines.mRID.isin(ties)].d}
    assert numbers == {"3244 6500", "5100 6500", "3115 6701", "3701 6700"}
    # The 15 bays between open breakers are built, and opened at once.
    assert len(bays) == 15 and live.left_out == {}
    assert len(live.built.events) == 15
    live.step(100)
    simulator = live.simulator

    def connect(on):
        for terminal in repo.query(L.Terminals).all():
            if terminal.ConductingEquipment.mRID in ties:
                terminal.connected = on
        repo.commit()
        return sorted(live.follow())

    assert connect(False) == sorted(f"line {name} disconnected" for name in NORTH_TIES)
    north = sorted(set(ids["de_energised"]) - bays)
    assert "TRONDHEIM" in north
    live.step(600)  # 3 s

    assert live.simulator is simulator
    south = live.frequency(ids["buses"][live.sim.model["slack_bus"]])
    island = live.frequency(ids["buses"]["TRONDHEIM"])
    assert island < 49.5
    assert south > 50.0
    assert np.isfinite(live.simulator.sol.y).all()

    assert connect(True) == sorted(f"line {name} connected" for name in NORTH_TIES)
    live.step(20)
    assert live.simulator is simulator
    assert set(ids["de_energised"]) == bays


def _solar_system(**options):
    sim = get_exporter("tops", tiny_grid(solar=True), **options).build()
    system = dps.PowerSystemModel(model=deepcopy(sim.model))
    system.init_dyn_sim()
    return sim, system


def test_a_solar_unit_is_a_vsc_that_starts_at_an_equilibrium_injecting_its_power():
    sim, system = _solar_system()
    vsc = system.vsc["VSC"]

    # The converter's own states; the machine of this small grid starts a little
    # off its equilibrium, with the unit or without it.
    rates = system.state_derivatives(0, system.x_0, system.v_0)
    own = np.concatenate(
        [
            np.atleast_1d(rates[block.idx])
            for block in vars(vsc).values()
            if hasattr(block, "idx") and block is not vsc
        ]
    )
    assert own.size and np.abs(own).max() < 1e-8
    assert vsc.P(system.x_0, system.v_0)[0] == pytest.approx(40.0)
    assert vsc.Q(system.x_0, system.v_0)[0] == pytest.approx(5.0)
    # The slack machine makes what the loads draw, less what the unit makes.
    without = dps.PowerSystemModel(
        model=deepcopy(get_exporter("tops", tiny_grid()).build().model)
    )
    without.init_dyn_sim()
    slack = [row[0] for row in sim.model["buses"][1:]].index(sim.model["slack_bus"])
    made = (without.s_0[slack] - system.s_0[slack]).real * system.s_n
    assert made == pytest.approx(40.0, rel=0.01)


def test_a_solar_unit_as_a_negative_load_makes_the_same_power_flow():
    _, vsc = _solar_system()
    _, load = _solar_system(converters="loads", load_model="PQ")

    assert np.abs(load.v_0) == pytest.approx(np.abs(vsc.v_0), abs=1e-6)


def test_a_converter_setpoint_changed_in_the_graph_is_followed_live(clock):
    repo = tiny_grid(
        solar=True,
        cache_policy=CachePolicy({L.PowerElectronicsConnection: 10}),
        clock=clock,
    )
    exporter = get_exporter("tops", repo)
    sim = exporter.build()
    system = dps.PowerSystemModel(model=deepcopy(sim.model))
    system.init_dyn_sim()
    baseline = Baseline.capture(system, sim)
    solver = make_solver(system, 1e9)

    repo.db.graph.set(
        (
            URIRef(uri("PV1")),
            URIRef(f"{CIM}PowerElectronicsConnection.p"),
            Literal(-20.0),
        )
    )
    clock.advance(10)
    messages = apply(system, exporter.refresh(), baseline)
    while solver.t < 10.0:
        solver.step()

    assert messages == ["converter PV1: P_setp set to 20"]
    vsc = system.vsc["VSC"]
    assert vsc.P(solver.y, solver.v)[0] == pytest.approx(20.0, rel=0.02)
