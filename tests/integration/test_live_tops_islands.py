"""``LiveTops`` keeps a part the slack bus cannot reach, on real TOPS.

A part cut off while the simulation runs is an island of the running system: TOPS
goes on with it, and the graph saying so is the event that made it. A part cut
off when the system is built is built too when nothing in it draws or makes
power, and left out when something does, since the load flow cannot solve it.
"""

from __future__ import annotations

import time

import numpy as np
import pytest
from rdflib import Literal, URIRef

from lazycim.sim import get_exporter
from lazycim.sim.tops_live import LiveTops

from ..fixtures.graphs import CIM
from ..fixtures.sim_grid import add_bay, add_stub_line, tiny_grid, uri

pytest.importorskip("tops.dynamic")

pytestmark = [
    pytest.mark.integration,
    pytest.mark.filterwarnings("ignore::tops.events.DeadBusWarning"),
]

OPTIONS = {"defaults": "kundur", "add_controllers": True, "plls": True}
REBUILT = (
    "the model was built again (rows were added or removed): "
    "the simulation starts over at steady state"
)
LEFT_OUT_BACK = (
    "the model was built again (a part left out at build is reconnected): "
    "the simulation starts over at steady state"
)


def live_of(repo, **options):
    return LiveTops.from_repo(repo, **{**OPTIONS, **options})


def write(live, mrid, predicate, value):
    """Change a value in the store as another writer would, and read it again."""
    repo = live.exporter.repo
    repo.db.graph.set((URIRef(uri(mrid)), URIRef(f"{CIM}{predicate}"), Literal(value)))
    repo.refresh_all()


def connect(live, terminal, connected):
    write(live, terminal, "ACDCTerminal.connected", connected)


def open_switch(live, switch, is_open):
    write(live, switch, "Switch.open", is_open)


def closed(live, name):
    mdl = live.ps.dyn_mdls_dict["switches"]["Switch"]
    return bool(mdl.connected[list(mdl.par["name"]).index(name)])


def speed(live):
    sol = live.simulator.sol
    return live.ps.gen["GEN"].speed(sol.y, sol.v)


# ======================================================
# Cut off while running
# ======================================================


def test_a_tie_line_that_trips_cuts_an_island_off_live():
    live = live_of(tiny_grid())
    live.step(20)
    simulator = live.simulator

    connect(live, "T-L1-2", False)
    messages = live.follow()
    live.step(20)

    assert messages == ["line L1 disconnected"]
    assert live.simulator is simulator
    assert live.time == pytest.approx(40 * live.dt)
    assert live.sim.ids["de_energised"] == {"B": "CN-B", "C": "CN-C"}
    assert live.left_out == {}
    kv, _ = live.voltage("CN-B")
    assert np.isfinite(kv)
    assert np.isfinite(live.simulator.sol.y).all()
    assert len(live.snapshot().buses) == 4


def test_the_tie_line_that_closes_again_joins_the_island_live():
    live = live_of(tiny_grid())
    connect(live, "T-L1-2", False)
    live.follow()
    live.step(20)
    simulator = live.simulator

    connect(live, "T-L1-2", True)
    messages = live.follow()
    live.step(20)

    assert messages == ["line L1 connected"]
    assert live.simulator is simulator
    assert live.sim.ids["de_energised"] == {}
    assert live.voltage("CN-B")[0] > 100


def test_a_breaker_inside_a_running_island_is_operated_live():
    repo = tiny_grid()
    add_bay(repo, first_open=False, second_open=False)
    live = live_of(repo)
    connect(live, "T-L1-2", False)
    open_switch(live, "BX1", True)
    assert sorted(live.follow()) == ["line L1 disconnected", "switch BX1 opened"]
    simulator = live.simulator
    live.step(10)

    open_switch(live, "BX2", True)
    messages = live.follow()
    live.step(10)

    assert messages == ["switch BX2 opened"]
    assert live.simulator is simulator
    assert not closed(live, "BX2")
    assert np.isfinite(live.simulator.sol.y).all()


# ======================================================
# Cut off when built
# ======================================================


def test_a_bay_between_two_open_breakers_is_built_and_opened_at_time_zero():
    repo = tiny_grid()
    add_bay(repo, first_open=True, second_open=True)

    live = live_of(repo)

    assert live.built.events == [("switches", "Switch", "BX1", "open")]
    assert live.left_out == {}
    assert not closed(live, "BX1") and not closed(live, "BX2")
    assert live.is_open("BX1")
    assert live.voltage("CN-X")[0] == pytest.approx(0.0, abs=1e-6)


def test_a_bay_built_open_starts_where_the_grid_without_it_does():
    repo = tiny_grid()
    add_bay(repo, first_open=True, second_open=True)
    with_bay, without = live_of(repo), live_of(tiny_grid())

    with_bay.step(100)
    without.step(100)

    assert speed(with_bay) == pytest.approx(speed(without), abs=1e-9)
    assert with_bay.voltage("CN-B")[0] == pytest.approx(
        without.voltage("CN-B")[0], rel=1e-6
    )


def test_a_stub_line_built_connected_starts_near_the_grid_without_it():
    repo = tiny_grid()
    add_stub_line(repo, connected=False)
    with_stub, without = live_of(repo), live_of(tiny_grid())

    with_stub.step(100)
    without.step(100)

    assert with_stub.built.events == [("lines", "Line", "L9", "disconnect")]
    # The line charges 16 Mvar at 400 kV until it is disconnected: a step the
    # small machine of the toy grid feels, unlike the switches of a bay.
    assert speed(with_stub) == pytest.approx(speed(without), abs=1e-3)


def test_closing_a_breaker_of_a_bay_built_open_is_live():
    repo = tiny_grid()
    add_bay(repo, first_open=True, second_open=True)
    live = live_of(repo)
    live.step(10)
    simulator = live.simulator

    open_switch(live, "BX1", False)
    messages = live.follow()
    live.step(10)

    assert messages == ["switch BX1 closed"]
    assert live.simulator is simulator
    assert closed(live, "BX1")
    assert live.voltage("CN-X")[0] > 100


def test_a_part_with_a_load_cut_off_when_built_is_left_out():
    live = live_of(tiny_grid(line_connected=False))

    assert live.left_out["buses"] == {"B", "C"}
    assert live.left_out["loads"] == {"LD1"}
    assert "LD1" in live.sim.ids["loads"]
    assert [row[0] for row in live.built.model["loads"][1:]] == []
    assert np.isnan(live.voltage("CN-B")[0])
    assert np.isnan(live.frequency("CN-C"))
    with pytest.raises(KeyError, match="left out"):
        live.current("L1")
    with pytest.raises(ValueError, match="left out"):
        live.events([["t", "object", "action"], [0.1, "L1", "connect"]])


def test_a_change_inside_a_part_left_out_is_not_applied():
    live = live_of(tiny_grid(line_connected=False))
    simulator = live.simulator

    write(live, "LD1", "EnergyConsumer.p", 55.0)
    messages = live.follow()

    assert messages == ["loads LD1: P is in a part the simulation left out"]
    assert live.simulator is simulator


def test_reconnecting_a_part_left_out_builds_the_system_again():
    live = live_of(tiny_grid(line_connected=False))
    live.step(20)

    connect(live, "T-L1-2", True)
    messages = live.follow()

    assert messages == [LEFT_OUT_BACK]
    assert live.left_out == {}
    assert live.time == pytest.approx(20 * live.dt)
    assert live.voltage("CN-B")[0] > 100


def test_a_part_left_out_that_comes_back_is_not_built_while_running():
    live = live_of(tiny_grid(line_connected=False))
    rts = live.realtime(speed=20)
    rts.start()
    try:
        while rts.frame < 3:
            time.sleep(0.01)
        connect(live, "T-L1-2", True)
        with pytest.raises(
            RuntimeError,
            match=r"^the model has to be built again \(a part left out at build is "
            r"reconnected\): stop the real-time simulation first$",
        ):
            live.follow()
    finally:
        rts.stop()
        rts.join()

    assert live.follow() == [LEFT_OUT_BACK]


# ======================================================
# The model as the exporter left it
# ======================================================


def test_an_exporter_told_to_drop_what_is_cut_off_is_rebuilt_as_before():
    live = live_of(tiny_grid(), unreachable="drop")

    connect(live, "T-L1-2", False)
    messages = live.follow()

    assert messages == [REBUILT]
    assert "B" not in live.sim.ids["buses"]


def test_an_exporter_built_already_is_taken_as_it_is():
    exporter = get_exporter("tops", tiny_grid(line_connected=False), **OPTIONS)
    exporter.build()

    live = LiveTops.from_exporter(exporter)

    assert "unreachable" not in exporter.options
    assert "B" not in live.sim.ids["buses"]
    assert live.left_out == {}


def test_an_exporter_not_built_keeps_what_is_cut_off():
    exporter = get_exporter("tops", tiny_grid(line_connected=False), **OPTIONS)

    live = LiveTops.from_exporter(exporter)

    assert exporter.options["unreachable"] == "keep"
    assert live.left_out["buses"] == {"B", "C"}
