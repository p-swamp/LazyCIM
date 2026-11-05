"""``LiveTops.realtime`` builds the solver the way TOPS 0.6.1 takes its arguments.

TOPS 0.6.1 takes ``v0`` of a DAE solver by keyword only: a fifth positional
argument falls into ``*args`` and becomes ``t_end``. The solver then fails at
its first step, in the real-time thread, so the simulation never ran a frame.
The fake solver here has that signature, so the check needs no ``tops`` extra;
the real one runs in ``tests/integration/test_live_tops.py``.
"""

import numpy as np

from lazycim.sim import tops_live
from lazycim.sim.tops_live import LiveTops


class FakeSolver:
    """The signature of TOPS's ``EulerDAE``: ``v0`` and ``t_end`` by name."""

    def __init__(self, f, g_inv, t0, x0, *args, v0=None, t_end=np.inf, **kwargs):
        assert not args, f"positional arguments after x0 are taken as t_end: {args}"
        self.t, self.y, self.v, self.t_end, self.kwargs = t0, x0, v0, t_end, kwargs


class FakeRealTimeSimulator:
    def __init__(self, ps, dt, events=None, **options):
        self.options = options


class FakePs:
    def state_derivatives(self, *args):
        raise NotImplementedError

    def solve_algebraic(self, *args):
        raise NotImplementedError


class FakeTopsRealtime:
    RealTimeSimulator = FakeRealTimeSimulator


class Stub(LiveTops):
    """A ``LiveTops`` that holds only what ``realtime`` reads."""

    def __init__(self):
        self.ps, self.dt = FakePs(), 5e-3
        self.simulator = FakeSolverHolder()

    @property
    def time(self):
        return 0.0

    def _drain(self):
        pass

    def _pending(self):
        return []

    def _table(self, events, offset):
        return None


class FakeSolverHolder:
    sol = FakeSolver(None, None, 0, np.zeros(2), v0=np.ones(3))


def test_the_solver_of_a_real_time_simulation_is_given_its_voltages_by_name(
    monkeypatch,
):
    monkeypatch.setattr(tops_live, "import_module", lambda name: FakeTopsRealtime)

    rts = Stub().realtime(speed=20)

    assert rts.sol.v.tolist() == [1.0, 1.0, 1.0]
    assert rts.sol.t_end == np.inf
