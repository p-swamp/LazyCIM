# Drawing

LazyCIM can draw a model as a figure for a paper: a topology graph of nodes
and the lines, transformers and switches between them, in PDF, SVG or PNG.

Drawing needs the `viz` extra, which adds networkx, matplotlib and plotly. All of
them are pure Python:

```bash
pip install 'LazyCIM[viz]'
```

Without it, `import lazycim.viz` still works, and asking for something that
needs the extra says what to install.

```python exec="on" source="above" html="1" session="drawing"
from lazycim import F, L
from lazycim.demo import load_toy
from lazycim.viz import GridGraph, draw_topology

repo = load_toy()
```

## A first figure

```python exec="on" source="above" html="1" session="drawing"
figure = draw_topology(repo, title="Toy grid")

assert len(figure.graph.nodes) == 4
assert len(figure.graph.branches) == 3

print(figure.to_svg())  # puts the figure on this page
```

`draw_topology` returns a `Figure`. In a notebook it shows itself; to write it
to disk, pick the format with the extension:

```python exec="on" source="above" html="1" session="drawing"
import tempfile
from pathlib import Path

with tempfile.TemporaryDirectory() as directory:
    pdf = figure.save(Path(directory) / "toy.pdf")
    svg = figure.save(Path(directory) / "toy.svg")
    png = figure.save(Path(directory) / "toy.png", dpi=600)

    assert pdf.read_bytes().startswith(b"%PDF")
    assert b"<svg" in svg.read_bytes()
    assert png.read_bytes().startswith(b"\x89PNG")
```

`to_svg()` returns the same drawing as markup, which is how the figures on this
page are made: each example below runs when the documentation is built, and the
figure under it is what its code produced.

PDF and SVG are written without timestamps, so saving the same figure twice
gives identical files and a figure under version control does not churn.

## What the pieces are

Everything is drawn from a `GridGraph`: plain data holding nodes, the branches
between them, and the loads, generators and shunts attached to nodes. It has no
reference to the repository, so you can inspect it, select from it and test it
without drawing anything.

```python exec="on" source="above" html="1" session="drawing"
from lazycim.viz import GridGraph

graph = GridGraph.from_repository(repo)

assert graph.level == "node"
assert sorted(b.name for b in graph.branches.values()) == [
    "NORTH-SOUTH-1",
    "NORTH-SOUTH-2",
    "SOUTH-TIE-LINE",
]
assert graph.neighbors("CN-3") == {"CN-1", "CN-4"}
```

Extraction reads the model with a few bulk projections, so its cost follows
the number of kinds of equipment and not the number of objects.

### What a node is

A node is a point where equipment meets. The `level` says which CIM object that
is:

| `level` | A node is | Use it for |
| --- | --- | --- |
| `"bus"` | an electrical bus | the usual bus-branch picture |
| `"node"` | a CIM connectivity node | node-breaker detail, switches included |
| `"substation"` | a whole substation | a transmission overview |
| `"auto"` (default) | the finest the model has | topological nodes, then connectivity nodes |

The toy model has no topological nodes, so `"auto"` gave connectivity nodes
above.

## Choosing what to draw

Four ways to pick part of a grid, which combine with `&` (both), `|` (either)
and `-` (the first without the second):

```python exec="on" source="above" html="1" session="drawing"
from lazycim.viz import select

# Everything within one line of a node.
figure = draw_topology(repo, select=select.around("CN-3", hops=1))
assert set(figure.graph.nodes) == {"CN-1", "CN-3", "CN-4"}
print(figure.to_svg())

# Inside containers: substations, voltage levels, regions.
# select.containers("SUB-NORTH")

# A voltage range. Loads and generators on the nodes left out move onto the
# nearest node kept, so a distribution network still shows as demand.
# select.voltage(min_kv=300)

# Both at once.
neighbourhood = select.around("CN-3", hops=2) & select.voltage(min_kv=300)
figure = draw_topology(repo, select=neighbourhood)
assert len(figure.graph.nodes) == 4
```

Objects can be given as mRIDs, as repository objects, or as a query. A query
stands for everything it matches, plus whatever connects those objects:

```python exec="on" source="above" html="1" session="drawing"
tie = repo.query(L.ACLineSegments).where(F.name == "SOUTH-TIE-LINE")

figure = draw_topology(repo, select=tie)
assert set(figure.graph.nodes) == {"CN-3", "CN-4"}
```

Every query has a shortcut for that:

```python exec="on" source="above" html="1" session="drawing"
figure = tie.draw(title="The tie line")
assert set(figure.graph.nodes) == {"CN-3", "CN-4"}
```

An empty selection is an error rather than an empty page:

```python exec="on" source="above" html="1" session="drawing"
try:
    draw_topology(repo, select=select.containers("nowhere"))
except ValueError as error:
    assert "selection is empty" in str(error)
else:
    raise AssertionError("expected a ValueError")
```

## Layout

Positions come from an automatic layout. All of them are reproducible: the same
seed gives the same picture.

| `layout=` | Shape | Good for |
| --- | --- | --- |
| `"auto"` | radial for a forest, stress otherwise | the default |
| `"stress"` | drawn distance follows hop distance (Kamada-Kawai) | meshed grids |
| `"radial"` | rings around a root, a sector per subtree | radial distribution grids |
| `"layered"` | one row per voltage, highest on top | a clear voltage hierarchy |

```python exec="on" source="above" html="1" session="drawing"
from lazycim.viz import layout

radial = draw_topology(repo, layout=layout.radial(root="CN-1"), seed=3)
assert radial.layout["CN-1"] == (0.0, 0.0)

print('<div style="display: flex; flex-wrap: wrap; gap: 1rem">')
for name, spec in (
    ("stress", "stress"),
    ("radial", layout.radial(root="CN-1")),
    ("layered", "layered"),
):
    shown = draw_topology(repo, layout=spec, title=name, legend=False)
    print(shown.to_svg())
print("</div>")
```

### Keeping a layout

A layout is a mapping from mRID to position, and saves as a small JSON sidecar.
Tune a few nodes by hand, save it, and every later figure keeps them where you
put them. Nodes the sidecar lacks are placed around the ones it has.

```python exec="on" source="above" html="1" session="drawing"
figure = draw_topology(repo)
figure.layout.update({"CN-1": (0, 0), "CN-2": (4, 0)})

with tempfile.TemporaryDirectory() as directory:
    sidecar = Path(directory) / "toy.layout.json"
    figure.layout.save(sidecar)

    again = draw_topology(repo, layout=sidecar)

assert again.layout["CN-1"] == (0.0, 0.0)
assert again.layout["CN-2"] == (4.0, 0.0)
assert set(again.layout.positions) == {"CN-1", "CN-2", "CN-3", "CN-4"}
```

The sidecar is sorted and ends with a newline, so it diffs cleanly. Because it
is keyed by mRID, it still applies to a different selection of the same grid.

## For a paper

`style` takes a preset sized to a publisher's column:

| Preset | Width |
| --- | --- |
| `ieee_1col` (default) | 88.9 mm |
| `ieee_2col` | 181.9 mm |
| `elsevier_1col` | 90 mm |
| `elsevier_1_5col` | 140 mm |
| `elsevier_2col` | 190 mm |
| `screen` | 203 mm |

Text, lines and markers are sized in points at the *printed* size, so a 7 pt label is
7 pt on the page. The height follows the shape of the drawing, within limits.

```python exec="on" source="above" html="1" session="drawing"
figure = draw_topology(repo, style="ieee_2col")

assert round(figure.scene.width / 72 * 25.4, 1) == 181.9
```

Voltages get fixed Okabe-Ito colours, chosen to stay apart under colour
blindness, by voltage band rather than by rank: a 420 kV line is the same colour
in every figure. Each preset has a grayscale twin, named with `_gray`
(`"ieee_1col_gray"`), that separates the bands by dash pattern and node
marker as well as by shade, so the figure survives a black-and-white printer:

```python exec="on" source="above" html="1" session="drawing"
gray = draw_topology(repo, style="ieee_1col_gray")

lines = gray.scene.of_kind("branch")
assert all(line.color[1:3] == line.color[3:5] == line.color[5:7] for line in lines)

print(gray.to_svg())
```

Adjust a preset with `with_`:

```python exec="on" source="above" html="1" session="drawing"
from lazycim.viz import Style

wide = Style().with_(width_in=5.0, font_size=8.0)
figure = draw_topology(repo, style=wide)
assert figure.scene.width == 360.0
```

## On top of the grid

A figure's methods add to it: values as colour, highlights, notes, regions,
braces and marks. Each changes the figure and returns it, so they can be called
one by one or chained, as on a matplotlib axes. They name elements by mRID, by
repository object, by query, or by a selection.

```python exec="on" source="above" html="1" session="drawing"
figure = (
    draw_topology(repo)
    .values({"LINE-1": 0.45, "LINE-2": 0.92, "LINE-3": 0.60}, label="Loading (p.u.)")
    .highlight("LINE-2")
    .callout("N-1 overload", "LINE-2")
    .mark("LINE-3", kind="outage")
    .region("CN-3", "CN-4", label="South")
)

assert len(figure.scene.of_kind("callout")) == 1
assert len(figure.scene.of_kind("highlight")) == 1
assert len(figure.scene.of_kind("mark")) == 1

print(figure.to_svg())
```

Values are coloured with a perceptually uniform, colour-blind-safe map
(`cividis`) and get a colour bar; in grayscale they use shades. Pass `cmap`, `vmin`
and `vmax` to change the scale, and `target="node"` or `"branch"` to colour one
kind only.

A dict cannot be keyed by repository objects, which are not hashable, so give
pairs instead:

```python exec="on" source="above" html="1" session="drawing"
line = repo.query(L.ACLineSegments).first()

by_object = draw_topology(repo).values([(line, 0.7)], label="Share")
assert by_object.scene.meta["values"][line.mRID] == {"Share": 0.7}
```

## Labels

By default each station is labelled once, by the name of its substation, at its
highest-voltage node. Labels never overlap each other, the markers or, where it
can help it, the lines. One that finds no room nearby is left out of the figure
rather than drawn over something, and counted:

```python exec="on" source="above" html="1" session="drawing"
figure = draw_topology(repo, labels="stations")

assert isinstance(figure.scene.meta["dropped_labels"], list)
```

`overlap="keep"` never drops a label and instead pushes it further out on a
leader line; `labels="nodes"` labels every node; `labels="none"` turns them off.

## Switches and attachments

Two defaults keep a bus-branch figure readable:

- **Switches** are left out above connectivity-node level, along with any node
  only a switch reached. An open disconnector joins nothing electrically, and
  drawn as an edge it pulls the layout into a hairball. Pass `switches=True` to
  draw them, with open and closed shown differently.
- **Loads, generators and shunts** are drawn as small symbols beside their node,
  unless the figure is crowded: more than ten nodes per inch of width. Pass
  `attachments=True` to draw them anyway.

## Single-line diagrams

`draw_sld` draws the grid the way a protection or planning engineer sketches it:
each bus is a **thick bar**, links leave a bar at right angles from **ports** along
it and run in right angles to the next bar, generators, loads and shunts hang from
the bars on short stubs, and transformers sit on their links. It takes the same
arguments as `draw_topology`, and `query.draw("sld")` is the shortcut.

It draws at **bus level**: one topological node is one bar, and switches are not
drawn. The inside of a substation, with its breakers and disconnectors, is a
different picture.

### A hand-arranged diagram

Positions come from a layout, which can also say which nodes are bars, which way
they run and how long they are. Here is the two-area four-machine system, a
standard benchmark, built in a few lines and arranged by hand. The topology could
as well come from a model; only the arrangement is by hand.

```python exec="on" source="above" html="1" session="sld"
from lazycim.viz import GridBranch, GridGraph, GridNode, Layout, draw_sld, overlay
from lazycim.viz.graph import Attachment

kv = {1: 20, 2: 20, 3: 20, 4: 20, 5: 230, 6: 230, 7: 230, 8: 230, 9: 230, 10: 230, 11: 230}
nodes = {str(b): GridNode(str(b), str(b), "bus", float(v)) for b, v in kv.items()}

links = [("T1", "transformer", 1, 5), ("T2", "transformer", 2, 6),
         ("T3", "transformer", 3, 11), ("T4", "transformer", 4, 10),
         ("L5-6", "line", 5, 6), ("L6-7", "line", 6, 7),
         ("L7-8a", "line", 7, 8), ("L7-8b", "line", 7, 8),
         ("L8-9a", "line", 8, 9), ("L8-9b", "line", 8, 9),
         ("L9-10", "line", 9, 10), ("L10-11", "line", 10, 11)]
branches = {
    key: GridBranch(key, key, kind, "ACLineSegment", (str(a), str(b)), 230.0)
    for key, kind, a, b in links
}

attachments = {
    f"G{n}": Attachment(f"G{n}", f"G{n}", "generator", "SynchronousMachine", str(n))
    for n in (1, 2, 3, 4)
}
attachments |= {
    "L7": Attachment("L7", "L7", "load", "ConformLoad", "7"),
    "L9": Attachment("L9", "L9", "load", "ConformLoad", "9"),
    "C7": Attachment("C7", "C7", "shunt", "LinearShuntCompensator", "7"),
    "C9": Attachment("C9", "C9", "shunt", "LinearShuntCompensator", "9"),
}
grid = GridGraph("bus", nodes, branches, attachments)

positions = Layout(
    {"1": (0, 4), "5": (2.5, 4), "6": (5, 4), "7": (8, 4), "8": (11, 4), "9": (14, 4),
     "10": (17, 4), "11": (19.5, 4), "3": (22, 4), "2": (5, 1.5), "4": (17, 1.5)},
    bars={"1": ("v", 1.2), "3": ("v", 1.2), "5": ("v", 1.2), "6": ("v", 1.2),
          "10": ("v", 1.2), "11": ("v", 1.2),
          "7": ("v", 2.6), "8": ("v", 2.6), "9": ("v", 2.6),
          "2": ("h", 1.2), "4": ("h", 1.2)},
)

diagram = draw_sld(
    grid,
    layout=positions,
    style="ieee_2col",
    title="Two-area system",
)
diagram.callout("TCSC", "L8-9a").callout("P-POD", "9", to="L9-10")
diagram.brace("1", "2", "5", "6", label="Area 1")
diagram.brace("3", "4", "10", "11", label="Area 2")

assert diagram.scene.meta["bar_overlaps"] == 0
assert len(diagram.scene.of_kind("bar")) == 11

print(diagram.to_svg())
```

*The two-area four-machine benchmark, drawn by `draw_sld`.* Bars 7, 8 and 9 run
vertically, the rest horizontally or vertically as given; the parallel circuits
get separate ports and run side by side; a link to the bar directly in line leaves
from the end of the bar and runs straight.

### How it decides

- **Bars.** A node is a bar, horizontal unless `layout.bars` says otherwise. A bar
  not given a length is sized to its busier side, one pitch per port plus one.
- **Ports.** Links leave from the side their far end lies on, in the order of that
  far end along the bar, so links that go off in opposite directions never cross at
  the bar. A bar directly in line, beyond an end, is joined from that end. Loads,
  generators and shunts take the quieter side, and on a vertical bar the lower
  ports.
- **Links.** Between facing ports a link goes out, makes one jog across the channel
  between the bars, and goes in. Links sharing a channel get separate tracks, ordered
  so they do not cross unless they have to; ports on one side get a U round the
  outside, short ones inside long ones. Waypoints in the layout are kept, with a
  corner wherever two are not aligned.
- **Equipment.** A transformer or series compensator sits in the middle of the
  longest straight run of its link, facing along it, and each half of a transformer
  link takes the colour of its own voltage.

### From automatic to hand-made

The automatic arrangement (the stress layout, snapped to a grid) is readable, not
pretty. The way to a diagram worth printing is a round trip:
draw it, save the layout, edit the positions and bar lengths in the JSON file, and
draw again.

```python
with tempfile.TemporaryDirectory() as directory:
    sidecar = Path(directory) / "twoarea.layout.json"
    diagram.layout.save(sidecar)

    text = sidecar.read_text(encoding="utf-8")
    assert '"bars"' in text

    again = draw_sld(grid, layout=sidecar, style="ieee_2col")

assert again.layout.bars == diagram.layout.bars
assert again.layout["7"] == diagram.layout["7"]
```

A CIM diagram layout can supply the arrangement too. `layout="diagram"` takes
positions from a diagram in the model, and a node drawn there as a busbar line
brings its length and direction with it.

## Testing what you drew

The figure is built from plain data, so you can check it without looking at
pixels. `figure.scene` is a list of primitives in page coordinates (points):

```python exec="on" source="above" html="1" session="drawing"
from lazycim.viz.scene import Marker, Polyline

figure = draw_topology(repo)

nodes = [p for p in figure.scene.primitives if isinstance(p, Marker) and p.kind == "node"]
lines = [p for p in figure.scene.primitives if isinstance(p, Polyline) and p.kind == "branch"]
assert len(nodes) == 4
assert len(lines) == 3
```

## The Nordic44 grid

The figures in this section are drawn from the real Nordic44 test grid, which the
page downloads when the documentation is built. Each carries its licence in the
caption, because a figure drawn from the data is a derivative of it.

```python exec="on" source="above" html="1" session="drawing"
from lazycim.demo import load_nordic44

nordic44 = load_nordic44()

CAPTION = (
    "Drawn from the Nordic44 test model, Statnett SF "
    "(github.com/statnett/Nordic44), licensed CC BY-NC-SA 4.0: "
    "non-commercial use, with attribution and share-alike."
)


def show(figure, caption):
    """Print a figure and its caption as HTML, for the documentation."""
    print("<figure>", figure.to_svg(), sep="\n")
    print(f"<figcaption>{caption} {CAPTION}</figcaption></figure>")


figure = draw_topology(nordic44, style="ieee_2col", title="Nordic44")

assert figure.graph.level == "bus"
assert len(figure.graph.nodes) == 45

show(figure, "<b>The whole grid</b>, one node per bus, in the IEEE two-column preset.")
```

### Zooming in

A connectivity-node drawing of one substation shows its internal structure: the
nodes of Arendal, and the breakers and disconnectors between them, closed ones
filled and open ones hollow. This is the topology graph of the substation, not
yet a single-line diagram with busbars and bays.

```python exec="on" source="above" html="1" session="drawing"
detail = GridGraph.from_repository(nordic44, level="node")
arendal = next(
    n.substation for n in detail.nodes.values() if n.substation.name == "ARENDAL"
)

inside = draw_topology(
    nordic44,
    level="node",
    select=select.containers(arendal.id),
    labels="nodes",
    style="ieee_2col",
    title="Arendal substation",
)

assert len(inside.graph.nodes) == 15
assert any(b.closed is False for b in inside.graph.branches.values())

show(inside, "<b>Inside Arendal substation</b>, at connectivity-node level.")
```

And the substation in its surroundings, two lines out, with the transformers
that step 420 kV down to 300 kV:

```python exec="on" source="above" html="1" session="drawing"
around = draw_topology(
    nordic44,
    select=select.around(arendal.id, hops=2),
    style="ieee_2col",
    title="Around Arendal",
)

assert arendal.id in {c.id for n in around.graph.nodes.values() for c in n.containers}

show(around, "<b>Arendal and its neighbourhood</b>, two lines out.")
```

### Other selections

The 420 kV backbone, and one node per substation:

```python exec="on" source="above" html="1" session="drawing"
backbone = draw_topology(nordic44, select=select.voltage(min_kv=400))
assert {n.nominal_kv for n in backbone.graph.nodes.values()} == {420.0}

overview = draw_topology(nordic44, level="substation", style="ieee_2col")
assert len(overview.graph.nodes) == 44

show(overview, "<b>One node per substation</b>, 44 in all.")
```

### On a map, and on the model's own drawing

Nordic44 carries two kinds of position. Its **geographical** profile gives
coordinates for each substation and the bends of each line;
`layout="geographic"` projects them onto a plane, equirectangular by default or
with `layout=layout.geographic(projection="mercator")`. `figure.region()`, given nothing to outline, wraps the result in a
soft outline of where the grid reaches, from the nodes alone, so no map data is
needed.

```python exec="on" source="above" html="1" session="drawing"
on_a_map = draw_topology(
    nordic44,
    level="substation",
    layout="geographic",
    attachments=False,
    style="ieee_2col",
    title="Geographic layout",
).region(label="Nordic grid")

assert on_a_map.layout.coordinate_system == "geographic"
assert len(on_a_map.layout) == 44

show(on_a_map, "<b>Substations at their coordinates</b>, true proportions.")
```

Its **diagram layout** profile holds the schematic drawings the model's authors
made. `layout="diagram"` follows the one that shows most of your graph, and
`layout=layout.diagram(name)` a given one:

```python exec="on" source="above" html="1" session="drawing"
schematic = draw_topology(
    nordic44,
    level="substation",
    layout=layout.diagram("Nordic Synchronous Area"),
    attachments=False,
    style="ieee_2col",
    title="The model's own diagram",
)

assert schematic.layout.coordinate_system == "diagram"

show(schematic, "<b>Following the model's diagram layout</b>, named by its authors.")
```

Either way, nodes the model has no position for are placed among those that do,
and a model with none at all falls back to an automatic layout with a warning.

### A solved case

A model with state variables can be drawn with its results. Name the result,
and LazyCIM reads `SvVoltage`, `SvPowerFlow` and the current limits with a few
bulk queries:

| Call | Shows |
| --- | --- |
| `figure.values("voltage")` | node voltage in kV, as colour |
| `figure.values("angle")` | node voltage angle in degrees, as colour |
| `figure.values("loading")` | current over the lowest current limit, as colour on each branch |
| `figure.flows()` | an arrow along each branch, pointing the way active power flows |

```python exec="on" source="above" html="1" session="drawing"
solved = draw_topology(
    nordic44,
    style="ieee_2col",
    layout="diagram",
    attachments=False,
    title="A solved case",
)
solved.values("voltage").values("loading").flows()

assert len(solved.scene.of_kind("flow_arrow")) > 50
assert solved.scene.meta["values"]

show(solved, "<b>Voltage, loading and active power flow</b> from the model's state variables.")
```

The functions behind them are in `lazycim.viz.results`.
Loading is read at the first terminal of a branch that has a result, and a
branch with no rating is left out of it.

### Interactive

`Figure.to_plotly()` gives a Plotly figure for exploring: pan, zoom, and hover a
node or branch for its mRID, name, voltage and values. It is for looking, not
for editing: nothing drags. `figure.save("grid.html")` writes it as a page.

```python exec="on" source="above" html="1" session="drawing"
exploring = draw_topology(
    nordic44,
    select=select.around(arendal.id, hops=2),
    style="screen",
).values("voltage")

print(exploring.to_plotly().to_html(full_html=False, include_plotlyjs="cdn"))
print(f"<p><small>{CAPTION}</small></p>")
```

### For LaTeX

`figure.save("grid.tex")` writes a standalone document, and `grid.tikz` the bare
picture to `\input` in your paper. The output is plain TikZ: it needs only
`tikz` and its `shapes.geometric` library, and the symbols are drawn from the
same shapes as in the PDF, so the two agree. One point is one point, so the
figure is as large in the document as it was drawn; scale it as you would any
picture.

```python
with tempfile.TemporaryDirectory() as directory:
    picture = figure.save(Path(directory) / "nordic44.tikz")
    document = figure.save(Path(directory) / "nordic44.tex")

    assert picture.read_text(encoding="utf-8").startswith("% LazyCIM figure")
    assert "\\documentclass" in document.read_text(encoding="utf-8")
```

```latex
\usepackage{tikz}
\usetikzlibrary{shapes.geometric}
% ...
\begin{figure}
  \centering
  \input{nordic44.tikz}
  \caption{The Nordic44 test grid.}
\end{figure}
```

### As a single-line diagram

```python exec="on" source="above" html="1" session="drawing"
from lazycim.viz import draw_sld

substations = draw_sld(
    nordic44,
    level="substation",
    layout="diagram",
    style="ieee_2col",
    title="Nordic44 as a single-line diagram",
)

assert len(substations.scene.of_kind("bar")) == 44

show(substations, "<b>One bar per substation</b>, on the model's own diagram layout.")
```

The automatic result is what it is on a grid this size: many circuits between few
substations. Save the layout and tidy it, or draw a part of the grid
(`select.around(...)`, `select.voltage(...)`) where a diagram has room.

!!! note "Nordic44 is licensed CC BY-NC-SA 4.0"

    Figures drawn from Nordic44 are derived from it and carry the same licence:
    non-commercial use, with attribution and share-alike. See
    [Data licensing](../project/data-licensing.md). Building this page downloads
    the model into the cache, as `lazycim.demo` does everywhere else, so the
    documentation build needs network access.
