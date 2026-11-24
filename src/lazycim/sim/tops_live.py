"""Apply what a refresh changed in the graph to a TOPS system that is running.

A :class:`~lazycim.sim.SimDelta` says which values of the model moved. Most of
them have an event in TOPS, which :func:`apply` triggers by name; a machine's
voltage and power have none, so they move the bias of its controllers. What
neither can follow is reported, never dropped.

:func:`apply` reads TOPS only through the ``ps`` it is given. :class:`LiveTops`
builds and steps the system itself, and imports TOPS only when it is made, so
this module imports without the ``tops`` extra.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from copy import deepcopy
from dataclasses import dataclass, field
from importlib import import_module
from typing import TYPE_CHECKING, Any

import numpy as np

from lazycim import F, L
from lazycim.sim import topology
from lazycim.sim.base import SimModel

if TYPE_CHECKING:
    from collections.abc import Iterable

    from lazycim.repository import CIMRepository
    from lazycim.sim.base import Exporter, RowChange, SimDelta

#: What an event can act on, per component of ``SimModel.ids``: the TOPS
#: category and model of its events, what to call it, and the events it has.
_ACTORS = {
    "lines": ("lines", "Line", "line", ("connect", "disconnect")),
    "transformers": ("trafos", "Trafo", "transformer", ("connect", "disconnect")),
    "switches": ("switches", "Switch", "switch", ("open", "close")),
    "loads": ("loads", "Load", "load", ("set_power",)),
}

#: Per component, the TOPS category and model of its events, and what to call it.
_BRANCHES = {
    "lines": ("lines", "Line", "line"),
    "transformers": ("trafos", "Trafo", "transformer"),
}
#: The component of ``SimModel.ids`` that a key of the TOPS model holds, where they differ.
_IDS_OF = {"pll": "plls"}

_PAST = {
    "connect": "connected",
    "disconnect": "disconnected",
    "open": "opened",
    "close": "closed",
}


@dataclass(frozen=True)
class Slot:
    """The ``bias`` input of one machine's controller, as the system was built.

    Attributes
    ----------
    model : str
        The TOPS model of the controller, such as ``"TGOV1"``.
    index : int
        The controller's position in that model.
    bias : float
        Its ``bias`` when the system was initialised.
    gain : float | None
        How much the output moves per unit of bias, in per unit of the machine
        at its settled speed; ``None`` for a model whose response is unknown.
    """

    model: str
    index: int
    bias: float
    gain: float | None = None


@dataclass(frozen=True)
class Machine:
    """One machine as the system was built: where it was, and how to move it.

    Attributes
    ----------
    index : int
        The machine's position in TOPS's ``GEN``.
    p, v : float
        The active power (MW) and the voltage (pu) the model was built with.
    p_nom : float
        The machine's nominal power, which its per-unit power is on.
    p_m : float
        Its mechanical power input at the start, for a machine with no governor.
    avr, gov : Slot | None
        Its exciter and its governor, when it has them.
    """

    index: int
    p: float
    v: float
    p_nom: float
    p_m: float
    avr: Slot | None = None
    gov: Slot | None = None


@dataclass(frozen=True)
class Baseline:
    """What a TOPS system started from, so that a value is set, not nudged.

    A machine's voltage and power are applied as the difference from these, so
    applying a change twice, or after a missed one, ends in the same place.
    """

    machines: dict[str, Machine]

    @classmethod
    def capture(cls, ps: Any, sim: SimModel) -> Baseline:
        """Read the start of the system ``ps`` that was built from ``sim``.

        Call it once, right after the system is initialised.
        """
        mdls = ps.dyn_mdls_dict
        gen = mdls["gen"]["GEN"]
        header, *rows = sim.model["generators"]["GEN"]
        names = list(gen.par["name"])
        p_nom = gen.P_nom(ps.x0, ps.v0)
        p_m = gen.P_m(ps.x0, ps.v0)
        controllers = {
            group: _controllers(
                ps, sim, group, p_nom_of=dict(zip(names, p_nom, strict=True))
            )
            for group in ("avr", "gov")
        }

        machines = {}
        for row in rows:
            values = dict(zip(header, row, strict=False))
            name, i = values["name"], names.index(values["name"])
            machines[name] = Machine(
                index=i,
                p=values["P"],
                v=values["V"],
                p_nom=float(p_nom[i]),
                p_m=float(p_m[i]),
                avr=controllers["avr"].get(name),
                gov=controllers["gov"].get(name),
            )
        return cls(machines)


def _controllers(
    ps: Any, sim: SimModel, group: str, *, p_nom_of: dict[str, float]
) -> dict[str, Slot]:
    """The slot of each machine's controller in ``group``, by machine name."""
    slots = {}
    for model, table in sim.model.get(group, {}).items():
        header, *rows = table
        mdl = ps.dyn_mdls_dict[group][model]
        names = list(mdl.par["name"])
        bias = mdl.bias(ps.x0, ps.v0)
        for row in rows:
            values = dict(zip(header, row, strict=False))
            i = names.index(values["name"])
            gain = (
                1.0
                if group == "avr"
                else _governor_gain(mdl, model, i, p_nom_of[values["gen"]])
            )
            slots[values["gen"]] = Slot(model, i, float(bias[i]), gain)
    return slots


def _governor_gain(mdl: Any, model: str, i: int, p_nom: float) -> float | None:
    """The bias a governor needs per unit of power, once its speed has settled.

    Read off each model's blocks in TOPS 0.6, where power follows the bias by
    ``1/R`` for TGOV1, by ``A_t/R`` for HYGOV (its gate follows
    ``(bias - speed)/R`` and the turbine gain is ``A_t``), and by ``P_N`` over
    the machine's power for IEESGO, whose chain has unit gain. The bias per
    unit of power is the inverse of each.
    """
    par = mdl.par
    if model == "TGOV1":
        return float(par["R"][i])
    if model == "HYGOV":
        return float(par["R"][i] / par["A_t"][i])
    if model == "IEESGO":
        return float(p_nom / par["P_N"][i]) if par["P_N"][i] else 1.0
    return None


def apply(
    ps: Any,
    delta: SimDelta,
    baseline: Baseline,
    left_out: dict[str, set[str]] | None = None,
) -> list[str]:
    """Bring the running system ``ps`` to what ``delta`` says.

    Parameters
    ----------
    ps : PowerSystemModel
        The TOPS system, initialised and possibly running.
    delta : SimDelta
        What a refresh changed.
    baseline : Baseline
        The system's start, from :meth:`Baseline.capture`.
    left_out : dict[str, set[str]] | None
        Rows of the model the system was built without, by component of
        ``SimModel.ids``, as :attr:`LiveTops.left_out` holds them: a change to
        one is reported and not applied.

    Returns
    -------
    list[str]
        One line for each change: what was done, or why it was not. A delta
        that was ``rebuilt`` is not applied at all: its structure changed, so
        the system has to be built again.
    """
    if delta.rebuilt:
        return [f"not applied: the model has to be built again ({delta.reason})"]
    left_out = left_out or {}
    lines = []
    for change in delta.changes:
        component = change.component.partition("/")[0]
        if change.name in left_out.get(_IDS_OF.get(component, component), ()):
            lines.append(
                f"{change.component} {change.name}: {change.column} "
                "is in a part the simulation left out"
            )
        else:
            lines += _apply_one(ps, baseline, change)
    return lines


def _apply_one(ps: Any, baseline: Baseline, change: RowChange) -> list[str]:
    component, column = change.component, change.column
    if component in _BRANCHES and column == "connected":
        category, model, kind = _BRANCHES[component]
        return [
            _event(
                ps,
                category,
                model,
                kind,
                change.name,
                "connect" if change.new else "disconnect",
            )
        ]
    if component == "switches/Switch" and column == "closed":
        return [
            _event(
                ps,
                "switches",
                "Switch",
                "switch",
                change.name,
                "close" if change.new else "open",
            )
        ]
    if component == "loads" and column in ("P", "Q"):
        ps.apply_event(
            "loads", "Load", change.name, "set_power", **{column: change.new}
        )
        return [f"load {change.name}: {column} set to {change.new:g}"]
    if component == "generators/GEN" and column in ("V", "P"):
        return [_machine(ps, baseline, change)]
    if component == "vsc/VSC" and column in ("P_setp", "Q_setp"):
        return [_converter(ps, change)]
    return [
        f"{component} {change.name}: {column} {change.old} -> {change.new} is not followed live"
    ]


def _event(
    ps: Any, category: str, model: str, kind: str, name: str, action: str
) -> str:
    ps.apply_event(category, model, name, action)
    return f"{kind} {name} {_PAST[action]}"


def _converter(ps: Any, change: RowChange) -> str:
    """Move a converter's power setpoint, the input its controller follows."""
    mdl = ps.dyn_mdls_dict.get("vsc", {}).get("VSC")
    names = list(mdl.par["name"]) if mdl is not None else []
    if change.name not in names:
        return f"{change.component} {change.name} is not in the simulation"
    mdl.set_input(change.column, change.new, names.index(change.name))
    return f"converter {change.name}: {change.column} set to {change.new:g}"


def _machine(ps: Any, baseline: Baseline, change: RowChange) -> str:
    """Move a machine's voltage or power by moving its controllers' bias."""
    machine = baseline.machines.get(change.name)
    if machine is None:
        return f"{change.component} {change.name} is not in the simulation"
    mdls = ps.dyn_mdls_dict
    said = f"machine {change.name}: {change.column} set to {change.new:g}"

    if change.column == "V":
        if machine.avr is None:
            return f"machine {change.name}: V is not followed live, it has no exciter"
        slot = machine.avr
        mdls["avr"][slot.model].set_input(
            "bias", slot.bias + (change.new - machine.v), slot.index
        )
        return said

    step = (change.new - machine.p) / machine.p_nom
    if machine.gov is None:
        mdls["gen"]["GEN"].set_input("P_m", machine.p_m + step, machine.index)
        return said
    slot = machine.gov
    if slot.gain is None:
        return (
            f"machine {change.name}: P is not followed live, "
            f"its governor {slot.model} has no set-point"
        )
    mdls["gov"][slot.model].set_input("bias", slot.bias + slot.gain * step, slot.index)
    return said


@dataclass(frozen=True)
class Event:
    """Something to do to a CIM object at a time, as the simulation clock reads it.

    Attributes
    ----------
    t : float
        When, in seconds.
    mrid : str
        The object the event acts on.
    action : str
        A TOPS event of that object: ``connect`` or ``disconnect`` for a line or
        transformer, ``open`` or ``close`` for a switch, ``set_power`` for a load.
    kwargs : dict[str, Any]
        Its arguments, such as ``{"P": 60.0}``.
    """

    t: float
    mrid: str
    action: str
    kwargs: dict[str, Any] = field(default_factory=dict)


def target(ids: dict[str, dict[str, str]], mrid: str) -> tuple[str, str, str] | None:
    """The TOPS ``(category, model, unit)`` of a CIM object, or ``None``.

    Only what an event can act on has one: lines, transformers, switches and
    loads.
    """
    for component, (category, model, _, _) in _ACTORS.items():
        for name, found in ids.get(component, {}).items():
            if found == mrid:
                return category, model, name
    return None


def resolve_events(ids: dict[str, dict[str, str]], table: Any) -> list[Event]:
    """Read an event table that names CIM objects.

    Parameters
    ----------
    ids : dict[str, dict[str, str]]
        :attr:`SimModel.ids <lazycim.sim.SimModel.ids>`, to find each object.
    table : list[list] | pandas.DataFrame | None
        A header row, then a row per event, with the columns ``t``, ``object``
        (a name or an mRID) and ``action``, and optionally ``kwargs``.

    Returns
    -------
    list[Event]
        The events in the order of their time; equal times keep their order.

    Raises
    ------
    ValueError
        For a table without those columns, an object that is not in the
        simulation or whose name two objects share, and an action its kind of
        object has no event for.
    """
    if table is None:
        return []
    if hasattr(table, "columns"):
        header, rows = list(table.columns), table.values.tolist()
    else:
        header, rows = (list(table[0]), table[1:]) if table else ([], [])
    if not {"t", "object", "action"} <= set(header):
        raise ValueError("an event table needs t, object and action")

    events = []
    for row in rows:
        values = dict(zip(header, row, strict=False))
        mrid, name, kind, allowed = _find(ids, values["object"])
        if values["action"] not in allowed:
            raise ValueError(f"{kind} {name} has no event {values['action']!r}")
        extra = values.get("kwargs")
        kwargs = dict(extra) if isinstance(extra, dict) else {}
        events.append(Event(float(values["t"]), mrid, values["action"], kwargs))
    return sorted(events, key=lambda event: event.t)


def _find(ids: dict[str, dict[str, str]], wanted: str) -> tuple[str, str, str, tuple]:
    """The mRID, name, kind and events of the object an event table calls ``wanted``."""
    found = []
    for component, (_, _, kind, allowed) in _ACTORS.items():
        for name, mrid in ids.get(component, {}).items():
            if wanted == mrid:
                return mrid, name, kind, allowed
            if wanted == name:
                found.append((mrid, name, kind, allowed))
    if not found:
        raise ValueError(f"no object {wanted!r} that an event can act on")
    if len(found) > 1:
        kinds = " and a ".join(entry[2] for entry in found)
        raise ValueError(f"{wanted!r} names a {kinds}: give its mRID")
    return found[0]


def cim_change(
    ids: dict[str, dict[str, str]], event: Event
) -> tuple[str, str, bool, float] | None:
    """What an event says about the graph, or ``None`` when it says nothing.

    Only the state of a switch or of a line or transformer is in the graph; a
    load step is a disturbance of the simulation alone.

    Returns
    -------
    tuple[str, str, bool, float] | None
        The mRID, the property (``Switch.open`` for a switch,
        ``ACDCTerminal.connected`` for a line or transformer, whose terminal the
        caller picks), its new value and the time.
    """
    if (
        event.action in ("open", "close")
        and event.mrid in ids.get("switches", {}).values()
    ):
        return event.mrid, "Switch.open", event.action == "open", event.t
    branches = {*ids.get("lines", {}).values(), *ids.get("transformers", {}).values()}
    if event.action in ("connect", "disconnect") and event.mrid in branches:
        return event.mrid, "ACDCTerminal.connected", event.action == "connect", event.t
    return None


def permanent_limit(limits: Iterable[tuple[float, float | None]]) -> float | None:
    """The current limit a terminal can carry for ever, of those it has.

    Parameters
    ----------
    limits : Iterable[tuple[float, float | None]]
        Each limit's value in A and its acceptable duration in s, ``None`` when
        it has none.

    Returns
    -------
    float | None
        The limit with no acceptable duration, which holds for ever; without
        one, the limit with the longest. The lowest value among equals, and
        ``None`` for no limit.
    """

    def rank(limit: tuple[float, float | None]) -> tuple[float, ...]:
        amps, duration = limit
        return (0, amps) if duration is None else (1, -duration, amps)

    return min(limits, key=rank)[0] if (limits := list(limits)) else None


#: What a current can be read on, per component of ``SimModel.ids``: the TOPS
#: category and model.
_CURRENTS = {
    "lines": ("lines", "Line"),
    "transformers": ("trafos", "Trafo"),
    "switches": ("switches", "Switch"),
}


@dataclass(frozen=True)
class Snapshot:
    """The simulation at one instant, every reading at once.

    Each array runs along the list of mRIDs beside it.

    Attributes
    ----------
    time : float
        The simulated time, in seconds.
    buses : list[str]
        The mRID of the node each bus is named after.
    v_kv, angle_deg : numpy.ndarray
        Each bus's voltage, in kV and degrees.
    f_hz : numpy.ndarray | None
        Each bus's frequency, in Hz; ``None`` without PLLs.
    branches : list[str]
        The mRIDs of the lines, then the transformers, then the switches.
    i_from_a, i_to_a : numpy.ndarray
        Each branch's complex current at its first and second end, in A.
    """

    time: float
    buses: list[str]
    v_kv: np.ndarray
    angle_deg: np.ndarray
    f_hz: np.ndarray | None
    branches: list[str]
    i_from_a: np.ndarray
    i_to_a: np.ndarray


@dataclass(frozen=True)
class Built:
    """What :class:`LiveTops` built a TOPS system from, so another process can build it too.

    Plain data, so it pickles: hand ``model`` to ``PowerSystemModel``, call
    ``init_dyn_sim``, then ``apply_event(*event)`` for each of ``events``, and
    the system is the one :class:`LiveTops` runs.

    Attributes
    ----------
    model : dict[str, Any]
        The TOPS model dict: the exporter's, less what is left out and with the
        branches in service that join a part built at once and cut off again.
    events : list[tuple[str, str, str, str]]
        ``(category, model, unit, action)`` of each event to apply right after
        the initialisation, such as ``("switches", "Switch", "BX1", "open")``.
    """

    model: dict[str, Any]
    events: list[tuple[str, str, str, str]] = field(default_factory=list)


#: Each branch table of a TOPS model: where it is, its component of
#: ``SimModel.ids``, the column that puts it in service, and the event that
#: takes it out.
_BRANCH_TABLES = (
    (("lines",), "lines", "connected", ("lines", "Line", "disconnect")),
    (("transformers",), "transformers", "connected", ("trafos", "Trafo", "disconnect")),
    (("switches", "Switch"), "switches", "closed", ("switches", "Switch", "open")),
)
_INJECTIONS = (("loads",), ("shunts",), ("generators", "GEN"), ("vsc", "VSC"))


def _table(model: dict[str, Any], path: tuple[str, ...]) -> list[list[Any]]:
    value: Any = model
    for key in path:
        value = value.get(key, {}) if isinstance(value, dict) else {}
    return value if isinstance(value, list) else []


def buildable(
    model: dict[str, Any], dead: Iterable[str]
) -> tuple[Built, dict[str, set[str]]]:
    """A model TOPS can initialise, from one with parts the slack bus cannot reach.

    TOPS's load flow solves one grid joined to its slack bus. The buses ``dead``
    are cut off from it; once running, TOPS goes on with a part cut off, as an
    island. So each part, the buses ``dead`` joined by any branch in or out of
    service, is

    - built, when nothing in it draws or makes power (no load, shunt or
      machine): one branch to the grid, and those within the part needed to
      reach every bus of it, are put in service, and taken out again at once by
      :attr:`Built.events`. With no flow through the part, that costs no
      transient but what its lines charge. One branch, not all, so that no loop
      through the part is closed: a bay between two breakers would carry the
      flow of the line beside it.
    - left out, otherwise, with what is on it (:func:`~lazycim.sim.tops.drop_unreachable`),
      and when nothing joins it to the grid.

    Parameters
    ----------
    model : dict[str, Any]
        A TOPS model dict; it is not changed.
    dead : Iterable[str]
        The buses cut off, ``sim.ids["de_energised"]``. Those the model does
        not hold are nothing to build.

    Returns
    -------
    tuple[Built, dict[str, set[str]]]
        What to build, and the rows left out by component of ``SimModel.ids``.
    """
    from lazycim.sim.tops import drop_unreachable

    model = deepcopy(model)
    buses = {row[0] for row in model.get("buses", [[]])[1:]}
    dead = set(dead) & buses
    if not dead:
        return Built(model), {}

    branches = []  # (sort key, row, its in-service column, event, a, b)
    for path, component, column, (category, mdl, action) in _BRANCH_TABLES:
        table = _table(model, path)
        if not table:
            continue
        header = table[0]
        at, a, b = (
            header.index(column),
            header.index("from_bus"),
            header.index("to_bus"),
        )
        for row in table[1:]:
            event = (category, mdl, row[0], action)
            branches.append(((component, row[0]), row, at, event, row[a], row[b]))
    branches.sort(key=lambda branch: branch[0])

    injected: set[str] = set()
    for path in _INJECTIONS:
        table = _table(model, path)
        if table:
            at = table[0].index("bus")
            injected.update(row[at] for row in table[1:])

    within = [(x, y) for *_, x, y in branches if x in dead and y in dead]
    parts: list[set[str]] = []
    for bus in sorted(dead):
        if not any(bus in part for part in parts):
            parts.append(topology.reachable(bus, within))

    left: set[str] = set()
    events: list[tuple[str, str, str, str]] = []
    for part in parts:
        ties = [b for b in branches if (b[4] in part) != (b[5] in part)]
        if part & injected or not ties:
            left |= part
            continue
        _, row, at, event, x, y = ties[0]
        row[at] = True
        events.append(event)
        reached = {x if x in part else y}
        inside = [b for b in branches if b[4] in part and b[5] in part]
        grown = True
        while grown:
            grown = False
            for _, row, at, event, x, y in inside:
                if (x in reached) == (y in reached):
                    continue
                reached |= {x, y}
                grown = True
                if not row[at]:
                    row[at] = True
                    events.append(event)

    left_out = drop_unreachable(model, left) if left else {}
    return Built(model, events), left_out


class _Submitting:
    """A system whose events go to a real-time simulation, which applies them between frames.

    The simulation runs in a thread of its own, so an event written to the system
    from here would race with its steps. :func:`apply` only needs the model
    dictionary and ``apply_event``.
    """

    def __init__(self, ps: Any, simulator: Any):
        self.dyn_mdls_dict = ps.dyn_mdls_dict
        self.apply_event = simulator.submit


class LiveTops:
    """A TOPS simulation of the graph that goes on when the graph changes.

    The graph is exported and the system built and initialised; the simulation
    steps from there. :meth:`follow` reads what changed in the graph and applies
    it to the running system, or builds the system again, at steady state, when
    the change is more than a running one can absorb; the time goes on either way.

    A part of the grid cut off from the slack bus while the simulation runs is
    an island of the running system, which TOPS goes on with: the exporter keeps
    it (``unreachable="keep"``), so the branch that cut it off is a change like
    any other. A part cut off when the system is built is built and cut off
    again at once when nothing in it draws or makes power, and left out
    otherwise (see :func:`buildable`); bringing a part that was left out back
    builds the system again.

    Parameters
    ----------
    exporter : Exporter
        A TOPS exporter, built or not. One not built yet is told to keep what
        the slack bus cannot reach, unless it was told otherwise; one built
        already is taken as it is, and ``unreachable="drop"`` builds the system
        again for every part cut off or brought back, as before.
    dt : float
        The time step, in seconds.
    events : list | pandas.DataFrame | None
        Events that name CIM objects, as :func:`resolve_events` reads them.

    Attributes
    ----------
    sim : SimModel
        What the exporter last built, kept up to date by :meth:`follow`.
    ps : PowerSystemModel
        The TOPS system that is running.
    simulator : Simulator
        TOPS's simulator over :attr:`ps`; a ``RealTimeSimulator`` after :meth:`realtime`.
    baseline : Baseline
        Where :attr:`ps` started, which :meth:`follow` applies changes against.
    built : Built
        What :attr:`ps` was built from: the model, less what is left out, and
        the events applied right after the initialisation.
    left_out : dict[str, set[str]]
        The rows of :attr:`sim` that :attr:`ps` does not hold, by component of
        ``SimModel.ids``: a part cut off when the system was built, with
        something in it that draws or makes power. Their readings are ``nan``,
        and a command or event on them is refused.
    """

    def __init__(self, exporter: Exporter, *, dt: float = 5e-3, events: Any = None):
        self.exporter = exporter
        self.dt = dt
        if exporter.sim is None:
            exporter.options.setdefault("unreachable", "keep")
        self.sim = exporter.sim if exporter.sim is not None else exporter.build()
        self._offset = 0.0
        #: Why the system has to be built again, once a refresh says so.
        self._stale: str | None = None
        #: Where things sit in the arrays of :attr:`ps`, built when first read.
        self._index: dict[str, dict[str, int]] | None = None
        self._limit_cache: dict[tuple[str, int], float] | None = None
        #: What the simulation did to the graph and :meth:`cim_changes` has not
        #: handed over, how many of the scheduled events that covers, and the
        #: commands a real-time simulation has not yet applied (frame, event, change).
        self._log: list[tuple[str, str, bool, float]] = []
        self._seen = 0
        self._unconfirmed: list[tuple[int, tuple, tuple[str, str, bool, float]]] = []
        self.built, self.left_out = self._buildable()
        self.ps, self.baseline, self.simulator, self._rows, _ = self._build(
            resolve_events(self.sim.ids, events), self.built, self.left_out
        )

    @classmethod
    def from_repo(
        cls,
        repo: CIMRepository,
        *,
        dt: float = 5e-3,
        events: Any = None,
        **export_options: Any,
    ) -> LiveTops:
        """Export ``repo`` with ``export_options`` (see the TOPS exporter) and simulate it.

        ``unreachable`` is ``"keep"`` unless the options say otherwise.
        """
        from lazycim.sim import get_exporter

        export_options.setdefault("unreachable", "keep")
        return cls(get_exporter("tops", repo, **export_options), dt=dt, events=events)

    @classmethod
    def from_exporter(
        cls, exporter: Exporter, *, dt: float = 5e-3, events: Any = None
    ) -> LiveTops:
        """Simulate what ``exporter`` has built, or builds now."""
        return cls(exporter, dt=dt, events=events)

    @property
    def time(self) -> float:
        """The simulated time, in seconds, which a new build does not start over."""
        return self._offset + float(self.simulator.sol.t)

    def step(self, n: int = 1) -> None:
        """Advance ``n`` time steps."""
        if self._running:
            raise RuntimeError(
                "the real-time simulation is running: stop it to step by hand"
            )
        for _ in range(n):
            self.simulator.make_simulation_step()

    def events(self, table: Any) -> None:
        """Schedule events that name CIM objects, at times of :attr:`time`.

        See :func:`resolve_events` for the table. The events already scheduled
        and still to come are kept.
        """
        given = resolve_events(self.sim.ids, table)
        for event in given:
            unit = target(self.sim.ids, event.mrid)
            if unit is not None and not self._holds(event.mrid):
                raise ValueError(
                    f"{unit[2]} is in a part the simulation left out: "
                    "it has no event until the part is back"
                )
        self._schedule([*self._pending(), *given])

    def follow(self) -> list[str]:
        """Bring the simulation to what the graph says now.

        Returns
        -------
        list[str]
            What was done, one line for each change; see :func:`apply`.

        Raises
        ------
        RuntimeError
            When the system has to be built again while a real-time simulation is
            running: the change cannot be absorbed, or a part left out is back.
            Stop it, and :meth:`follow` builds the system.
        SimExportError
            When the graph holds something the exporter cannot represent. The
            simulation goes on as it was.
        """
        if self._stale is None:
            delta = self.exporter.refresh()
            if delta.rebuilt:
                self._stale = delta.reason
            elif self._left_out_is_back():
                self._stale = "a part left out at build is reconnected"
            else:
                running = self._running
                target = _Submitting(self.ps, self.simulator) if running else self.ps
                return apply(target, delta, self.baseline, self.left_out)
        return self._rebuild()

    def realtime(self, **options: Any) -> Any:
        """A TOPS ``RealTimeSimulator`` that goes on from where the simulation is.

        It becomes :attr:`simulator`; start it with ``start()``. While it runs,
        :meth:`follow` hands it the changes as submitted events, and cannot build
        the system again.

        Parameters
        ----------
        **options : Any
            Its arguments, such as ``rate`` and ``speed``.
        """
        self._drain()
        pending, time, sol = self._pending(), self.time, self.simulator.sol
        rts = import_module("tops.realtime").RealTimeSimulator(
            self.ps, dt=self.dt, events=self._table(pending, time), **options
        )
        # It starts from the state of the power flow; go on from this one.
        rts.sol = type(sol)(
            self.ps.state_derivatives,
            self.ps.solve_algebraic,
            0,
            sol.y.copy(),
            v0=sol.v.copy(),
            max_step=self.dt,
            first_step=self.dt,
        )
        rts.x, rts.t = rts.sol.y, rts.sol.t
        self._offset, self.simulator, self._rows = time, rts, pending
        self._seen = 0
        return rts

    # -- reading by CIM object ---------------------------------------------

    def voltage(self, ref: Any) -> tuple[float, float]:
        """A bus's voltage magnitude (kV) and angle (degrees).

        Parameters
        ----------
        ref : Any
            A connectivity node or terminal, as an object or its mRID: the bus
            it belongs to is read.

        Returns
        -------
        tuple[float, float]
            ``nan`` for both when the bus is left out of the running system. A
            bus cut off from the slack bus that is in it reads what TOPS solves
            there: an island's voltage, or 0 for a bus with nothing left on it.

        Raises
        ------
        KeyError
            If ``ref`` is no node or terminal of the simulation.
        """
        bus = self._bus(ref)
        if bus is None:
            return float("nan"), float("nan")
        i = self._maps()["buses"][bus]
        v = self.simulator.sol.v[i]
        return float(abs(v) * self.ps.buses["V_n"][i]), float(np.degrees(np.angle(v)))

    def frequency(self, ref: Any) -> float:
        """A bus's frequency in Hz, as its PLL measures it.

        Raises
        ------
        ValueError
            Without PLLs; export with ``plls=True``.
        KeyError
            If ``ref`` is no node or terminal of the simulation.
        """
        if "plls" not in self.sim.ids:
            raise ValueError("a frequency needs PLLs: export with plls=True")
        bus = self._bus(ref)
        if bus is None:
            return float("nan")
        sol = self.simulator.sol
        deviation = self.ps.pll["PLL1"].freq_est(sol.y, sol.v)[
            self._maps()["plls"][bus]
        ]
        return float(self.ps.f_n * (1.0 + deviation))

    def current(self, ref: Any, end: int = 1) -> complex:
        """The current into a line, transformer or switch at one of its ends, in A.

        Parameters
        ----------
        ref : Any
            The branch as an object, its mRID or its name in the model.
        end : int
            1 or 2. A switch has no second end in TOPS; its current there is
            the first reversed.

        Raises
        ------
        ValueError
            For an ``end`` other than 1 or 2.
        KeyError
            If ``ref`` is no branch of the simulation, or one left out of it.
        """
        if end not in (1, 2):
            raise ValueError(f"end is 1 or 2, not {end!r}")
        component, name = self._branch(ref, running=True)
        category, model = _CURRENTS[component]
        mdl = self.ps.dyn_mdls_dict[category][model]
        i = self._maps()[component][name]
        sol = self.simulator.sol
        if component == "switches":
            amps = mdl.I_from(sol.y, sol.v)[i] * (-1 if end == 2 else 1)
        else:
            amps = (mdl.I_from if end == 1 else mdl.I_to)(sol.y, sol.v)[i]
        return complex(amps * 1000.0)

    def snapshot(self) -> Snapshot:
        """Every voltage, frequency and current at this instant."""
        ids, ps, sol = self.sim.ids, self.ps, self.simulator.sol
        names = list(ps.buses["name"])
        v = np.asarray(sol.v)
        f_hz = None
        if "plls" in ids:
            pll = ps.pll["PLL1"]
            order = [self._maps()["plls"][name] for name in names]
            f_hz = ps.f_n * (1.0 + pll.freq_est(sol.y, sol.v)[order])
        branches, i_from, i_to = [], [], []
        for component, (category, model) in _CURRENTS.items():
            mdl = ps.dyn_mdls_dict.get(category, {}).get(model)
            if mdl is None:
                continue
            branches += [ids[component][name] for name in mdl.par["name"]]
            first = mdl.I_from(sol.y, sol.v) * 1000.0
            i_from.append(first)
            i_to.append(
                -first if component == "switches" else mdl.I_to(sol.y, sol.v) * 1000.0
            )
        return Snapshot(
            self.time,
            [ids["buses"][name] for name in names],
            np.abs(v) * np.asarray(ps.buses["V_n"]),
            np.degrees(np.angle(v)),
            f_hz,
            branches,
            np.concatenate(i_from) if i_from else np.empty(0, complex),
            np.concatenate(i_to) if i_to else np.empty(0, complex),
        )

    # -- what the graph knows about a branch -------------------------------

    def limit(self, ref: Any, end: int = 1) -> float | None:
        """The current a line or transformer end can carry for ever, in A.

        It is the end's :func:`permanent_limit`, read from the graph once for
        each system the simulation builds.

        Parameters
        ----------
        ref : Any
            The branch as an object, its mRID or its name in the model.
        end : int
            1 or 2.

        Returns
        -------
        float | None
            ``None`` when the end has no current limit.

        Raises
        ------
        ValueError
            For an ``end`` other than 1 or 2.
        KeyError
            If ``ref`` is no branch of the simulation.
        """
        if end not in (1, 2):
            raise ValueError(f"end is 1 or 2, not {end!r}")
        component, name = self._branch(ref)
        return self._limits().get((self.sim.ids[component][name], end))

    def breakers_isolating(self, ref: Any, end: int = 1) -> list[str]:
        """The breakers that cut a line or transformer off at one end.

        It reads the graph, as :func:`lazycim.sim.topology.breakers_isolating`
        does: a switch that a command opened in the simulation but not in the
        graph is still closed to it.

        Returns
        -------
        list[str]
            The breakers' mRIDs, sorted; they are what :meth:`open` takes.

        Raises
        ------
        ValueError
            If the branch has no terminal numbered ``end``.
        KeyError
            If ``ref`` is no branch of the simulation.
        """
        component, name = self._branch(ref)
        mrid = self.sim.ids[component][name]
        return topology.breakers_isolating(self.exporter.repo, mrid, end)

    def _limits(self) -> dict[tuple[str, int], float]:
        """Each equipment end's permanent limit, as ``{(mRID, end): amperes}``."""
        if self._limit_cache is None:
            repo = self.exporter.repo
            terminals = topology.terminal_table(repo)
            ends = dict(
                zip(
                    terminals["terminal"],
                    zip(terminals["equipment"], terminals["sequence"], strict=True),
                    strict=True,
                )
            )
            table = repo.query(L.CurrentLimit).to_dataframe(
                value=F.value,
                terminal=F.OperationalLimitSet.Terminal.mRID,
                duration=F.OperationalLimitType.acceptableDuration,
            )
            found: dict[tuple[str, int], list[tuple[float, float | None]]] = {}
            for terminal, amps, duration in zip(
                table.get("terminal", ()),
                table.get("value", ()),
                table.get("duration", ()),
                strict=True,
            ):
                # A limit with no terminal or no type has an empty list in its
                # cell, and one with no duration has None or NaN.
                if isinstance(terminal, str) and terminal in ends:
                    seconds = (
                        duration
                        if isinstance(duration, int | float)
                        and not math.isnan(duration)
                        else None
                    )
                    found.setdefault(ends[terminal], []).append((amps, seconds))
            self._limit_cache = {
                end: amps
                for end, limits in found.items()
                if (amps := permanent_limit(limits)) is not None
            }
        return self._limit_cache

    # -- steering by CIM object --------------------------------------------

    def is_open(self, ref: Any) -> bool:
        """Whether a switch is open in the simulation.

        While a real-time simulation runs, a command it has not applied yet is
        not seen.

        Raises
        ------
        KeyError
            If ``ref`` is no switch of the simulation, or one left out of it.
        """
        name, _ = self._switch(ref)
        mdl = self.ps.dyn_mdls_dict["switches"]["Switch"]
        return not bool(mdl.connected[self._maps()["switches"][name]])

    def open(self, ref: Any) -> bool:
        """Open a switch, now, or at the next frame of a real-time simulation.

        The graph is not written: :meth:`cim_changes` says what to write.

        Returns
        -------
        bool
            Whether the switch was closed; opening an open one does nothing.
        """
        return self._command(ref, "open")

    def close(self, ref: Any) -> bool:
        """Close a switch; see :meth:`open`."""
        return self._command(ref, "close")

    def cim_changes(self) -> list[tuple[str, str, bool, float]]:
        """What the simulation did to the state of the grid since the last call.

        That is, the switches opened or closed by :meth:`open` and :meth:`close`,
        and the switches, lines and transformers its scheduled events opened,
        closed, disconnected or connected. It is for the caller to write the
        ones it wants into the graph; what :meth:`follow` read from the graph
        is not here, and a load step is no change of the graph (see
        :func:`cim_change`).

        A command that a real-time simulation has been handed counts once a
        frame has run since, and not if the simulation rejected it.

        Returns
        -------
        list[tuple[str, str, bool, float]]
            ``(mRID, property, value, time)``, in the order of their time.
        """
        self._drain()
        if self._unconfirmed:
            frame = getattr(self.simulator, "frame", 0)
            rejected = [event for event, _ in getattr(self.simulator, "rejected", [])]
            waiting = []
            for sent, event, change in self._unconfirmed:
                if frame <= sent:
                    waiting.append((sent, event, change))
                elif event not in rejected:
                    self._log.append(change)
            self._unconfirmed = waiting
        changes, self._log = sorted(self._log, key=lambda change: change[3]), []
        return changes

    def _command(self, ref: Any, action: str) -> bool:
        name, mrid = self._switch(ref)
        if self.is_open(mrid) == (action == "open"):
            return False
        change = cim_change(self.sim.ids, Event(self.time, mrid, action))
        assert change is not None  # a switch's open and close are always in the graph
        if self._running:
            self.simulator.submit("switches", "Switch", name, action)
            event: tuple[Any, ...] = ("switches", "Switch", name, action, {})
            self._unconfirmed.append((self.simulator.frame, event, change))
        else:
            self.ps.apply_event("switches", "Switch", name, action)
            self._log.append(change)
        return True

    def _switch(self, ref: Any) -> tuple[str, str]:
        """The name and mRID of the switch ``ref`` is."""
        wanted = getattr(ref, "mRID", ref)
        found = [
            (name, mrid)
            for name, mrid in self.sim.ids.get("switches", {}).items()
            if wanted in (name, mrid)
        ]
        if len(found) != 1:
            raise KeyError(f"{wanted!r} is no switch of the simulation")
        if found[0][0] in self.left_out.get("switches", ()):
            raise KeyError(f"{wanted!r} is in a part the simulation left out")
        return found[0]

    def _drain(self) -> None:
        """Move the scheduled events that have fired into the log of changes."""
        done = self.simulator.events._next
        for event in self._rows[self._seen : done]:
            change = cim_change(self.sim.ids, event)
            if change is not None:
                self._log.append(change)
        self._seen = done

    def _maps(self) -> dict[str, dict[str, int]]:
        """Where each bus, PLL and branch sits in TOPS's arrays, found once per system."""
        if self._index is None:
            ps = self.ps
            self._index = {
                "buses": {name: i for i, name in enumerate(ps.buses["name"])},
                "plls": (
                    {bus: i for i, bus in enumerate(ps.pll["PLL1"].par["bus"])}
                    if "plls" in self.sim.ids
                    else {}
                ),
            }
            for component, (category, model) in _CURRENTS.items():
                mdl = ps.dyn_mdls_dict.get(category, {}).get(model)
                names = mdl.par["name"] if mdl is not None else []
                self._index[component] = {name: i for i, name in enumerate(names)}
        return self._index

    def _bus(self, ref: Any) -> str | None:
        """The name of the bus a node or terminal is on; ``None`` if the system has not got it."""
        mrid = getattr(ref, "mRID", ref)
        ids = self.sim.ids
        bus = ids["node_to_bus"].get(mrid)
        if bus is None:
            try:
                node = self.exporter.repo.from_mRID(mrid).ConnectivityNode
            except (ValueError, AttributeError):
                node = None
            node_mrid = getattr(node, "mRID", None)
            bus = None if node_mrid is None else ids["node_to_bus"].get(node_mrid)
        if bus is None:
            raise KeyError(f"{mrid!r} is no node or terminal of the simulation")
        return bus if bus in self._maps()["buses"] else None

    def _branch(self, ref: Any, *, running: bool = False) -> tuple[str, str]:
        """The component and model name of the line, transformer or switch ``ref`` names.

        With ``running``, one left out of the running system is a ``KeyError``.
        """
        component, name = self._branch_of(ref)
        if running and name in self.left_out.get(component, ()):
            raise KeyError(f"{name!r} is in a part the simulation left out")
        return component, name

    def _branch_of(self, ref: Any) -> tuple[str, str]:
        wanted = getattr(ref, "mRID", ref)
        by_name = []
        for component in _CURRENTS:
            for name, mrid in self.sim.ids.get(component, {}).items():
                if wanted == mrid:
                    return component, name
                if wanted == name:
                    by_name.append((component, name))
        if len(by_name) == 1:
            return by_name[0]
        if by_name:
            raise KeyError(f"{wanted!r} names more than one branch: give its mRID")
        raise KeyError(
            f"{wanted!r} is no line, transformer or switch of the simulation"
        )

    # ----------------------------------------------------------------------

    @property
    def _running(self) -> bool:
        return bool(getattr(self.simulator, "is_alive", lambda: False)())

    def _pending(self) -> list[Event]:
        """The events not yet applied, which TOPS counts but does not name."""
        return self._rows[self.simulator.events._next :]

    def _table(self, events: list[Event], offset: float) -> list[list[Any]] | None:
        """``events`` as TOPS reads them, on a clock that is ``offset`` behind :attr:`time`."""
        rows = []
        for event in events:
            category, model, unit = target(self.sim.ids, event.mrid)  # type: ignore[misc]
            rows.append(
                [event.t - offset, category, model, unit, event.action, event.kwargs]
            )
        header = ["t", "category", "model", "unit", "action", "kwargs"]
        return [header, *rows] if rows else None

    def _schedule(self, events: list[Event]) -> None:
        self._drain()
        events = sorted(events, key=lambda event: event.t)
        new = import_module("tops.simulator").EventSchedule(
            self._table(events, self._offset)
        )
        new.check(self.ps)
        self.simulator.events, self._rows, self._seen = new, events, 0

    def _buildable(self) -> tuple[Built, dict[str, set[str]]]:
        """What to build of the model as it is: see :func:`buildable`."""
        return buildable(self.sim.model, self.sim.ids.get("de_energised", {}))

    def _holds(self, mrid: str, left_out: dict[str, set[str]] | None = None) -> bool:
        """Whether the running system has the object an event names."""
        unit = target(self.sim.ids, mrid)
        if unit is None:
            return False
        left_out = self.left_out if left_out is None else left_out
        component = next(c for c, actor in _ACTORS.items() if actor[0] == unit[0])
        return unit[2] not in left_out.get(component, ())

    def _left_out_is_back(self) -> bool:
        """Whether a bus left out at build is joined to the slack bus now."""
        ids = self.sim.ids
        return any(
            bus in ids["buses"] and bus not in ids["de_energised"]
            for bus in self.left_out.get("buses", ())
        )

    def _build(
        self,
        events: list[Event],
        built: Built,
        left_out: dict[str, set[str]],
        offset: float = 0.0,
    ) -> tuple[Any, Baseline, Any, list[Event], list[Event]]:
        """A system from ``built``, a simulator over it, and the events it could not take."""
        ps = import_module("tops.dynamic").PowerSystemModel(model=deepcopy(built.model))
        ps.init_dyn_sim()
        for event in built.events:
            ps.apply_event(*event)
        kept = [e for e in events if self._holds(e.mrid, left_out)]
        simulator = import_module("tops.simulator").Simulator(
            ps, dt=self.dt, events=self._table(kept, offset)
        )
        dropped = [e for e in events if e not in kept]
        baseline = Baseline.capture(ps, SimModel(built.model, self.sim.ids))
        return ps, baseline, simulator, kept, dropped

    def _rebuild(self) -> list[str]:
        reason = self._stale
        if self._running:
            raise RuntimeError(
                f"the model has to be built again ({reason}): "
                "stop the real-time simulation first"
            )
        time = self.time
        self._drain()
        try:
            plan, left_out = self._buildable()
            built = self._build(self._pending(), plan, left_out, time)
        except Exception as error:  # noqa: BLE001 - the running system is kept
            message = (
                f"the model could not be built again ({reason}): {error}; "
                "the simulation goes on as it was"
            )
            return [message]
        self.ps, self.baseline, self.simulator, self._rows, dropped = built
        self.built, self.left_out = plan, left_out
        self._offset, self._stale, self._index = time, None, None
        self._limit_cache = None
        self._seen = 0
        built_again = (
            f"the model was built again ({reason}): "
            "the simulation starts over at steady state"
        )
        return [
            built_again,
            *(
                f"event {e.action} at {e.t:g} s dropped: its object is no longer in the model"
                for e in dropped
            ),
        ]
