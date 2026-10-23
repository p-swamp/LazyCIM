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

Automatic layouts are reproducible: the same `seed=` gives the same picture, on
any machine, and each island is laid out on its own, so editing one does not
move the others. A stress layout of an island larger than 300 nodes uses sparse
stress, in which a hundred pivots stand in for every pair: a 10,000-bus model is
laid out in seconds rather than not at all.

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
| `layout.geographic(projection=..., center=, parallels=)` | `"equirectangular"`, `"mercator"`, `"lambert"`, `"transverse_mercator"`, `"utm"` or `"native"`; see below |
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

### Map projections

A geographic layout reads the coordinate system each `Location` states
(`CoordinateSystem.crsUrn`). Longitude and latitude are projected; positions
already on a plane, such as UTM metres, are drawn as they are. The projection is
chosen once, on the layout, and kept in it with every parameter filled in, so
whatever is drawn on the map later goes through the same formula.

| `projection=` | Keeps | Good for |
| --- | --- | --- |
| `"auto"` (default) | equirectangular for degrees, `"native"` for a plane | |
| `"equirectangular"` | true scale along the centre latitude | a quick map |
| `"mercator"` | shapes, everywhere | web-map look |
| `"lambert"` | shapes, and scale between two standard parallels | a country in mid latitudes |
| `"transverse_mercator"`, `"utm"` | shapes, and scale along a central meridian | a grid that runs north to south |
| `"native"` | the positions as stated | data already projected |
| `"EPSG:3035"`, a `pyproj.CRS` | whatever that system keeps | a national or European grid (needs the `geo` extra) |

`center=(lon, lat)` and Lambert's `parallels=(lat1, lat2)` default to the middle
of the grid and to a sixth of the way into its span of latitude. Positions
stated in a projected system, such as UTM metres, are drawn as they are by
default; with the `geo` extra they can be drawn in any other projection, and
positions in several systems are brought onto one map.

```python exec="on" source="above" html="1" session="layout"
lambert = draw(
    nordic44,
    level="substation",
    layout=layout.geographic(projection="lambert"),
    attachments=False,
    style="ieee_1col",
    title="Nordic44, Lambert conformal conic",
)
print(lambert.layout.projection)
print(lambert.to_svg())
```

### Land and sea

`figure.land()` draws land under a map: Natural Earth's country outlines
(public domain, downloaded once) by default, or any GeoJSON file or object. The
outlines go through the layout's own projection, so they always match the grid,
and are cut to the map. `sea=` fills behind them, `fill=` and `edge=` change the
land and its coasts, and `colors=` gives countries a fill of their own, by the
property `by=` names them with (`"NAME"` in Natural Earth).

```python exec="on" source="above" html="1" session="layout"
on_land = draw(
    nordic44,
    level="substation",
    layout=layout.geographic(projection="lambert"),
    attachments=False,
    style="ieee_1col",
    title="Nordic44 on its land",
).land(
    sea="#dbe8f0",
    colors={"Norway": "#e3ecdf", "Sweden": "#ece6d8", "Finland": "#e6e1ec"},
)
assert on_land.scene.of_kind("land")
print(on_land.to_svg())
```

*Country outlines made with Natural Earth.* A map on a plane, such as UTM metres,
takes land too when the model states its coordinate system and the `geo` extra
is installed.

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
