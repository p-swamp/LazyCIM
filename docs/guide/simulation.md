# Simulator models

`lazycim.sim` reads a repository and returns the model a power system
simulator expects, as plain Python data. Nothing in it imports the simulator,
so the result also serves tools that are not written in Python. The one value
that is not JSON is the admittance of a switch, a complex number.

The first target is [TOPS](https://github.com/hallvar-h/TOPS), a dynamic RMS
simulator.

## Build a model

```python
from lazycim.demo import load_nordic44
from lazycim.sim import get_exporter

repo = load_nordic44(create_dynamic=True)

sim = get_exporter("tops", repo).build()

print(len(sim.model["buses"]) - 1, "buses")
print(len(sim.model["lines"]) - 1, "lines")
```

`sim.model` is the dict TOPS reads. `sim.ids` says where each row came from:
for every component, the row name to the mRID of the CIM object behind it.
That is how a result can be written back to the graph.

```python
bus = sim.model["buses"][1][0]
print(bus, "is", sim.ids["buses"][bus])
```

Run it in TOPS, with `pip install tops`:

<!-- requires: tops -->
```python
import tops.dynamic as dps

ps = dps.PowerSystemModel(model=sim.model)
ps.init_dyn_sim()

assert len(ps.buses) == 74
```

The notebook `examples/Nordic44 TOPS Simulation.ipynb` walks through the whole chain on
Nordic44: it adds the machine dynamics, exports them as a CIM DY file, builds the TOPS model,
simulates it live with `LiveTops`, trips a line and reads the result by CIM object, limits included.

`examples/A small grid in TOPS.ipynb` starts from nothing instead: it creates a three-bus grid
in an empty repository, simulates it, then edits the graph while the simulation runs and lets
it follow.

`examples/Breakers, governors and PLLs in TOPS.ipynb` exports the breakers as `Switch` rows,
opens one live, writes what the simulation did back to the graph, then adds a governor and a PLL
to every bus.

## Keep a model up to date

Over a shared store other people keep changing the graph. Rebuilding the model
asks the store for everything again. `refresh()` reads again only what the
repository's [cache policy](caching.md) has expired, and says what changed:

<!-- skip -->
```python
exporter = get_exporter("tops", repo)
sim = exporter.build()

# ... later, once the policy has expired some values ...
delta = exporter.refresh()

for change in delta.changes:
    print(change.component, change.name, change.column, change.old, "->", change.new)
```

`sim.model` is **updated in place**, so whatever holds `sim` sees the new
values. The `SimDelta` lists:

- `changes`: each value that moved, by component, row name and column, with the
  mRID of the row's CIM object;
- `added` and `removed`: the `(component, row name)` of rows that came or went;
  where TOPS keeps a table per model, the component says which: `generators/GEN`,
  `gov/TGOV1`;
- `rebuilt` and `reason`: set when the structure changed, because rows came or
  went or any value in a `bus`, `from_bus` or `to_bus` column changed: a line
  or transformer moved to other buses, but also a load, shunt or machine moved
  to another bus. A running simulation cannot absorb that and has to start
  over. A change of any other value, such as the `P` of a load, is left for you
  to push into the simulation.

The delta is false when it holds no change, no added row and no removed row,
even if `rebuilt` is set, so test `delta.rebuilt` as well as `delta`. A change
of the model itself, such as the slack bus, is a `RowChange` whose `component`
is `"model"`, with an empty `name` and no mRID.

The cost follows the policy. A refresh with nothing expired costs no query. One
with expired objects reads them again in a single batch whatever the number of
tables, not a rebuild. Writing a rule per class keeps the equipment (EQ) out of
it and refreshes the set-points (SSH) on their own schedule.

`refresh(members=True)` also looks for equipment the store gained or lost. The
frames that stand for every instance of a class share one query, so on Nordic44
this costs one query; one per table is the most it can cost. Without it the
model keeps the equipment it was built with, and drops a piece only when its
object turns out to be gone.

`refresh()` raises a `RuntimeError` before `build()`. If the graph now holds
something the target cannot represent, it raises a `SimExportError` and leaves
the model as it was. `build()` starts again from the store: it discards
`exporter.tables` and reads every table anew.

An exporter that does not override `refresh()` gets a default that converts
again, compares the two models and copies the difference over the old one.
`delta.rebuilt` is then always set.

`SimModel`, `SimDelta`, `RowChange`, `SimExportError`, `Exporter`,
`get_exporter` and `register` are importable from `lazycim.sim`. `fail()` is a
method of `Exporter`.

```python
from lazycim.sim import SimDelta, SimExportError

exporter = get_exporter("tops", repo)
try:
    exporter.refresh()
except RuntimeError:
    pass
else:
    raise AssertionError("refresh() before build() must raise")

sim = exporter.build()
with repo.measure() as m:
    delta = exporter.refresh()
assert m.queries == 0 and not delta

assert not SimDelta(rebuilt=True)
assert issubclass(SimExportError, ValueError)
```

## Simulate live

`LiveTops` is the TOPS side of all this: it builds the model, starts the
simulation, follows the graph when it changes and answers questions about CIM
objects, so a script needs no TOPS code at all. It needs `pip install tops`, and
imports TOPS only when one is made.

<!-- requires: tops -->
```python
from lazycim.sim import LiveTops

grid = load_nordic44(create_dynamic=True)
live = LiveTops.from_repo(grid, plls=True)  # the options of get_exporter

live.step(20)  # 20 time steps, 5 ms each
print(f"{live.time:.2f} s")
```

Every reading takes the CIM object, or its mRID or name, and answers in
engineering units: a bus's voltage in kV and degrees, its frequency in Hz (with
`plls=True`), a line, transformer or switch's current in A at end 1 or 2.
`snapshot()` reads them all at once, with the mRID of each next to its array.

<!-- requires: tops -->
```python
node = next(iter(live.sim.ids["buses"].values()))
kv, degrees = live.voltage(node)  # a node or a terminal
hertz = live.frequency(node)
amps = abs(live.current("300KRISTIAN-FEDA", end=1))

snap = live.snapshot()
assert abs(hertz - 50.0) < 0.01  # Nordic44 starts in equilibrium
assert len(snap.buses) == len(snap.v_kv) == 89  # the 15 bays too: see below
```

A switch is opened and closed by CIM object. The graph is not written: what the
simulation did is there to read with `cim_changes()`, as `(mRID, property, value,
time)`, for you to write into the graph or not.

<!-- requires: tops -->
```python
breaker = "ARENDAL 300T1  AB_S"  # a name from live.sim.ids["switches"]
assert live.open(breaker) is True
assert live.open(breaker) is False  # it already is
live.step(5)

assert live.is_open(breaker)
print(live.cim_changes())  # [(mRID, "Switch.open", True, time)]

live.close(breaker)
assert [value for _, _, value, _ in live.cim_changes()] == [False]
```

Events scheduled by CIM object are the same, at times of `live.time`. A load
step is a disturbance of the simulation alone, so `cim_changes()` leaves it out,
and so it does what `follow()` read from the graph:

<!-- requires: tops -->
```python
live.events(
    [
        ["t", "object", "action", "kwargs"],
        [live.time + 0.01, "300KRISTIAN-FEDA", "disconnect", None],
    ]
)
live.step(10)

((mrid, prop, value, _),) = live.cim_changes()
assert (prop, value) == ("ACDCTerminal.connected", False)
assert mrid == live.sim.ids["lines"]["300KRISTIAN-FEDA"]
```

The graph steers the simulation too. `follow()` reads what changed in it (see
`refresh()` above), applies it to the running system and returns a line for each
change; a change a running system cannot absorb builds the system again at steady
state, and the time goes on.

<!-- requires: tops -->
```python
name, load = next(iter(live.sim.ids["loads"].items()))
repo_load = grid.from_mRID(load)
repo_load.p = repo_load.p + 10.0
grid.commit()

print(live.follow())  # ['load <name>: P set to ...']
```

Where the graph knows more than the simulation, `LiveTops` hands it over: the
permanent current limit of a branch end in A, and the breakers that cut it off,
which are what `open()` takes.

<!-- requires: tops -->
```python
limit = live.limit("300KRISTIAN-FEDA", end=1)  # None when the graph has none
assert limit is None or limit > 0
assert len(live.breakers_isolating("300KRISTIAN-FEDA", end=1)) == 1
```

### Islands

`LiveTops` exports with `unreachable="keep"` unless told otherwise, so a part
of the grid the slack bus no longer reaches stays in the model. A part cut off
while the simulation runs, say by protection tripping the lines that tie it to
the rest, is then an island of the running system: the lines are disconnected
live, as any other, and TOPS goes on with the island at its own frequency.
Bringing it back is a live `connect` too. Its buses are listed in
`live.sim.ids["de_energised"]` for as long as they are cut off.

TOPS cannot initialise a part that is cut off, so when the system is built a
part with nothing in it that draws or makes power, such as a bay between two
open breakers, is built joined by one of its branches, which is opened again
right away; a part with a load, a shunt or a machine is left out, and
`live.left_out` names its rows. Reconnecting a part that was left out builds
the system again; any other change to it is reported and not applied. Readings
of what was left out are `nan`, and commands and events on it are refused.

<!-- requires: tops -->
```python
assert live.left_out == {}  # Nordic44's 15 bays have nothing in them
assert len(live.built.events) == 15  # each opened again at time 0
```

`live.built` is what the running system was built from, as plain data: the
model handed to TOPS, and the events applied right after `init_dyn_sim()`. A
process of its own can build the same system from it.

For a clock-paced run, `live.realtime(speed=1)` returns TOPS's
`RealTimeSimulator`, going on from where the simulation is. While it runs
`open()`, `close()` and `follow()` hand their changes over as events between
frames, and a change that needs the system built again waits until it is stopped.

<!-- skip -->
```python
rts = live.realtime(speed=5)
rts.start()
live.open(breaker)  # applied before the next frame
...
rts.stop()
rts.join()
```

## Options

Pass them to `get_exporter`, after the repository.

| Option | Meaning | Default |
|---|---|---|
| `base_mva` | The system base, MVA | `1000` |
| `f` | The nominal frequency, Hz | `50` |
| `slack_bus` | The bus name to take the angle reference at | the bus of the largest machine in service |
| `load_model` | The TOPS model of every load | `"Z"` |
| `converters` | What a `PowerElectronicsConnection` (wind, solar, battery) becomes: `"vsc"`, a TOPS `VSC`; `"loads"`, a negative load (see [Wind, solar and other converters](#wind-solar-and-other-converters)) | `"vsc"` |
| `defaults` | Parameters the graph has none for: a dict, a function of the machine's or converter's name, a preset name (`"kundur"`, `"ieee39"`), or a list of them | none |
| `topology` | `"node_breaker"`: a bus per ConnectivityNode and a `Switch` per switch; `"bus_branch"`: nodes merged through closed switches | `"node_breaker"` |
| `switch_admittance` | Admittance of a closed switch, per unit on the system base: a positive number is a reactive admittance of that size, a complex number is taken as it is | `-1e4j`, a reactance of `1e-4` |
| `voltage_fallback` | What a machine with no voltage target regulates to: `None`, `"sv"` or `"nominal"` | `None` |
| `plls` | Add a PLL to every bus; a dict overrides its `T_filter` | `False` |
| `controllers` | Export governors, AVRs and PSSs | `True` |
| `add_controllers` | Give a machine the graph has no governor for a `TGOV1`, and one it has no exciter for a `SEXS`, from the preset in `defaults` | `False` |
| `unreachable` | What becomes of a part no branch in service joins to the slack bus: `"drop"` leaves it out, `"keep"` keeps its rows (see [Topology and switches](#topology-and-switches)) | `"drop"`; `"keep"` for `LiveTops` |

`defaults` is a dict of TOPS columns (`H`, `X_d`, ...) or a function returning
one. The function is called with the name of each machine and of each
converter, so one that looks names up must expect both. What the graph holds
always wins:

<!-- skip -->
```python
get_exporter("tops", repo, defaults={"H": 5.0, "D": 0.0, "X_d": 2.0, ...})
```

Parameters of a controller go under the name of its TOPS model, next to the
machine's:

<!-- skip -->
```python
defaults = {"H": 5.0, "IEEET1": {"T_r": 0.02}}
```

A graph with no dynamics at all can take the typical ones of a model TOPS ships.
`"kundur"` is the machine of Kundur's two-area system and `"ieee39"` the ten of
the New England system, each machine taking the set whose rated power is nearest;
each preset also holds the `TGOV1`, `SEXS` and `STAB1` parameters of its model, for
a controller that lacks one. A list layers them, the later over the earlier:

```python
bare = load_nordic44()  # no machine dynamics in the graph

sim = get_exporter("tops", bare, defaults="ieee39").build()
assert len(sim.model["generators"]["GEN"]) - 1 == 80

tuned = get_exporter("tops", bare, defaults=["ieee39", {"D": 1.0}]).build()
assert {row[7] for row in tuned.model["generators"]["GEN"][1:]} == {1.0}
```

The numbers are copied from TOPS 0.6's `k2a` and `ieee39_all_ctrl`, and a test
compares them with the models TOPS installs.

## What is exported

| TOPS table | From the graph |
|---|---|
| `buses` | ConnectivityNodes, or with `topology="bus_branch"` merged through the switches that conduct |
| `switches` | Every switch with two terminals, and each line with no impedance, as a `Switch`, `closed` or not |
| `lines` | `ACLineSegment`, in ohm and siemens over the whole line |
| `transformers` | Two-winding `PowerTransformer`, tap position included |
| `loads` | `ConformLoad`, `NonConformLoad`, `EnergyConsumer` |
| `shunts` | `LinearShuntCompensator`, by its sections in service |
| `generators` | `SynchronousMachine`, with its `SynchronousMachineTimeConstantReactance` |
| `vsc` | `PowerElectronicsConnection`, the wind, solar and battery units behind a converter, as a `VSC`; with `converters="loads"` they are rows of `loads` instead |
| `gov`, `avr`, `pss` | The governor, exciter and stabilizer of a machine, see [Controllers](#controllers) |
| `pll` | One `PLL1` per bus, with `plls=True` |

A load, shunt or machine with a disconnected terminal is left out. A line,
transformer or switch stays as a row that carries no current: `connected` is
false for a line or a transformer, `closed` for a switch. Taking one out of
service, or bringing it back, is then a change of value, which `refresh()`
reports and a running simulation can follow, not a change of structure.
`sim.ids["out_of_service"]` lists them, each mRID with the table of its row.

Anything the exporter cannot represent is an error, and one error names every
offender:

```
2 problems building the tops model:
  <mRID>: has 3 windings, only two are supported
  <mRID>: has no value for H, D, X_d, ...; add dynamics to the graph or pass defaults
```

Not yet exported: three-winding transformers, HVDC, static var compensators,
external network and equivalent injections. Equipment with terminals that has no
row is not an error, since the rest of the grid can still be simulated, but it
is not silent either: `sim.ids["not_exported"]` lists each mRID with its class,
and an `UnexportedEquipmentWarning` names the classes. Busbar sections,
junctions and grounds carry no power of their own and are not listed. To make
it an error:

<!-- skip -->
```python
import warnings
from lazycim.sim import UnexportedEquipmentWarning

warnings.simplefilter("error", UnexportedEquipmentWarning)
```

## Wind, solar and other converters

A `PowerElectronicsConnection` is a row of TOPS's `VSC`, whatever its units are
(`PhotoVoltaicUnit`, `PowerElectronicsWindUnit`, `BatteryUnit`). It injects the
`p` and `q` of the graph, as `P_setp` and `Q_setp` in MW and Mvar, through PI
controllers of its current, synchronised to the grid by a PLL. The graph's `p`
and `q` are what the unit draws, so a unit that generates 40 MW has `p = -40`
and `P_setp = 40`. Its mRID is in `sim.ids["vsc"]`.

CIM has no attribute for the controller, so its parameters come from `defaults`
under `"VSC"`, over a PLL of `T_pll = 0.1` s, a current lag of `T_i = 1` s and
gains `P_K_p`, `P_K_i`, `Q_K_p`, `Q_K_i` of 0.1:

<!-- skip -->
```python
get_exporter("tops", repo, defaults=["kundur", {"VSC": {"T_pll": 0.05}}])
```

A parameter the `VSC` does not have, a misspelt `T_PLL` say, is left out, and an
`UnknownDefaultWarning` names it; the column keeps its value.

A change of a unit's `p` or `q` is a change of value, which
[`LiveTops`](#simulate-live) follows by moving the converter's setpoint.

`converters="loads"` makes each a negative load of the `load_model` instead,
with its mRID in `sim.ids["loads"]`. That keeps the power flow and leaves out
the converter's dynamics.

## Topology and switches

By default (`topology="node_breaker"`) every ConnectivityNode is a bus and every
switch a row of TOPS's `Switch` table, named after the switch, with its mRID in
`sim.ids["switches"]`. `closed` says whether it conducts: it is false when the
graph has the switch open or one of its terminals disconnected. A line with no
impedance, which TOPS cannot take as a branch, is a `Switch` row too, with the
line's mRID. A breaker, a bus coupler included, is exactly one row, so
`ps.apply_event` can open or close it live.

```python
sim = get_exporter("tops", repo).build()

switches = sim.model["switches"]["Switch"]
assert len(sim.model["buses"]) - 1 == 74
assert len(switches) - 1 == 30  # breakers, disconnectors and a line with no impedance
assert all(row[3] for row in switches[1:])  # none is open: see below
```

<!-- requires: tops -->
```python
breaker = "ARENDAL 300T1  AB_S"  # a name from sim.ids["switches"]
ps.apply_event("switches", "Switch", breaker, "open")
```

A closed switch is a series reactance, `1e-4` per unit unless `switch_admittance`
says otherwise. TOPS's own default is a conductance, whose load flow has no
solution on a grid like Nordic44's. An open switch is not in the network at all.

TOPS solves one connected grid, so what no branch in service joins to the slack
bus is left out: the bays between open breakers, or a substation whose only line
is out. They are listed in `sim.ids["de_energised"]`, and the open breakers that
bound them go with them, which is why none of the 26 open breakers of Nordic44
is a row. Bringing such a part back adds rows, so `refresh()` says the model was
rebuilt and a running simulation starts over.

```python
assert len(sim.ids["de_energised"]) == 15  # the bays, with nothing else on them
```

`unreachable="keep"` keeps them instead, open breakers included: the model is
the grid as it is, and cutting a part off or bringing it back is a `connected`
or `closed` value that changed. TOPS cannot initialise such a model as it is;
`LiveTops` can (see [Islands](#islands)), and
`lazycim.sim.tops.drop_unreachable(model, dead)` leaves the parts out of it.

```python
kept = get_exporter("tops", repo, unreachable="keep").build()

assert len(kept.model["buses"]) - 1 == 74 + 15
assert len(kept.ids["de_energised"]) == 15
assert len(kept.ids["out_of_service"]) == 26  # the open breakers, as rows
```

With `topology="bus_branch"` the nodes that closed switches, and lines with no
impedance, join become one bus, so no switch is exported.

```python
merged = get_exporter("tops", repo, topology="bus_branch").build()

assert len(merged.model["buses"]) - 1 == 44
assert "switches" not in merged.model
```

## Voltage target

A machine regulates to its `RegulatingControl.targetValue`. One without it is an
error, unless `voltage_fallback` says what to use instead: `"sv"` is the voltage
the state variables hold at its terminal, or its bus's nominal voltage if the
graph has none, and `"nominal"` is one per unit. A target in the graph always
wins.

<!-- skip -->
```python
get_exporter("tops", repo, voltage_fallback="sv").build()
```

## Measuring frequency

`plls=True` adds a `PLL1` to every bus, named after it, with the bus's mRID in
`sim.ids["plls"]`. `plls={"T_filter": 0.05}` changes the filter time constant,
0.1 s by default.

```python
sim = get_exporter("tops", repo, plls=True).build()

assert len(sim.model["pll"]["PLL1"]) - 1 == 74  # the energised buses
```

## Controllers

The governors, exciters and stabilizers of the CGMES Dynamics profile are
exported with the machine they act on. Each is a row of its TOPS model, named
after the machine, with its mRID in `sim.ids["gov"]`, `["avr"]` or `["pss"]`.

| CIM class | TOPS model |
|---|---|
| `GovSteam0` | `gov.TGOV1` |
| `GovHydro1` | `gov.HYGOV` |
| `GovSteamSGO` | `gov.IEESGO` |
| `ExcSEXS` | `avr.SEXS` |
| `ExcSCRX` | `avr.SCRX` |
| `ExcIEEEDC1A` | `avr.IEEET1` |
| `PssIEEE1A` | `pss.STAB1` |

A controller is never exported with other dynamics than the graph gives it, so
what TOPS cannot represent is an error that says why:

- a class with no TOPS model, such as `GovCT1`;
- an `ExcIEEEDC1A` with a lead-lag (`tb` or `tc`), which `IEEET1` lacks;
- a `PssIEEE1A` with an input filter (`a1`, `a2`), a transducer (`t6`), unequal
  limits, or an input other than the speed.

`IEEET1` also needs `T_r`, which the CIM class has no attribute for. It is 0.02 s,
the value of TOPS's own K2A test, unless `defaults` says otherwise.
`controllers=False` leaves them all out.

A graph that has dynamics for its machines but no controllers leaves the frequency
unregulated: after a line trips, Nordic44's machines stay 0.09 Hz off nominal.
`add_controllers=True` gives each machine without a governor a `TGOV1`, and each
without an exciter a `SEXS`, with the parameters of the preset in `defaults`
(`add_controllers` needs one). A machine that has its own keeps it, and the
others are named after the machine, point at its mRID in `sim.ids["gov"]` and
`["avr"]`, and are listed in `sim.ids["added"]`, since the graph has no object
for them:

```python
sim = get_exporter("tops", repo, defaults="ieee39", add_controllers=True).build()

assert len(sim.model["gov"]["TGOV1"]) - 1 == 80
assert len(sim.ids["added"]) == 160  # a governor and an exciter for each machine
```

## Topology helpers

`lazycim.sim.topology` holds what the exporter uses, for working with a grid
before or after exporting it:

- `connectivity_buses(repo)` maps each ConnectivityNode to its bus;
- `out_of_service_branches(repo)` lists the lines, transformers and switches
  that carry no current now;
- `breakers_isolating(repo, mrid, end)` lists the breakers that cut a line end
  off, crossing closed disconnectors and stopping at a breaker.

`sim.ids["node_to_bus"]` maps every exported node to the bus it was merged into,
where `sim.ids["buses"]` only names the node a bus is called after.

```python
from lazycim.sim.topology import breakers_isolating, out_of_service_branches

sim = get_exporter("tops", repo, topology="bus_branch").build()

assert len(out_of_service_branches(repo)) == 26
line = sim.ids["lines"]["300KRISTIAN-FEDA"]
assert len(breakers_isolating(repo, line, 1)) == 1
assert len(sim.ids["node_to_bus"]) == 74  # nodes, into 44 buses
```

## Add a simulator

A target is a subclass of `Exporter` that reads the repository in `convert()`
and returns a `SimModel`. Report what cannot be mapped with `fail()` rather
than raising, so one build lists every problem. The topology helpers in
`lazycim.sim.topology` are shared.

Read through `self.tables.query(token).to_dataframe(...)` instead of `self.repo.query(...)`
to let `refresh()` follow the store: each table is kept as a frame. Keep
`convert()` a function of those tables and `refresh()` can call it again at no
cost in queries.

<!-- skip -->
```python
from lazycim import F, L
from lazycim.sim import Exporter, SimModel, register
from lazycim.sim.topology import connectivity_buses


@register("mysim")
class MySimExporter(Exporter):
    def convert(self):
        buses = connectivity_buses(self.repo)
        loads = self.tables.query(L.ConformLoads).to_dataframe(name=F.name, p=F.p)
        ...
        return SimModel(model, ids)
```

Then `get_exporter("mysim", repo)` finds it.
