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
pll           {'PLL1': name, T_filter, bus}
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
  present, overrides them. The controller tests therefore create theirs.
- Svedala is node-breaker, so buses are computed by merging ConnectivityNodes
  through closed switches rather than read from the TP profile.

## Dynamics for the Nordic44 demo

`load_nordic44(create_dynamic=True)` loads the CGMES Dynamics profile and gives
every synchronous machine a `SynchronousMachineTimeConstantReactance`. The
parameters come from the Nordic44 model in TOPS (18 distinct generator sets,
per unit on the machine base): each CIM machine takes the set whose `S_n` is
nearest its `ratedS`, the first listed when two are equally near. TOPS names
machines by bus number, which the CIM model does not carry, so names cannot be
matched. The TOPS model has no governors, AVRs or PSSs, so none are created.

| TOPS | CIM attribute |
|---|---|
| `H`, `D` | `inertia`, `damping` |
| `X_d`, `X_d_t`, `X_d_st` | `xDirectSync`, `xDirectTrans`, `xDirectSubtrans` |
| `X_q`, `X_q_t`, `X_q_st` | `xQuadSync`, `xQuadTrans`, `xQuadSubtrans` |
| `T_d0_t`, `T_d0_st` | `tpdo`, `tppdo` |
| `T_q0_t`, `T_q0_st` | `tpqo`, `tppqo` |

## How the TOPS tables are filled

- **Buses.** With `topology="node_breaker"` (the default) every ConnectivityNode
  is a bus. With `"bus_branch"`, `connectivity_buses` merges ConnectivityNodes
  through closed switches and through lines with no impedance, which TOPS cannot
  take as a branch. A bus is named after its smallest node mRID's name, with a
  short mRID suffix when two buses share a name. Its `V_n` is the nominal
  voltage of the node's container.
- **Lines.** Unit `Ohm`: `r` and `x` in ohm, `bch` in siemens, over the whole
  line. CIM `length` is not used; Nordic44 carries 0. `connected` is false when
  a terminal is disconnected; the row keeps its values, as TOPS keeps the
  admittance of a branch out of service so that `connect` can stamp it. Its
  buses count as used, and an incomplete line is an error whether or not it is
  in service. A line with no impedance is a switch in a node-breaker model and
  is merged into its bus in a bus-branch one; out of service it has no row there,
  nor has one whose two ends a closed switch has merged.
- **Transformers.** `R` and `X` are per unit on the first winding's `ratedU`
  and `ratedS`, the second winding referred across. The ratio is
  `(U2 / Vn_to) / (U1 / Vn_from)` where `U` is the winding's rated voltage moved
  by the tap changer, `neutralU * (1 + (step - neutralStep) * increment / 100)`,
  and `Vn` is the nominal voltage of the bus. It goes in `ratio_from`.
  A transformer out of service is a row with `connected` false, in the same way.
- **Loads.** `p` and `q` as the graph has them, in MW and Mvar. A load, shunt
  or machine with a disconnected terminal is left out.
- **Shunts.** `Q = b * sections * V_n^2` in Mvar; positive is capacitive.
- **Generators.** CIM `p` is negative when generating, so `P = -p`. `V` is the
  `RegulatingControl.targetValue` over the bus voltage. The dynamics are the
  `SynchronousMachineTimeConstantReactance` of the machine over the `defaults`.
- **Slack.** The bus of the in-service machine with the largest `ratedS`.
- **Switches.** In a node-breaker model each switch with two terminals is a row
  of the `Switch` table: `name`, `from_bus`, `to_bus` and `closed`, which is false
  when the graph has it open or one of its terminals disconnected. A line with no
  impedance is one too, under the line's name and mRID, closed while both its
  terminals are connected. TOPS reads a `y` column as the admittance of a closed
  switch, per unit on the system base. Its own default is a conductance, `1e5`,
  which leaves the load flow singular on Nordic44 whatever its size (1e5 to
  1e-2 were tried) and converges with any admittance that has an inductive part,
  so the exporter always writes `y`, `-1e4j` by default. A table holding only
  its header is ignored by TOPS, so with no switch there is no `switches` entry. Names are unique across lines and switches: a switch whose
  name a line or an earlier switch took gets a short mRID suffix. A bus-branch
  model has no switch.
- **De-energised parts.** After every row is built, a walk from the slack bus
  over the lines and transformers with `connected` and the closed switches
  (`topology.reachable`) finds the buses it reaches. The rest is left out, in
  both topologies, with everything on it: lines, transformers and switches with
  an end there, loads, shunts and machines, the controllers of those machines
  and their PLLs. Their buses are in `ids["de_energised"]`, and their nodes stay
  in `ids["node_to_bus"]`. A `slack_bus` the model has no bus for is an error,
  since nothing would be reachable. An open breaker between two energised buses
  is kept, as `closed` false. Leaving out is `drop_unreachable`, on the model
  dict once it is written: it goes by the columns that name a bus (`bus`,
  `from_bus`, `to_bus`), then by `gen` for the controllers, so it serves any
  model of this exporter. With `unreachable="keep"` nothing is left out and
  `ids["de_energised"]` still lists the buses cut off.
- **Voltage target.** `voltage_fallback="sv"` reads the `SvVoltage` of the
  terminal's TopologicalNode, in kV. A node with `v = 0` is dead and counts as
  having no state, as does a terminal with no TopologicalNode, which reads back
  as an empty list. Either falls back to the nominal voltage of the bus.
- **PLLs.** One `PLL1` per exported bus, named after it, with `T_filter` 0.1 s.
- **Controllers.** `lazycim.sim.controllers` holds the CIM-to-TOPS table.
  The classes present are found with one SPARQL, so a class with no TOPS model
  is reported rather than unseen, and each is then read with one query by its
  own name. A query for a family such as `TurbineGovernorDynamics` would return
  its subclasses too, like any class query; the exporter asks per concrete class
  because each class has its own attributes to read. A governor or exciter is linked
  to the machine through its `SynchronousMachineDynamics`, a stabilizer through
  its exciter. The conversions that are not a rename:

  | TOPS | From CIM |
  |---|---|
  | `SEXS.T_a`, `SCRX.T_a` | `tatb * tb`, since CIM gives the ratio |
  | `SCRX.C_switch` | `cswitch`: true is a fixed 1.0 pu source, 1 in TOPS |
  | `STAB1.T` | `PssIEEE1A.t5`, the washout |
  | `STAB1.T_1, T_2, T_3, T_4` | `t1, t3, t2, t4`: TOPS pairs (1, 3) and (2, 4), CIM (1, 2) and (3, 4) |
  | `STAB1.H_lim` | `vrmax`, with `vrmin = -vrmax` |
  | `IEESGO.P_N` | `mwbase` |

  `ExcIEEEDC1A` becomes `IEEET1` only when its lead-lag `tb`, `tc` is zero, and
  `IEEET1.T_r` has no CIM attribute, so it is the 0.02 s of TOPS's own K2A test
  unless `defaults` gives it. A `PssIEEE1A`
  with `a1`, `a2` or `t6` non-zero, unequal limits, or an input other than the
  speed, has no `STAB1` equivalent.

- **Defaults.** `defaults` is read as a list of layers, each a preset, a dict or
  a function, merged in order over a built-in `T_r`; the parameters of a
  controller model merge by column. A machine's columns and its controllers'
  both come from the merged layers, and the graph wins over the result. A preset
  is `lazycim._typical_dynamics`: the data of TOPS 0.6's `k2a` and
  `ieee39_all_ctrl`, copied so that the exporter never imports TOPS, with an
  integration test that fails if TOPS's own numbers move. A machine takes the set
  of the nearest `S_n`, equal ones in the order TOPS lists them.
- **Added controllers.** With `add_controllers`, a `TGOV1` and a `SEXS` are
  written for each exported machine that has no governor or no exciter of the
  graph. Each is named after its machine and points at the machine's mRID in
  `ids`, which is why `ids["added"]` lists them as `"gov/G1"` and `"avr/G1"`.
  They are made before the de-energised parts are left out, which takes them
  with their machine. On Nordic44 they bring the frequency back after a line trip
  (0.09 Hz off for good without them, 0 Hz at 20 s with either preset).

## How a refresh works

The exporter reads every table through `Exporter.tables`, a `Tables` that keeps
each one as a `LiveFrame` (see
[Keeping a table up to date](../guide/caching.md#keeping-a-table-up-to-date)).
`TopsExporter.refresh()`:

1. refreshes every frame with `refresh_frames`, which reads again only the
   objects the cache policy has expired: nothing, when none has. The rows of
   all the frames go in one batch, 2 queries per `batch_size` objects, rather
   than one batch per frame;
2. derives the model again from the frames' tables, which asks the store for
   nothing;
3. compares the two models with `diff_models`, matching rows by name within a
   component and columns by the header, and copies the new model over the old
   in place.

With `members=True` the plans of the frames that match every instance of a
class run as one `UNION` query instead of one each. On Nordic44 a refresh with
everything expired costs 16 queries, looking for new equipment 1, and a cold
build 42. The queries left are the objects a column reads a value from through
a relationship, such as a node's base voltage, and the batches themselves:
raise the repository's `batch_size` to cut those.

A refresh that finds nothing moved stops after step 1: `Tables.refresh` returns
false and `refresh()` returns an empty delta without converting or comparing
the models. What it still does is compare, frame by frame, the rows before and
after, which is Python work rather than queries. That comparison is vectorised
per frame and each row's mRID is resolved once, and only if the row changed; on
Nordic44 on a laptop an idle refresh went from 0.10 s to 0.06 s, and one with
everything expired from 0.30 s to 0.15 s. Work counters in
`tests/performance/test_live_frame_costs.py` pin it: no cell compared when
nothing differs, one mRID resolved per row.

Row names come from `unique_names`, which looks at the whole set of objects, so
a rename can rename its neighbours. The delta then shows rows removed and
added, and `rebuilt` is set.

## How a live simulation follows the graph

`lazycim.sim.tops_live` is the only module that runs TOPS. `apply()` reads TOPS
through the `ps` it is given and `LiveTops` imports TOPS when one is made, so the
package imports without the `tops` extra.

**A delta becomes events.** `apply(ps, delta, baseline)` turns each
`RowChange` into what TOPS has for it, and reports what it has not, which is
never dropped silently:

| Change | Applied as |
|---|---|
| a line or transformer `connected` | `apply_event("lines"` or `"trafos"`, ..., `"connect"` or `"disconnect")` |
| a switch `closed` | `"open"` or `"close"`; TOPS ignores one already in that state, so the graph can echo a command |
| a load `P` or `Q` | `"set_power"` (a constant impedance at the initial voltage) |
| a machine `V` | the exciter's `bias` |
| a machine `P` | the governor's `bias`, or the machine's `P_m` input with no governor |
| anything else | "not followed live" |

TOPS has no setpoint event for a machine, so a change moves a bias. The bias is
set from a frozen `Baseline` read when the system was built (the value at the
start plus the change from the graph's value then), never added to what it is
now, so applying the same change twice leaves the same state. A power change in
MW is divided by the machine's `P_nom` to per unit, then scaled to the
governor's own convention: `R` for `TGOV1`, `R / A_t` for `HYGOV`,
`P_nom / P_N` for `IEESGO` (1 when `P_N` is 0). TOPS reads the machine's power
factor as `PF_n` in one place and `cosphi_n` in another, which is why a table
that gives one can disagree with itself.

**A rebuild keeps the clock and the schedule.** What `apply` cannot absorb
(`delta.rebuilt`: rows came or went, or a bus column changed) builds the system
again from the model as it is, and the simulation starts over at steady state.
`LiveTops.time` is `offset + sol.t`, the offset being the time when the system
was built, and the events not yet applied are carried over on that clock; one
whose object has left the model is reported as dropped. If the new system
cannot be built, the running one goes on and the message says why, and the
stale flag stays set so that the next `follow()` tries again.

**Islands.** `LiveTops` exports with `unreachable="keep"`, so a part cut off
while running is a `connected` or `closed` change, applied live: TOPS's load
flow refuses a part cut off from the slack bus (`_check_islands`), but once
running an event only changes `y_bus_red`, and a bus left with no admittance is
pinned to 0 V (`DeadBusWarning`). Only building is the problem, so `buildable()`
prepares a copy of the model, `LiveTops.built`. The buses of
`ids["de_energised"]` are grouped into parts over every branch, in service or
not. A part with no load, shunt or machine is joined by its first branch to the
grid, by name, and by a tree of its own branches inside it; they are put in
service in the copy and taken out by events applied right after
`init_dyn_sim()`. One branch and a tree, so that no loop runs through the part:
a bay closed at both ends would carry the flow of the line beside it, and
opening it would shake the grid. A bay starts where the grid without it does;
a line starts with its charging, which the event then takes away. A part with
anything that draws or makes power, or with no branch to the grid, is left
out by `drop_unreachable`, and `LiveTops.left_out` holds its rows. `apply()`
skips a change to them, and a refresh that energises a bus that was left out
builds the system again. `Baseline.capture` reads the built model, which is
what the system holds.

**Real time.** `RealTimeSimulator` always starts from `ps.x0`, so `realtime()`
replaces its solver by one at the current state. While it runs, `apply` is
handed a stand-in whose `apply_event` is `submit`, which the simulator applies
between frames; a rebuild raises, because it would replace the system under a
running thread.

**Reading and steering by CIM object.** Names, switches and branches are found
through `sim.ids`, and where each sits in TOPS's arrays is computed once per
system (`node_to_bus` maps a node or a terminal's node to its bus). A reading is
`I_from`/`I_to` times 1000 for amperes; a switch has no `I_to` in TOPS 0.6, so
its second end is the first reversed. The frequency is `f_n * (1 + freq_est)` of
the bus's `PLL1`.

**What the simulation did to the graph.** `cim_changes()` is a log of commands
(`open`, `close`) and of the scheduled events that have fired, found by how far
the schedule's index has moved, so no step has to look at them. It is drained
before a rebuild or a new schedule replaces the index. What `follow()` applied
came from the graph and is not in it. A command in real time is held until a
frame has run since it and it is not among the simulator's `rejected` events,
because TOPS says nothing when `submit()`'s event is applied.

**Limits.** `limit()` reads every `CurrentLimit` once per system, keeps the one
with no acceptable duration, else the longest, and the lowest value among
equals. `breakers_isolating()` is the topology helper, over the graph's own
switch states.

## Checked against

The Nordic44 model with `create_dynamic=True` runs in TOPS: the initial state is
an equilibrium, an undisturbed simulation stays there, and a line trip is
survived (`tests/integration/test_sim_tops.py`). So it is with
`plls`, and with a governor, an exciter and a stabilizer on each of the 80
machines, as a bus-branch model, and the node-breaker one does too: 74 buses, 67
lines and 30 closed switches, the other 15 nodes and the 26 open breakers that
bound them being de-energised (`tests/integration/test_sim_tops.py`). Voltages
of the power flow
match the state variables of the model exactly on the buses with a machine and
within 3% on the others. Ignoring the tap changers makes that 4.3%, and
reversing them 6%, so the tap handling is right and what is left comes from the
source data.
