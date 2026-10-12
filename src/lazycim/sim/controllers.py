"""The controllers of the CIM Dynamics profile that TOPS has a model for.

CGMES hangs a governor and an exciter off a machine's dynamics, and a
stabilizer off the exciter. TOPS wants each as a row naming the machine it
acts on, in the table of its model. Only the classes that map without losing
what the graph says are listed; any other controller is reported, not dropped.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any

from lazycim import F, L
from lazycim.sim.base import missing

if TYPE_CHECKING:
    from collections.abc import Callable

    from lazycim.repository import CIMRepository

Attributes = dict[str, Any]


def _product(a: str, b: str) -> Callable[[Attributes], float | None]:
    """``a * b``, or nothing if either is absent."""

    def product(attrs: Attributes) -> float | None:
        if missing(attrs[a]) or missing(attrs[b]):
            return None
        return attrs[a] * attrs[b]

    return product


def _flag(name: str) -> Callable[[Attributes], int | None]:
    def flag(attrs: Attributes) -> int | None:
        return None if missing(attrs[name]) else int(bool(attrs[name]))

    return flag


def _must_be_zero(model: str, *names: str) -> Callable[[Attributes], str | None]:
    """Fail if the class sets an attribute ``model`` has no place for."""

    def check(attrs: Attributes) -> str | None:
        for name in names:
            if not missing(attrs[name]) and attrs[name] != 0:
                return f"has {name} = {attrs[name]}, which {model} cannot represent"
        return None

    return check


def _stab1(attrs: Attributes) -> str | None:
    """A PSS1A is a STAB1 when it filters nothing and limits symmetrically."""
    reason = _must_be_zero("STAB1", "a1", "a2", "t6")(attrs)
    if reason:
        return reason
    low, high = attrs["vrmin"], attrs["vrmax"]
    if not (missing(low) or missing(high)) and low != -high:
        return f"has vrmin = {low} and vrmax = {high}, but STAB1 limits symmetrically"
    signal = attrs["inputSignalType"]
    if not missing(signal) and not str(signal).endswith(
        "rotorAngularFrequencyDeviation"
    ):
        return f"has inputSignalType {str(signal).rsplit('.', 1)[-1]}, but STAB1 reads the speed"
    return None


def _dc1a(attrs: Attributes) -> str | None:
    return _must_be_zero("IEEET1", "tb", "tc")(attrs)


@dataclass(frozen=True)
class Spec:
    """How one CIM class becomes a row of a TOPS model.

    Attributes
    ----------
    group : str
        The TOPS container: ``"gov"``, ``"avr"`` or ``"pss"``.
    model : str
        The TOPS model, which is the key of its table.
    columns : dict
        Each TOPS column after ``name`` and ``gen``, with the CIM attribute it
        comes from, a function of the attributes read, or ``None`` when the CIM
        class has nothing for it and only the defaults can fill it.
    attrs : tuple[str, ...]
        The CIM attributes to read.
    check : Callable
        Why an instance cannot be a row of this model, or ``None``.
    """

    group: str
    model: str
    columns: dict[str, str | Callable[[Attributes], Any] | None]
    attrs: tuple[str, ...]
    check: Callable[[Attributes], str | None] = field(default=lambda attrs: None)


SPECS: dict[str, Spec] = {
    "GovSteam0": Spec(
        "gov",
        "TGOV1",
        {
            "R": "r",
            "T_1": "t1",
            "V_min": "vmin",
            "V_max": "vmax",
            "T_2": "t2",
            "T_3": "t3",
            "D_t": "dt",
        },
        ("r", "t1", "vmin", "vmax", "t2", "t3", "dt"),
    ),
    "GovHydro1": Spec(
        "gov",
        "HYGOV",
        {
            "R": "rperm",
            "r": "rtemp",
            "T_r": "tr",
            "T_f": "tf",
            "T_g": "tg",
            "T_w": "tw",
            "A_t": "at",
            "q_nl": "qnl",
            "g_min": "gmin",
            "g_max": "gmax",
        },
        ("rperm", "rtemp", "tr", "tf", "tg", "tw", "at", "qnl", "gmin", "gmax"),
    ),
    "GovSteamSGO": Spec(
        "gov",
        "IEESGO",
        {
            **{f"T_{i}": f"t{i}" for i in range(1, 7)},
            **{f"K_{i}": f"k{i}" for i in range(1, 4)},
            "P_min": "pmin",
            "P_max": "pmax",
            "P_N": "mwbase",
        },
        (
            *(f"t{i}" for i in range(1, 7)),
            *(f"k{i}" for i in range(1, 4)),
            "pmin",
            "pmax",
            "mwbase",
        ),
    ),
    "ExcSEXS": Spec(
        "avr",
        "SEXS",
        {
            # CIM gives the ratio Ta / Tb and Tb; TOPS wants Ta itself.
            "T_a": _product("tatb", "tb"),
            "T_b": "tb",
            "K": "k",
            "T_e": "te",
            "E_min": "emin",
            "E_max": "emax",
        },
        ("tatb", "tb", "k", "te", "emin", "emax"),
    ),
    "ExcSCRX": Spec(
        "avr",
        "SCRX",
        {
            "T_a": _product("tatb", "tb"),
            "T_b": "tb",
            "K": "k",
            "T_e": "te",
            "E_min": "emin",
            "E_max": "emax",
            "C_switch": _flag("cswitch"),
        },
        ("tatb", "tb", "k", "te", "emin", "emax", "cswitch"),
    ),
    "ExcIEEEDC1A": Spec(
        "avr",
        "IEEET1",
        {
            "T_r": None,
            "K_a": "ka",
            "T_a": "ta",
            "V_rmin": "vrmin",
            "V_rmax": "vrmax",
            "K_e": "ke",
            "T_e": "te",
            "K_f": "kf",
            "T_f": "tf",
        },
        ("ka", "ta", "vrmin", "vrmax", "ke", "te", "kf", "tf", "tb", "tc"),
        _dc1a,
    ),
    "PssIEEE1A": Spec(
        "pss",
        "STAB1",
        {
            "K": "ks",
            "T": "t5",
            # TOPS pairs (T_1, T_3) and (T_2, T_4); CIM pairs (t1, t2) and (t3, t4).
            "T_1": "t1",
            "T_2": "t3",
            "T_3": "t2",
            "T_4": "t4",
            "H_lim": "vrmax",
        },
        (
            "ks",
            "t1",
            "t2",
            "t3",
            "t4",
            "t5",
            "t6",
            "a1",
            "a2",
            "vrmin",
            "vrmax",
            "inputSignalType",
        ),
        _stab1,
    ),
}


#: Every CIM class of each controller family, mapped or not, so that one the
#: exporter cannot take is reported instead of going unseen. A query for a
#: family does not return its subclasses, so the classes are named.
_FAMILIES = {
    "gov": (
        "GovCT1 GovCT2 GovGAST GovGAST1 GovGAST2 GovGAST3 GovGAST4 GovGASTWD "
        "GovHydro1 GovHydro2 GovHydro3 GovHydro4 GovHydroDD GovHydroFrancis "
        "GovHydroIEEE0 GovHydroIEEE2 GovHydroPID GovHydroPID2 GovHydroPelton "
        "GovHydroR GovHydroWEH GovHydroWPID GovSteam0 GovSteam1 GovSteam2 "
        "GovSteamBB GovSteamEU GovSteamFV2 GovSteamFV3 GovSteamFV4 "
        "GovSteamIEEE1 GovSteamSGO TurbineGovernorUserDefined"
    ),
    "avr": (
        "ExcAC1A ExcAC2A ExcAC3A ExcAC4A ExcAC5A ExcAC6A ExcAC8B ExcANS ExcAVR1 "
        "ExcAVR2 ExcAVR3 ExcAVR4 ExcAVR5 ExcAVR7 ExcBBC ExcCZ ExcDC1A ExcDC2A "
        "ExcDC3A ExcDC3A1 ExcELIN1 ExcELIN2 ExcHU ExcIEEEAC1A ExcIEEEAC2A "
        "ExcIEEEAC3A ExcIEEEAC4A ExcIEEEAC5A ExcIEEEAC6A ExcIEEEAC7B ExcIEEEAC8B "
        "ExcIEEEDC1A ExcIEEEDC2A ExcIEEEDC3A ExcIEEEDC4B ExcIEEEST1A ExcIEEEST2A "
        "ExcIEEEST3A ExcIEEEST4B ExcIEEEST5B ExcIEEEST6B ExcIEEEST7B ExcNI "
        "ExcOEX3T ExcPIC ExcREXS ExcRQB ExcSCRX ExcSEXS ExcSK ExcST1A ExcST2A "
        "ExcST3A ExcST4B ExcST6B ExcST7B ExcitationSystemUserDefined"
    ),
    "pss": (
        "PowerSystemStabilizerUserDefined Pss1 Pss1A Pss2B Pss2ST Pss5 PssELIN2 "
        "PssIEEE1A PssIEEE2B PssIEEE3B PssIEEE4B PssPTIST1 PssPTIST3 PssRQB "
        "PssSB4 PssSH PssSK PssSTAB2A PssWECC"
    ),
}
_GROUP_OF = {cls: group for group, names in _FAMILIES.items() for cls in names.split()}

_MACHINE = F.SynchronousMachineDynamics.SynchronousMachine.mRID
#: The path from a controller to the machine it acts on. A stabilizer is
#: attached to the exciter, not to the machine's dynamics.
_MACHINE_OF = {
    "gov": _MACHINE,
    "avr": _MACHINE,
    "pss": F.ExcitationSystemDynamics.SynchronousMachineDynamics.SynchronousMachine.mRID,
}


@dataclass(frozen=True)
class Found:
    """One controller read from the graph."""

    cls: str
    mrid: str
    machine: str
    attrs: Attributes


def _present(repo: CIMRepository) -> list[str]:
    """The controller classes the graph has an instance of, in one query."""
    names = "|".join(_GROUP_OF)
    rows = repo._query(
        f"""
        SELECT DISTINCT ?type
        WHERE {{
            ?subject a ?type .
            FILTER(REGEX(STR(?type), "[#/]({names})$"))
        }}
        """
    )
    return sorted({row["type"].rsplit("#", 1)[-1].rsplit("/", 1)[-1] for row in rows})


def read_controllers(repo: CIMRepository) -> list[Found]:
    """Every governor, exciter and stabilizer of the graph, whatever its class.

    Only the classes in :data:`SPECS` are read for their attributes; any other
    is returned with none, for the caller to report.
    """
    found = []
    for cls in _present(repo):
        spec = SPECS.get(cls)
        columns = {name: getattr(F, name) for name in spec.attrs} if spec else {}
        table = repo.query(getattr(L, f"{cls}s")).to_dataframe(
            mRID=F.mRID, machine=_MACHINE_OF[_GROUP_OF[cls]], **columns
        )
        for row in table.to_dict("records"):
            mrid, machine = row.pop("mRID"), _mrids(row.pop("machine"))
            if machine:
                found.append(Found(cls, mrid, machine[0], row))
    return found


def _mrids(value: Any) -> list[str]:
    """The mRIDs a path read: a list, a single one, or nothing."""
    if isinstance(value, str):
        return [value]
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []
