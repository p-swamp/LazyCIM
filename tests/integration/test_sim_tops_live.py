"""A change in the graph, applied to a running TOPS Nordic44.

Each test edits the graph, refreshes the exporter, applies what changed to the
system it started from, and steps on, so that it checks the chain from the
graph to the numbers TOPS computes.
"""

from __future__ import annotations

from copy import deepcopy

import numpy as np
import pytest

from lazycim import L
from lazycim.demo import load_nordic44
from lazycim.sim import get_exporter
from lazycim.sim.tops_live import Baseline, apply

dps = pytest.importorskip("tops.dynamic")
solvers = pytest.importorskip("tops.solvers")

pytestmark = pytest.mark.integration


class Live:
    """Nordic44 with a governor and an exciter on every machine, running."""

    def __init__(self):
        self.repo = load_nordic44(create_dynamic=True)
        self.exporter = get_exporter(
            "tops",
            self.repo,
            topology="bus_branch",
            defaults="ieee39",
            add_controllers=True,
        )
        self.sim = self.exporter.build()
        self.ps = dps.PowerSystemModel(model=deepcopy(self.sim.model))
        self.ps.init_dyn_sim()
        self.baseline = Baseline.capture(self.ps, self.sim)
        self.solver = solvers.ModifiedEulerDAE(
            self.ps.state_derivatives,
            self.ps.solve_algebraic,
            0,
            self.ps.x_0.copy(),
            v0=self.ps.v0.copy(),
            t_end=1e9,
            max_step=5e-3,
        )

    def run(self, seconds):
        stop = self.solver.t + seconds
        with np.errstate(all="ignore"):
            while self.solver.t < stop:
                self.solver.step()

    def follow(self):
        """Refresh the exporter and apply what changed."""
        delta = self.exporter.refresh()
        assert not delta.rebuilt, delta.reason
        return delta, apply(self.ps, delta, self.baseline)

    def gen(self, quantity):
        return getattr(self.ps.gen["GEN"], quantity)(self.solver.y, self.solver.v)


@pytest.fixture
def live():
    return Live()


def test_a_load_that_draws_more_power_is_followed(live):
    name, mrid = next(iter(live.sim.ids["loads"].items()))
    load = live.repo.from_mRID(mrid)
    before = live.gen("P_e").sum()
    live.run(0.5)

    load.p = load.p + 100.0
    live.repo.commit()
    _, messages = live.follow()
    live.run(2.0)

    assert messages == [f"load {name}: P set to {load.p:g}"]
    # The machines carry what the load asks for, plus what the network loses.
    assert live.gen("P_e").sum() - before == pytest.approx(100.0, rel=0.15)


def test_a_line_that_is_taken_out_is_followed(live):
    name = "420DAGALI-HAGAFOSS"
    mrid = live.sim.ids["lines"][name]
    live.run(0.5)

    for terminal in live.repo.query(L.Terminals).all():
        if terminal.ConductingEquipment.mRID == mrid:
            terminal.connected = False
    live.repo.commit()
    _, messages = live.follow()
    live.run(1.0)

    assert messages == [f"line {name} disconnected"]
    assert np.isfinite(live.gen("speed")).all()


def test_a_machine_set_to_another_power_moves_its_governor_by_the_unit_it_runs_in(live):
    """At rest a governor's power is ``(bias - speed)/R - D_t speed``, so after a
    step of the bias, the machine's power and speed are related by it."""
    name, mrid = next(iter(live.sim.ids["generators"].items()))
    machine = live.baseline.machines[name]
    gov = machine.gov
    assert gov.model == "TGOV1"
    par = live.ps.gov["TGOV1"].par
    r, d_t = par["R"][gov.index], par["D_t"][gov.index]
    speed_0 = live.gen("speed")[machine.index]
    live.run(0.5)

    synchronous = live.repo.from_mRID(mrid)
    synchronous.p = synchronous.p - 20.0  # the graph counts generation as negative
    live.repo.commit()
    delta, _ = live.follow()
    live.run(30.0)

    (power,) = [c for c in delta.changes if (c.name, c.column) == (name, "P")]
    step = (power.new - power.old) / machine.p_nom
    p_m = live.ps.gov["TGOV1"].output(live.solver.y, live.solver.v)[gov.index]
    speed = live.gen("speed")[machine.index]
    # P_m moved by the bias step, less what the speed gave back.
    moved = (p_m - machine.p_m) + (speed - speed_0) * (1 / r + d_t)
    assert step == pytest.approx(20.0 / machine.p_nom)
    assert moved == pytest.approx(step, rel=0.05)
