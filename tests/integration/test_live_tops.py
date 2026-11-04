"""``LiveTops``: a TOPS simulation that follows the graph, on real TOPS.

The toy grid is small enough to step fast; Nordic44 checks the same chain at
the size it is meant for.
"""

from __future__ import annotations

import time

import numpy as np
import pytest
from rdflib import Literal, URIRef

from lazycim import L
from lazycim.demo import load_nordic44
from lazycim.sim import get_exporter
from lazycim.sim.tops_live import LiveTops

from ..fixtures.graphs import CIM
from ..fixtures.sim_grid import tiny_grid, uri

dps = pytest.importorskip("tops.dynamic")
realtime = pytest.importorskip("tops.realtime")

pytestmark = pytest.mark.integration

DT = 5e-3
REBUILT = "the model was built again (rows were added or removed): the simulation starts over at steady state"


def toy_repo():
    return tiny_grid(parallel_line=True, parallel_breaker=True)


@pytest.fixture
def live():
    return LiveTops.from_repo(toy_repo(), defaults="kundur", add_controllers=True)


def switch_closed(live, name):
    mdl = live.ps.dyn_mdls_dict["switches"]["Switch"]
    return bool(mdl.connected[list(mdl.par["name"]).index(name)])


def write(live, mrid, predicate, value):
    """Change a value in the store as another writer would, and read it again."""
    repo = live.exporter.repo
    repo.db.graph.set((URIRef(uri(mrid)), URIRef(f"{CIM}{predicate}"), Literal(value)))
    repo.refresh_all()


def add_load(live):
    """Bring the load the graph has out of service into service: a row that was not there."""
    write(live, "T-LD2-1", "ACDCTerminal.connected", True)


def speed(live):
    return live.simulator.sol.y, live.ps.gen["GEN"].speed(
        live.simulator.sol.y, live.simulator.sol.v
    )[0]


# ======================================================
# Stepping
# ======================================================


def test_it_starts_at_time_zero_and_steps_by_its_time_step(live):
    assert live.time == 0.0

    live.step(10)

    assert live.time == pytest.approx(10 * DT)


def test_it_can_be_made_from_an_exporter_that_was_built(live):
    exporter = get_exporter("tops", toy_repo(), defaults="kundur")
    sim = exporter.build()

    made = LiveTops.from_exporter(exporter)

    assert made.sim is sim


def test_a_graph_at_equilibrium_stays_there():
    live = LiveTops.from_repo(load_nordic44(create_dynamic=True), topology="bus_branch")

    live.step(200)

    assert (
        np.abs(
            live.ps.gen["GEN"].speed(live.simulator.sol.y, live.simulator.sol.v)
        ).max()
        < 1e-6
    )


# ======================================================
# Following the graph
# ======================================================


def test_following_a_graph_that_did_not_change_does_nothing(live):
    live.step(5)

    assert live.follow() == []
    assert live.time == pytest.approx(5 * DT)


def test_a_load_that_draws_more_is_followed_without_a_new_start(live):
    live.step(20)
    before = live.simulator.sol.y.copy()

    write(live, "LD1", "EnergyConsumer.p", 55.0)
    messages = live.follow()

    assert messages == ["load LD1: P set to 55"]
    assert live.time == pytest.approx(20 * DT)
    assert np.array_equal(live.simulator.sol.y, before)


def test_a_change_the_running_system_cannot_absorb_builds_it_again_and_keeps_the_time(
    live,
):
    live.step(20)

    add_load(live)
    messages = live.follow()

    assert messages == [REBUILT]
    assert live.time == pytest.approx(20 * DT)
    assert speed(live)[1] == pytest.approx(0.0, abs=1e-9)
    live.step(10)
    assert live.time == pytest.approx(30 * DT)


def test_a_model_that_cannot_be_built_again_leaves_the_simulation_as_it_was(
    live, monkeypatch
):
    live.step(20)
    before = live.simulator.sol.y.copy()

    def fail(self):
        raise RuntimeError("boom")

    monkeypatch.setattr(dps.PowerSystemModel, "init_dyn_sim", fail)
    add_load(live)
    messages = live.follow()

    assert messages == [
        (
            "the model could not be built again (rows were added or removed): boom; "
            "the simulation goes on as it was"
        )
    ]
    assert np.array_equal(live.simulator.sol.y, before)
    live.step(5)
    assert live.time == pytest.approx(25 * DT)


# ======================================================
# Events that name CIM objects
# ======================================================

TABLE = [["t", "object", "action"]]


def test_an_event_happens_at_its_time(live):
    live.events([*TABLE, [0.1, "B1b", "open"]])

    live.step(15)  # up to t = 0.075 s
    assert switch_closed(live, "B1b")
    live.step(10)  # past 0.1 s
    assert not switch_closed(live, "B1b")


def test_an_event_that_cannot_be_applied_is_refused_when_it_is_given(live):
    with pytest.raises(ValueError, match=r"^switch B1b has no event 'disconnect'$"):
        live.events([*TABLE, [0.1, "B1b", "disconnect"]])


def test_an_event_still_to_come_survives_a_new_build_and_keeps_its_time(live):
    live.events([*TABLE, [0.3, "B1b", "open"]])
    live.step(20)  # t = 0.1 s
    add_load(live)
    live.follow()

    live.step(30)  # t = 0.25 s: not yet
    assert switch_closed(live, "B1b")
    live.step(30)  # t = 0.4 s: it was due at 0.3 s
    assert not switch_closed(live, "B1b")
    assert live.time == pytest.approx(0.4)


def test_an_event_that_has_happened_does_not_happen_again_after_a_new_build(live):
    live.events([*TABLE, [0.05, "B1b", "open"]])
    live.step(20)
    assert not switch_closed(live, "B1b")

    add_load(live)
    live.follow()
    live.step(20)

    assert switch_closed(live, "B1b")


def test_events_can_be_given_to_a_simulation_already_running(live):
    live.step(20)

    live.events([*TABLE, [0.2, "B1b", "open"]])
    live.step(30)

    assert not switch_closed(live, "B1b")


def test_events_given_with_the_simulation_are_events_of_it():
    live = LiveTops.from_repo(
        toy_repo(),
        defaults="kundur",
        events=[*TABLE, [0.05, "B1b", "open"]],
    )

    live.step(20)

    assert not switch_closed(live, "B1b")


# ======================================================
# Real time
# ======================================================


def wait_for(condition, timeout=10.0):
    end = time.monotonic() + timeout
    while not condition():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.01)


def test_the_real_time_simulation_goes_on_from_where_the_simulation_is(live):
    live.step(20)
    before_y, before_time = live.simulator.sol.y.copy(), live.time

    rts = live.realtime()

    assert isinstance(rts, realtime.RealTimeSimulator)
    assert live.simulator is rts
    assert live.time == pytest.approx(before_time)
    assert np.array_equal(rts.sol.y, before_y)


def test_a_simulation_that_is_running_in_real_time_is_not_stepped_by_hand(live):
    rts = live.realtime(speed=20)
    rts.start()
    try:
        with pytest.raises(
            RuntimeError,
            match=r"^the real-time simulation is running: stop it to step by hand$",
        ):
            live.step()
    finally:
        rts.stop()
        rts.join()


def test_a_change_reaches_a_simulation_running_in_real_time_as_a_submitted_event(live):
    rts = live.realtime(speed=20)
    rts.start()
    try:
        wait_for(lambda: rts.frame >= 3)

        write(live, "LD1", "EnergyConsumer.p", 55.0)
        messages = live.follow()
        frame = rts.frame
        wait_for(lambda: rts.frame >= frame + 3)
    finally:
        rts.stop()
        rts.join()

    assert messages == ["load LD1: P set to 55"]
    assert rts.rejected == []
    assert rts.error is None
    par = live.ps.dyn_mdls_dict["loads"]["Load"].par
    assert par["P"][0] == pytest.approx(55.0)


def test_a_new_build_is_refused_while_running_and_made_once_it_stops(live):
    rts = live.realtime(speed=20)
    rts.start()
    try:
        wait_for(lambda: rts.frame >= 3)
        add_load(live)

        with pytest.raises(
            RuntimeError,
            match=r"^the model has to be built again \(rows were added or removed\): "
            r"stop the real-time simulation first$",
        ):
            live.follow()
    finally:
        rts.stop()
        rts.join()

    stopped_at = live.time
    assert live.follow() == [REBUILT]
    assert live.time == pytest.approx(stopped_at)
    assert live.simulator is not rts
    live.step(5)
    assert live.time == pytest.approx(stopped_at + 5 * DT)


def test_a_line_taken_out_of_the_graph_is_followed_in_nordic44():
    live = LiveTops.from_repo(load_nordic44(create_dynamic=True), topology="bus_branch")
    repo = live.exporter.repo
    mrid = live.sim.ids["lines"]["420DAGALI-HAGAFOSS"]
    live.step(100)

    for terminal in repo.query(L.Terminals).all():
        if terminal.ConductingEquipment.mRID == mrid:
            terminal.connected = False
    repo.commit()
    messages = live.follow()
    live.step(200)

    assert messages == ["line 420DAGALI-HAGAFOSS disconnected"]
    assert live.time == pytest.approx(300 * DT)
    assert np.isfinite(live.simulator.sol.y).all()
