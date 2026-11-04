"""``LiveTops`` steered by CIM object: switches opened and closed, and what that says about the graph."""

from __future__ import annotations

import time

import pytest
from rdflib import Literal, URIRef

from lazycim.sim.tops_live import LiveTops

from ..fixtures.graphs import CIM, RDF_TYPE
from ..fixtures.sim_grid import tiny_grid, uri

pytest.importorskip("tops.dynamic")
pytest.importorskip("tops.realtime")

pytestmark = pytest.mark.integration


@pytest.fixture
def live():
    repo = tiny_grid(parallel_line=True, parallel_breaker=True)
    return LiveTops.from_repo(repo, defaults="kundur", add_controllers=True)


def write(live, mrid, predicate, value):
    """Change a value in the store as another writer would, and read it again."""
    repo = live.exporter.repo
    repo.db.graph.set((URIRef(uri(mrid)), URIRef(f"{CIM}{predicate}"), Literal(value)))
    repo.refresh_all()


def wait_for(predicate, timeout=10.0):
    end = time.monotonic() + timeout
    while not predicate():
        assert time.monotonic() < end, "timed out"
        time.sleep(0.02)


# ======================================================
# Opening and closing
# ======================================================


def test_a_switch_that_the_graph_closed_is_not_open(live):
    assert live.is_open("B1") is False


def test_a_switch_is_opened_by_name_mrid_or_object(live):
    assert live.open("B1") is True
    assert live.is_open("B1") is True
    assert live.is_open("B1") == live.is_open(live.exporter.repo.from_mRID("B1"))


def test_opening_a_switch_that_is_open_changes_nothing(live):
    live.open("B1")

    assert live.open("B1") is False


def test_a_switch_is_closed_again(live):
    live.open("B1")

    assert live.close("B1") is True
    assert live.is_open("B1") is False
    assert live.close("B1") is False


def test_an_open_switch_carries_no_current(live):
    live.step(5)
    assert live.current("B1") != 0

    live.open("B1")
    live.step(1)

    assert live.current("B1") == 0


def test_a_breaker_typed_as_switch_and_breaker_is_one_switch_that_cuts_its_line_off():
    # Read twice, the breaker was two parallel rows: opening one changed nothing.
    repo = tiny_grid()
    repo.db.graph.add((URIRef(uri("B1")), URIRef(RDF_TYPE), URIRef(f"{CIM}Switch")))
    repo.refresh_all()
    live = LiveTops.from_repo(repo, defaults="kundur", add_controllers=True)
    assert len(live.sim.model["switches"]["Switch"]) == 2  # header and one row

    live.step(5)
    assert abs(live.current("L1")) > 0

    live.open("B1")
    live.step(5)

    assert abs(live.current("L1")) == pytest.approx(0, abs=1e-3)


def test_only_a_switch_can_be_opened(live):
    with pytest.raises(KeyError, match="no switch"):
        live.open("L1")


def test_a_switch_the_graph_opened_reads_open(live):
    write(live, "B1", "Switch.open", True)
    live.follow()

    assert live.is_open("B1") is True


# ======================================================
# What the simulation did to the graph
# ======================================================


def test_a_command_is_a_change_of_the_graph_once(live):
    live.step(10)
    live.open("B1")

    assert live.cim_changes() == [("B1", "Switch.open", True, live.time)]
    assert live.cim_changes() == []


def test_a_command_that_changes_nothing_is_no_change(live):
    live.close("B1")

    assert live.cim_changes() == []


def test_an_event_the_simulation_applied_is_a_change_of_the_graph(live):
    live.events(
        [
            ["t", "object", "action", "kwargs"],
            [0.02, "B1", "open", None],
            [0.03, "L1", "disconnect", None],
            [0.04, "LD1", "set_power", {"P": 5.0}],
        ]
    )

    live.step(2)
    assert live.cim_changes() == []

    live.step(10)

    assert live.cim_changes() == [
        ("B1", "Switch.open", True, 0.02),
        ("L1", "ACDCTerminal.connected", False, 0.03),
    ]


def test_what_the_graph_said_is_not_a_change_of_the_graph(live):
    write(live, "B1", "Switch.open", True)

    live.follow()

    assert live.cim_changes() == []


def test_a_change_survives_the_system_being_built_again(live):
    live.events([["t", "object", "action"], [0.02, "B1", "open"]])
    live.step(10)

    write(live, "T-LD2-1", "ACDCTerminal.connected", True)  # a row that was not there
    assert "built again" in live.follow()[0]

    assert live.cim_changes() == [("B1", "Switch.open", True, 0.02)]


def test_a_command_in_real_time_is_a_change_once_a_frame_has_applied_it(live):
    rts = live.realtime(speed=20)
    rts.start()
    try:
        wait_for(lambda: rts.frame >= 2)

        live.open("B1")
        changes = []
        wait_for(lambda: changes.extend(live.cim_changes()) or changes)
    finally:
        rts.stop()
        rts.join()

    assert [c[:3] for c in changes] == [("B1", "Switch.open", True)]
    assert changes[0][3] > 0
    assert live.is_open("B1") is True
