# Simulator models

`lazycim.sim` reads a repository and returns the model a power system
simulator expects, as plain Python data. Nothing in it imports the simulator,
so the result also serves tools that are not written in Python.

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

<!-- skip -->
```python
import tops.dynamic as dps

ps = dps.PowerSystemModel(model=sim.model)
ps.init_dyn_sim()
```

The notebook `examples/Nordic44 TOPS Simulation.ipynb` walks through the whole chain on
Nordic44: it adds the machine dynamics, exports them as a CIM DY file, builds the TOPS model,
trips a line and plots the response.

`examples/A small grid in TOPS.ipynb` starts from nothing instead: it creates a three-bus grid
in an empty repository, simulates it, then edits the graph and simulates again.

## Options

Pass them to `get_exporter`, after the repository.

| Option | Meaning | Default |
|---|---|---|
| `base_mva` | The system base, MVA | `1000` |
| `f` | The nominal frequency, Hz | `50` |
| `slack_bus` | The bus name to take the angle reference at | the bus of the largest machine in service |
| `load_model` | The TOPS model of every load | `"Z"` |
| `defaults` | Dynamic parameters for machines the graph has none for | none |

`defaults` is a dict of TOPS columns (`H`, `X_d`, ...) or a function of the
machine's name returning one. What the graph holds always wins:

<!-- skip -->
```python
get_exporter("tops", repo, defaults={"H": 5.0, "D": 0.0, "X_d": 2.0, ...})
```

## What is exported

| TOPS table | From the graph |
|---|---|
| `buses` | ConnectivityNodes merged through the switches that conduct |
| `lines` | `ACLineSegment`, in ohm and siemens over the whole line |
| `transformers` | Two-winding `PowerTransformer`, tap position included |
| `loads` | `ConformLoad`, `NonConformLoad`, `EnergyConsumer` |
| `shunts` | `LinearShuntCompensator`, by its sections in service |
| `generators` | `SynchronousMachine`, with its `SynchronousMachineTimeConstantReactance` |

Equipment with a disconnected terminal is left out, so a model built after a
switch operation follows it.

Anything the exporter cannot represent is an error, and one error names every
offender:

```
2 problems building the tops model:
  <mRID>: has 3 windings, only two are supported
  <mRID>: has no value for H, D, X_d, ...; add dynamics to the graph or pass defaults
```

Not yet exported: three-winding transformers, HVDC, static var compensators,
equivalent injections, and governors, AVRs and PSSs.

## Add a simulator

A target is a subclass of `Exporter` that reads the repository in `convert()`
and returns a `SimModel`. Report what cannot be mapped with `fail()` rather
than raising, so one build lists every problem. The topology helpers in
`lazycim.sim.topology` are shared.

<!-- skip -->
```python
from lazycim import F, L
from lazycim.sim import Exporter, SimModel, register
from lazycim.sim.topology import connectivity_buses


@register("mysim")
class MySimExporter(Exporter):
    def convert(self):
        buses = connectivity_buses(self.repo)
        loads = self.repo.query(L.ConformLoads).to_dataframe(name=F.name, p=F.p)
        ...
        return SimModel(model, ids)
```

Then `get_exporter("mysim", repo)` finds it.
