"""Synchronous machine dynamics for the Nordic44 demo, taken from TOPS.

The 18 distinct generator parameter sets of the Nordic44 model in TOPS
(``src/tops/ps_models/n44.py`` of github.com/hallvar-h/TOPS, MIT licence), per
unit on the machine base. TOPS names its machines by bus number, which the CIM
model does not carry, so a machine is matched on rated power instead.
"""

#: The CIM attribute behind each column of :data:`_TOPS_N44_GENERATORS`.
_ATTRIBUTES = (
    "inertia",
    "damping",
    "xDirectSync",
    "xQuadSync",
    "xDirectTrans",
    "xQuadTrans",
    "xDirectSubtrans",
    "xQuadSubtrans",
    "tpdo",
    "tpqo",
    "tppdo",
    "tppqo",
)

#: ``S_n`` [MVA], then H, D, X_d, X_q, X_d_t, X_q_t, X_d_st, X_q_st, T_d0_t,
#: T_q0_t, T_d0_st, T_q0_st. Sorted by ``S_n``.
# fmt: off
_TOPS_N44_GENERATORS = (
    (896.59, 3.5, 0, 1.28, 0.94, 0.37, 0.94, 0.28, 0.28, 9.7, 1, 0.05, 0.15),
    (1000, 3.2, 0, 0.75, 0.5, 0.25, 0.5, 0.15385, 0.15385, 5, 1, 0.06, 0.1),
    (1100, 3.558, 0, 1.0679, 0.642, 0.23865, 0.642, 0.15802, 0.15802, 5.4855, 1, 0.05, 0.15),
    (1100, 6, 0, 2.42, 2, 0.23, 0.4108, 0.16, 0.16, 10.8, 1, 0.05, 0.05),
    (1200, 3.9871, 0, 1.1332, 0.68315, 0.24302, 0.68315, 0.15135, 0.15135, 4.9629, 1, 0.05, 0.15),
    (1234.57, 3.3, 0, 0.75, 0.5, 0.25, 0.5, 0.15385, 0.15385, 5, 1, 0.06, 0.1),
    (1278, 5.5, 0, 2.22, 2.13, 0.36, 0.468, 0.225, 0.225, 10, 1, 0.05, 0.05),
    (1300, 5.97, 0, 2.22, 2.13, 0.36, 0.468, 0.225, 0.225, 5, 1, 0.05, 0.05),
    (1300, 7, 0, 2.42, 2, 0.23, 0.4108, 0.17062, 0.17062, 10, 1, 0.05, 0.05),
    (1350, 4.82, 0, 2.13, 2.03, 0.31, 0.403, 0.1937, 0.1937, 4.75, 1, 0.05, 0.05),
    (1357, 4.543, 0, 1.036, 0.63, 0.28, 0.63, 0.21, 0.21, 10.13, 1, 0.06, 0.1),
    (1450, 3, 0, 1.2364, 0.65567, 0.37415, 0.65567, 0.22825, 0.22825, 7.198, 1, 0.05, 0.15),
    (1450.62, 4.741, 0, 0.946, 0.565, 0.29, 0.565, 0.23, 0.23, 7.57, 1, 0.045, 0.1),
    (1538.265, 3.5, 0, 1, 0.51325, 0.38, 0.51325, 0.28, 0.28, 7.85, 1, 0.05, 0.15),
    (1574.89, 3.5, 0, 1.14, 0.84, 0.34, 0.84, 0.26, 0.26, 6.4, 1, 0.05, 0.15),
    (1611.516, 4.1, 0, 1.02, 0.63, 0.25, 0.63, 0.16, 0.16, 6.5, 1, 0.05, 0.15),
    (1634.96, 3, 0, 1.2, 0.73, 0.37, 0.73, 0.18, 0.18, 9.9, 1, 0.05, 0.15),
    (2144.444, 3.592, 0, 1.1044, 0.66186, 0.25484, 0.66186, 0.17062, 0.17062, 5.24, 1, 0.05, 0.15),
)
# fmt: on


def machine_dynamics(rated_s: float) -> dict[str, float]:
    """The CIM ``SynchronousMachineTimeConstantReactance`` attributes for a machine.

    Parameters
    ----------
    rated_s : float
        The machine's rated apparent power, MVA.

    Returns
    -------
    dict[str, float]
        The parameters of the TOPS Nordic44 machine whose ``S_n`` is nearest;
        the first one listed when several are equally near.
    """
    nearest = min(_TOPS_N44_GENERATORS, key=lambda row: abs(row[0] - rated_s))

    return dict(zip(_ATTRIBUTES, nearest[1:], strict=True))
