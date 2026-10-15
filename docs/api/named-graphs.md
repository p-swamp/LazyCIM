# Named graphs

Which named graph of a store holds each CGMES profile and each vocabulary. See
[Named graphs](../guide/named-graphs.md) for the walk-through.

```python
import lazycim

for name in ("GraphLayout", "NamedGraphWarning", "UnownedPredicateError"):
    assert name in lazycim.__all__
```

::: lazycim.graphs
    options:
      show_root_heading: false
      members_order: source
