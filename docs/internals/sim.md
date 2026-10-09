# Simulator exporters

`lazycim.sim` turns a `CIMRepository` into the model a simulator expects, as a
plain dict with no simulator dependency. This page records the target format
and the design constraints. The first target is
[TOPS](https://github.com/hallvar-h/TOPS) (dynamic RMS).

## TOPS model format

A TOPS model is a dict. Every component table is a list of rows whose first row
holds the column names. Generators, governors, AVRs and PSSs are grouped by
model name (`GEN`, `TGOV1`, `SEXS`, `STAB1`). Reference models:
`src/tops/ps_models/ieee39.py` and `n44.py` (a Nordic44 model) in the TOPS repo.

```text
base_mva, f, slack_bus                       scalars
buses         name, V_n [kV] (+ Area, V_0 in n44)
lines         name, from_bus, to_bus, length, V_n, unit ('pf' or 'pu'), R, X, B
              (n44 also has S_n)
transformers  name, from_bus, to_bus, S_n, V_n_from, V_n_to, N_par, R, X,
              ratio_from, ratio_to   (n44: R, X, ratio)
loads         name, bus, P, Q, model ('Z', ...)          [MW, Mvar]
shunts        name, bus, V_n, Q, model                   (n44: no V_n)
generators    {'GEN': name, bus, S_n, V_n, PF_n, P, V, N_par, H, D,
               X_d, X_q, X_d_t, X_q_t, X_d_st, X_q_st,
               T_d0_t, T_q0_t, T_d0_st, T_q0_st}
gov / avr / pss  {model: name, gen, <model parameters>}  gen = generator name
```

## What the demo grids provide

Counts from the pinned demo corpora:

| Class | Svedala | Nordic44 |
|---|---|---|
| ConnectivityNode | 1193 | 89 |
| Breaker / Disconnector | 439 / 1031 | 29 / 26 |
| ACLineSegment | 97 | 68 |
| PowerTransformer | 53 | 12 |
| SynchronousMachine | 39 | 80 |
| ConformLoad | 73 | 35 |
| LinearShuntCompensator | 45 | 8 |
| SvVoltage | 118 | 60 |
| Dynamics classes (`SynchronousMachineTimeConstantReactance`, governors) | 0 | 0 |

Consequences:

- Neither grid carries dynamics data, so machine, governor, AVR and PSS
  parameters come from the exporter's `defaults`. CIM dynamics data, when
  present, overrides them.
- Svedala is node-breaker, so buses are computed by merging ConnectivityNodes
  through closed switches rather than read from the TP profile.
