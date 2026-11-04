"""``LiveTops`` and the graph's protection data: current limits and the breakers of a line end."""

from __future__ import annotations

import math

import pytest

from lazycim.demo import load_nordic44
from lazycim.sim.tops_live import LiveTops

from ..fixtures.sim_grid import tiny_grid

pytest.importorskip("tops.dynamic")

pytestmark = pytest.mark.integration

LIMITS = {
    ("L1", 1): [(1200.0, 900), (1000.0, None)],
    ("L1", 2): [(1500.0, 900), (1100.0, 300)],
}


@pytest.fixture
def live():
    repo = tiny_grid(parallel_line=True, parallel_breaker=True, limits=LIMITS)
    return LiveTops.from_repo(repo, defaults="kundur", add_controllers=True)


# ======================================================
# Current limits
# ======================================================


def test_a_line_end_has_its_permanent_limit_in_amperes(live):
    assert live.limit("L1", end=1) == 1000.0


def test_without_a_permanent_one_it_has_the_longest_acceptable(live):
    assert live.limit("L1", end=2) == 1500.0


def test_the_end_defaults_to_the_first_and_the_line_may_be_an_object(live):
    line = live.exporter.repo.from_mRID("L1")

    assert live.limit(line) == live.limit("L1", end=1)


def test_an_end_without_a_limit_has_none(live):
    assert live.limit("T1", end=1) is None
    assert live.limit("L1b", end=1) is None


def test_an_end_that_does_not_exist_is_refused(live):
    with pytest.raises(ValueError, match="end"):
        live.limit("L1", end=3)


def test_a_branch_that_is_not_in_the_model_is_a_key_error(live):
    with pytest.raises(KeyError, match="LD1"):
        live.limit("LD1")


def test_the_limits_of_nordic44_are_amperes():
    live = LiveTops.from_repo(load_nordic44(create_dynamic=True), topology="bus_branch")

    found = [
        live.limit(mrid, end)
        for mrid in live.sim.ids["lines"].values()
        for end in (1, 2)
    ]

    limits = [amps for amps in found if amps is not None]
    assert len(limits) > 100
    assert all(math.isfinite(amps) and amps > 0 for amps in limits)


# ======================================================
# The breakers of a line end
# ======================================================


def bay(**grid):
    return LiveTops.from_repo(
        tiny_grid(**grid), defaults="kundur", add_controllers=True
    )


def test_the_breakers_that_isolate_a_line_end_are_those_next_to_it():
    # The shape of the sample grid's Alpha-Gamma line: a bay breaker, and nothing else on the end.
    live = bay(parallel_breaker=True)

    assert live.breakers_isolating("L1", end=1) == ["B1", "B1b"]


def test_a_bay_breaker_alone_on_the_end_is_the_one_that_isolates_it():
    assert bay().breakers_isolating("L1", end=1) == ["B1"]


def test_an_end_shared_with_other_equipment_has_none():
    # The shape of Alpha-Beta: its end sits on a busbar with another line and the breakers
    # between the busbar and the rest. Opening them would not take L1 out.
    live = bay(parallel_line=True, parallel_breaker=True)

    assert live.breakers_isolating("L1", end=1) == []


def test_an_end_with_no_breaker_has_none(live):
    assert live.breakers_isolating("L1", end=2) == []


def test_the_line_may_be_given_by_object_or_mrid():
    live = bay()
    line = live.exporter.repo.from_mRID("L1")

    assert live.breakers_isolating(line, end=1) == live.breakers_isolating("L1", end=1)


def test_breakers_of_an_end_that_does_not_exist_are_refused(live):
    with pytest.raises(ValueError, match="terminal"):
        live.breakers_isolating("L1", end=3)
