"""Apply what a refresh changed in the graph to a TOPS system that is running.

A :class:`~lazycim.sim.SimDelta` says which values of the model moved. Most of
them have an event in TOPS, which :func:`apply` triggers by name; a machine's
voltage and power have none, so they move the bias of its controllers. What
neither can follow is reported, never dropped.

It reads TOPS only through the ``ps`` it is given, so it imports nothing from
it.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lazycim.sim.base import RowChange, SimDelta, SimModel

#: Per component, the TOPS category and model of its events, and what to call it.
_BRANCHES = {
    "lines": ("lines", "Line", "line"),
    "transformers": ("trafos", "Trafo", "transformer"),
}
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


def apply(ps: Any, delta: SimDelta, baseline: Baseline) -> list[str]:
    """Bring the running system ``ps`` to what ``delta`` says.

    Parameters
    ----------
    ps : PowerSystemModel
        The TOPS system, initialised and possibly running.
    delta : SimDelta
        What a refresh changed.
    baseline : Baseline
        The system's start, from :meth:`Baseline.capture`.

    Returns
    -------
    list[str]
        One line for each change: what was done, or why it was not. A delta
        that was ``rebuilt`` is not applied at all: its structure changed, so
        the system has to be built again.
    """
    if delta.rebuilt:
        return [f"not applied: the model has to be built again ({delta.reason})"]
    return [
        line for change in delta.changes for line in _apply_one(ps, baseline, change)
    ]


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
    return [
        f"{component} {change.name}: {column} {change.old} -> {change.new} is not followed live"
    ]


def _event(
    ps: Any, category: str, model: str, kind: str, name: str, action: str
) -> str:
    ps.apply_event(category, model, name, action)
    return f"{kind} {name} {_PAST[action]}"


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
