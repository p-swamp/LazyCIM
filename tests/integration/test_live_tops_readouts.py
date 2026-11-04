"""``LiveTops`` read by CIM object: voltages, frequencies and currents, on real TOPS.

The toy grid is not at equilibrium, so what is checked on it holds in any state
(power is voltage times current, a switch's two ends mirror each other); Nordic44
at equilibrium gives the numbers.
"""

from __future__ import annotations

import numpy as np
import pytest
from rdflib import Literal, URIRef

from lazycim.demo import load_nordic44
from lazycim.sim.tops_live import LiveTops

from ..fixtures.graphs import CIM
from ..fixtures.sim_grid import tiny_grid, uri

pytest.importorskip("tops.dynamic")

pytestmark = pytest.mark.integration


def toy(**export_options):
    repo = tiny_grid(parallel_line=True, parallel_breaker=True)
    return LiveTops.from_repo(
        repo, defaults="kundur", add_controllers=True, plls=True, **export_options
    )


@pytest.fixture
def live():
    return toy()


def apparent_power_a(live, mdl, i, kv, side):
    """A branch's current from the power TOPS reports at an end: |S| / (sqrt(3) U)."""
    sol = live.simulator.sol
    s = getattr(mdl, f"s_{side}")(sol.y, sol.v)[i] * live.ps.s_n
    return abs(s) * 1e6 / (np.sqrt(3) * kv * 1e3)


# ======================================================
# Voltage
# ======================================================


def test_a_voltage_is_in_the_kv_of_its_own_level(live):
    live.step(5)

    high, _ = live.voltage("CN-B")
    low, _ = live.voltage("CN-C")

    assert low / high == pytest.approx(132 / 400, rel=0.1)


def test_a_terminal_reads_the_voltage_of_its_node(live):
    assert live.voltage("T-L1-2") == live.voltage("CN-B")


def test_a_node_can_be_given_as_an_object(live):
    node = live.exporter.repo.from_mRID("CN-B")

    assert live.voltage(node) == live.voltage("CN-B")


def test_two_nodes_of_one_bus_read_the_same_voltage():
    live = toy(topology="bus_branch")

    assert live.voltage("CN-A1") == live.voltage("CN-A2")


def test_an_object_that_is_not_in_the_model_is_a_key_error(live):
    with pytest.raises(KeyError, match="no-such-node"):
        live.voltage("no-such-node")


# ======================================================
# Frequency
# ======================================================


def test_a_frequency_needs_plls():
    repo = tiny_grid(parallel_line=True, parallel_breaker=True)
    live = LiveTops.from_repo(repo, defaults="kundur", add_controllers=True)

    with pytest.raises(ValueError, match="plls=True"):
        live.frequency("CN-C")


# ======================================================
# Current
# ======================================================


@pytest.mark.parametrize(
    ("name", "category", "model", "ends"),
    [
        ("T1", "trafos", "Trafo", (("from", "CN-B"), ("to", "CN-C"))),
        ("L1", "lines", "Line", (("from", "CN-A2"), ("to", "CN-B"))),
    ],
)
def test_a_current_is_the_apparent_power_over_the_voltage_at_each_end(
    live, name, category, model, ends
):
    live.step(5)
    mdl = live.ps.dyn_mdls_dict[category][model]
    i = list(mdl.par["name"]).index(name)

    for end, (side, node) in enumerate(ends, start=1):
        kv, _ = live.voltage(node)
        assert abs(live.current(name, end=end)) == pytest.approx(
            apparent_power_a(live, mdl, i, kv, side), rel=1e-6
        )


def test_a_line_is_read_by_name_or_mrid_or_object(live):
    live.step(5)
    line = live.exporter.repo.from_mRID("L1")

    assert live.current("L1") == live.current("L1", end=1) == live.current(line)


def test_a_switch_current_at_its_second_end_is_the_first_reversed(live):
    live.step(5)

    assert live.current("B1", end=2) == -live.current("B1", end=1)


def test_a_current_end_that_does_not_exist_is_refused(live):
    with pytest.raises(ValueError, match="end"):
        live.current("L1", end=3)


def test_a_branch_that_is_not_in_the_model_is_a_key_error(live):
    with pytest.raises(KeyError, match="LD1"):
        live.current("LD1")


def test_a_line_that_is_out_carries_no_current(live):
    repo = live.exporter.repo
    repo.db.graph.set(
        (
            URIRef(uri("T-L1b-2")),
            URIRef(f"{CIM}ACDCTerminal.connected"),
            Literal(False),
        )
    )
    repo.refresh_all()
    live.follow()
    live.step(5)

    assert live.current("L1b", end=1) == 0


# ======================================================
# Snapshot
# ======================================================


def test_a_snapshot_holds_every_reading_keyed_by_mrid(live):
    live.step(5)

    snap = live.snapshot()

    assert snap.time == live.time
    b = snap.buses.index("CN-B")
    assert (snap.v_kv[b], snap.angle_deg[b]) == pytest.approx(live.voltage("CN-B"))
    assert snap.f_hz[b] == pytest.approx(live.frequency("CN-B"))
    for name in ("L1", "T1", "B1"):
        k = snap.branches.index(name)
        assert snap.i_from_a[k] == live.current(name, end=1)
        assert snap.i_to_a[k] == live.current(name, end=2)


def test_a_snapshot_without_plls_has_no_frequencies():
    repo = tiny_grid()
    live = LiveTops.from_repo(repo, defaults="kundur", add_controllers=True)

    assert live.snapshot().f_hz is None


# ======================================================
# At equilibrium, on Nordic44
# ======================================================


@pytest.fixture(scope="module")
def nordic():
    return LiveTops.from_repo(
        load_nordic44(create_dynamic=True), topology="bus_branch", plls=True
    )


def test_the_voltages_at_equilibrium_are_the_load_flow(nordic):
    nordic.step(20)
    expected = np.abs(nordic.ps.v_0) * np.asarray(nordic.ps.buses["V_n"])

    snap = nordic.snapshot()

    assert snap.v_kv == pytest.approx(expected, rel=2e-3)
    assert nordic.voltage(snap.buses[0])[0] == pytest.approx(snap.v_kv[0])


def test_the_frequency_at_equilibrium_is_nominal(nordic):
    assert nordic.snapshot().f_hz == pytest.approx(50.0, abs=0.01)
