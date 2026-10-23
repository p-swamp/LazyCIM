# Placing it

`layout=` says where the nodes go. It takes a name, a spec with options, or
positions of your own. Nodes a layout has no position for are placed among those
it has, so a partial layout is never an error.

```python exec="on" source="above" html="1" session="layout"
import os
import tempfile

from lazycim.demo import load_nordic44, load_toy
from lazycim.viz import Layout, draw, layout

repo = load_toy()
```

## By name

| `layout=` | Shape | Good for |
| --- | --- | --- |
| `"auto"` (default) | the kind's choice: radial for a forest, else stress | |
| `"stress"` | drawn distance follows hop distance | meshed grids |
| `"radial"` | rings around a root, a sector per subtree | radial distribution grids |
| `"layered"` | one row per voltage, highest on top | a clear voltage hierarchy |
| `"geographic"` | the model's coordinates (GL profile) | maps |
| `"diagram"` | a CIM diagram in the model (DL profile) | the authors' own drawing |

Automatic layouts are reproducible: the same `seed=` gives the same picture.

```python exec="on" source="above" html="1" session="layout"
print('<div style="display: flex; flex-wrap: wrap; gap: 1rem">')
for name in ("stress", "radial", "layered"):
    print(draw(repo, layout=name, title=name, legend=False).to_svg())
print("</div>")
```

## With options

When a name is not enough, a spec from `lazycim.viz.layout` carries the options:

| Spec | Options |
| --- | --- |
| `layout.radial(root=...)` | the node or container at the centre |
| `layout.geographic(projection=...)` | `"equirectangular"` (default) or `"mercator"` |
| `layout.diagram(name)` | which diagram, by name or mRID; `layout.diagrams(repo)` lists them |

```python exec="on" source="above" html="1" session="layout"
radial = draw(repo, layout=layout.radial(root="CN-1"))
assert radial.layout["CN-1"] == (0.0, 0.0)

nordic44 = load_nordic44()
print([d.name for d in layout.diagrams(nordic44)])

on_a_map = draw(
    nordic44,
    level="substation",
    layout=layout.geographic(projection="mercator"),
    attachments=False,
    style="ieee_2col",
    title="Nordic44 on its coordinates",
).region(label="Nordic grid")
schematic = draw(
    nordic44,
    level="substation",
    layout=layout.diagram("Nordic Synchronous Area"),
    attachments=False,
    style="ieee_2col",
    title="Nordic44 on its own diagram",
)
print(on_a_map.to_svg(), schematic.to_svg())
```

*Drawn from the Nordic44 test model, Statnett SF, licensed CC BY-NC-SA 4.0.* A
geographic layout keeps a line's bends as waypoints; a diagram layout turns a
diagram whose y axis points down the right way up, and takes a busbar's length
and direction for a single-line diagram's bar.

## Positions of your own

`figure.layout` is where everything went: a mapping from mRID to position. Move
a few nodes by hand, and the figure is drawn again where they now are, even if
it was shown before. Save it as a JSON sidecar, and pass the file back as
`layout=` to keep them where you put them. It is keyed by mRID, so it still
applies to another selection of the same grid.

```python exec="on" session="layout"
_home = os.getcwd()
os.chdir(tempfile.mkdtemp())  # keep the sidecar out of the docs
```

```python exec="on" source="above" html="1" session="layout"
figure = draw(repo)
figure.layout.update({"CN-1": (0, 0), "CN-2": (4, 0)})
figure.layout.save("toy.layout.json")

again = draw(repo, layout="toy.layout.json")
assert again.layout["CN-2"] == (4.0, 0.0)

handmade = draw(repo, layout=Layout({"CN-1": (0, 0), "CN-3": (0, -2)}))
assert set(handmade.layout.positions) == {"CN-1", "CN-2", "CN-3", "CN-4"}
```

```python exec="on" session="layout"
os.chdir(_home)
```

The sidecar is sorted and ends with a newline, so it diffs cleanly under version
control. A single-line diagram also keeps each bar's direction and length there;
see [Single-line diagrams](sld.md).
