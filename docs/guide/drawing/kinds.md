# A kind of your own

`kind="topology"` and `kind="sld"` are two registered kinds of drawing, and you
can add another. A kind is a function that turns a graph and its layout into a
scene, registered under a name with the defaults that suit it. Once registered,
`draw(kind=...)`, `query.draw(...)` and every figure method work with it.

```python exec="on" source="above" html="1" session="kinds"
from lazycim.demo import load_toy
from lazycim.viz import draw, register_kind
from lazycim.viz.kinds import kinds
from lazycim.viz.topology import build_topology_scene


@register_kind("sketch", labels="nodes", method="radial")
def build_sketch(graph, layout, **options):
    """A topology without legend or loads, for a quick sketch."""
    options |= {"legend": False, "attachments": False}
    return build_topology_scene(graph, layout, **options)


assert "sketch" in kinds()

figure = draw(load_toy(), kind="sketch", title="A sketch")
assert figure.scene.of_kind("legend") == []
print(figure.to_svg())
```

The builder receives the graph after selection, its layout, and the options:
`style`, `overlays`, `labels`, `overlap`, `title`, `legend` and `attachments`.
It returns a `Scene`; building on `build_topology_scene`, or subclassing the
scene builder in `lazycim.viz.builder.base` as the single-line diagram does, is
the short way to one.

`register_kind` takes the kind's defaults:

| Default | Means |
| --- | --- |
| `labels` | what gets a label when `labels=` is not given |
| `method` | the automatic layout `layout="auto"` runs |
| `snap_to_grid` | snap an automatic stress layout to whole grid cells |
| `switches` | draw switches by default; `False` means never |
| `check` | a function that raises for options the kind cannot draw, called by `draw` at once |

Running the cell that registers a kind again, after an edit, replaces it. A
different function under a name already taken is refused unless you pass
`replace=True`, and `unregister_kind` takes a kind away again:

```python exec="on" source="above" session="kinds"
from lazycim.viz import unregister_kind

unregister_kind("sketch")
assert "sketch" not in kinds()
```
