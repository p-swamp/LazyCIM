# Simulator models

Turn a graph into the model a simulator reads, and keep that model up to date.
See [Simulator models](../guide/simulation.md) for how to use it and
[Simulator exporters](../internals/sim.md) for how it works.

```python
from lazycim.sim import get_exporter

assert callable(get_exporter)
```

## The exporter and its results

::: lazycim.sim.base
    options:
      show_root_heading: false
      members_order: source

## The TOPS exporter

::: lazycim.sim.tops
    options:
      show_root_heading: false
      members_order: source
