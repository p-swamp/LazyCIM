"""Typical machine and controller data, taken from the models TOPS ships.

For a graph that carries no dynamics, or only some, the numbers of two
well-known test systems, per unit on the machine base:

``kundur``
    Kundur's two-area system, ``k2a.py`` of TOPS: four identical 900 MVA
    machines, with a ``TGOV1`` governor, a ``SEXS`` exciter and a ``STAB1``
    stabilizer on each.
``ieee39``
    The IEEE 39-bus New England system, ``ieee39_all_ctrl.py`` of TOPS: ten
    machines of different sizes, with the same three controllers.

Both are from ``src/tops/ps_models/`` of github.com/hallvar-h/TOPS at v0.6.0
(MIT licence). Neither model has an ``IEEET1``; its ``T_r`` is the one TOPS's
own K2A test gives it, ``tests/test_models_init.py``. TOPS is not imported: the
exporter stays free of the simulator, and an integration test checks that these
numbers still equal TOPS's own.
"""

from __future__ import annotations

from dataclasses import dataclass
from typing import Any

#: The TOPS ``GEN`` columns after the operating point, in the order of the rows
#: of :data:`_IEEE39_MACHINES`.
_COLUMNS = (
    "H",
    "D",
    "X_d",
    "X_q",
    "X_d_t",
    "X_q_t",
    "X_d_st",
    "X_q_st",
    "T_d0_t",
    "T_q0_t",
    "T_d0_st",
    "T_q0_st",
)

#: The K2A machine, which is the same for all four apart from the inertia of
#: G3 and G4 (6.175 against 6.5).
_KUNDUR_MACHINE = (6.5, 0, 1.8, 1.7, 0.3, 0.55, 0.25, 0.25, 8.0, 0.4, 0.03, 0.05)

#: ``S_n`` [MVA], then the columns of :data:`_COLUMNS`. The ten machines of the
#: IEEE 39-bus system, sorted by ``S_n``, equal ones in the order TOPS lists them
#: (G2, G7, G8 at 700; G3, G4, G6 at 800; G9, G10 at 1000). G5 is two machines
#: in parallel in TOPS, and G1 stands for the rest of the system.
# fmt: off
_IEEE39_MACHINES = (
    (300, 4.333, 0, 2.01, 1.86, 0.396, 0.498, 0.267, 0.267, 5.4, 0.44, 0.05, 0.035),
    (700, 4.329, 0, 2.065, 1.974, 0.4879, 1.19, 0.35, 0.35, 6.56, 1.5, 0.05, 0.035),
    (700, 3.771, 0, 2.065, 2.044, 0.343, 1.302, 0.308, 0.308, 5.66, 1.5, 0.05, 0.035),
    (700, 3.471, 0, 2.03, 1.96, 0.399, 0.6377, 0.315, 0.315, 6.7, 0.41, 0.05, 0.035),
    (800, 4.475, 0, 1.996, 1.896, 0.4248, 0.7008, 0.36, 0.36, 5.7, 1.5, 0.05, 0.035),
    (800, 3.575, 0, 2.096, 2.064, 0.3488, 1.328, 0.28, 0.28, 5.69, 1.5, 0.05, 0.035),
    (800, 4.35, 0, 2.032, 1.928, 0.4, 0.6512, 0.32, 0.32, 7.3, 0.4, 0.05, 0.035),
    (1000, 3.45, 0, 2.106, 2.05, 0.57, 0.587, 0.45, 0.45, 4.79, 1.96, 0.05, 0.035),
    (1000, 4.2, 0, 1.0, 0.69, 0.31, 0.69, 0.25, 0.25, 10.2, 1, 0.05, 0.035),
    (10000, 5.0, 0, 2.0, 1.9, 0.6, 0.8, 0.4, 0.4, 7.0, 0.7, 0.05, 0.035),
)
# fmt: on

#: The exciter and the stabilizer are the same in both models.
_SEXS = {"K": 100, "T_a": 2.0, "T_b": 10.0, "T_e": 0.5, "E_min": -3, "E_max": 3}
_STAB1 = {
    "K": 50,
    "T": 10.0,
    "T_1": 0.5,
    "T_2": 0.5,
    "T_3": 0.05,
    "T_4": 0.05,
    "H_lim": 0.03,
}

#: The ``T_r`` of an ``IEEET1``, which the CIM exciter has no attribute for, in
#: seconds: the value TOPS's own K2A test gives it.
IEEET1_T_R = 0.02


@dataclass(frozen=True)
class Preset:
    """What a typical machine and its controllers are in one of TOPS's models.

    Attributes
    ----------
    machines : tuple[tuple[float, ...], ...]
        ``S_n`` and the columns of a machine, one row per set the model has.
    controllers : dict[str, dict[str, Any]]
        The columns of each TOPS controller model, by model name.
    """

    machines: tuple[tuple[float, ...], ...]
    controllers: dict[str, dict[str, Any]]

    def machine(self, rated_s: float) -> dict[str, float]:
        """The TOPS ``GEN`` columns for a machine.

        Parameters
        ----------
        rated_s : float
            The machine's rated apparent power, MVA.

        Returns
        -------
        dict[str, float]
            The set whose ``S_n`` is nearest; the first one listed when several
            are equally near.
        """
        nearest = min(self.machines, key=lambda row: abs(row[0] - rated_s))

        return dict(zip(_COLUMNS, nearest[1:], strict=True))


PRESETS: dict[str, Preset] = {
    "kundur": Preset(
        machines=((900, *_KUNDUR_MACHINE),),
        controllers={
            "TGOV1": {
                "R": 0.05,
                "D_t": 0.02,
                "V_min": 0,
                "V_max": 1,
                "T_1": 0.1,
                "T_2": 0.09,
                "T_3": 0.2,
            },
            "SEXS": _SEXS,
            "STAB1": _STAB1,
        },
    ),
    "ieee39": Preset(
        machines=_IEEE39_MACHINES,
        controllers={
            "TGOV1": {
                "R": 0.05,
                "D_t": 0,
                "V_min": 0,
                "V_max": 1,
                "T_1": 0.2,
                "T_2": 1,
                "T_3": 2,
            },
            "SEXS": _SEXS,
            "STAB1": _STAB1,
        },
    ),
}
