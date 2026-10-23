# Single-line diagrams

`draw(..., kind="sld")`, or `draw_sld`, draws the grid the way a planning or
protection engineer sketches it: each bus is a **thick bar**, links leave a bar
at right angles from **ports** along it and run at right angles to the next bar,
generators, loads and shunts hang from the bars on short stubs, and transformers
sit on their links. It takes everything `draw` takes, and `query.draw("sld")` is
its shortcut.

It draws at bus level, `level="bus"` or `"substation"`: one bus is one bar, and
switches are not drawn. Left at `"auto"`, it takes buses when the model has them,
else substations. The breakers and disconnectors inside a substation are a
topology at `level="node"`.

## A hand-arranged diagram

Positions come from a layout, which can also say which way each bar runs and how
long it is. Here is the two-area four-machine benchmark, built in a few lines
and arranged by hand. The grid could as well come from a model; only the
arrangement is by hand.

```python exec="on" source="above" html="1" session="sld"
from lazycim.viz import GridBranch, GridGraph, GridNode, Layout, draw
from lazycim.viz.graph import Attachment

kv = {1: 20, 2: 20, 3: 20, 4: 20} | {b: 230 for b in range(5, 12)}
nodes = {str(b): GridNode(str(b), str(b), "bus", float(v)) for b, v in kv.items()}

links = [
    ("T1", "transformer", 1, 5),
    ("T2", "transformer", 2, 6),
    ("T3", "transformer", 3, 11),
    ("T4", "transformer", 4, 10),
    ("L5-6", "line", 5, 6),
    ("L6-7", "line", 6, 7),
    ("L7-8a", "line", 7, 8),
    ("L7-8b", "line", 7, 8),
    ("L8-9a", "line", 8, 9),
    ("L8-9b", "line", 8, 9),
    ("L9-10", "line", 9, 10),
    ("L10-11", "line", 10, 11),
]
branches = {
    key: GridBranch(key, key, kind, "ACLineSegment", (str(a), str(b)), 230.0)
    for key, kind, a, b in links
}
attachments = {
    f"G{n}": Attachment(f"G{n}", f"G{n}", "generator", "SynchronousMachine", str(n))
    for n in (1, 2, 3, 4)
} | {
    "L7": Attachment("L7", "L7", "load", "ConformLoad", "7"),
    "L9": Attachment("L9", "L9", "load", "ConformLoad", "9"),
    "C7": Attachment("C7", "C7", "shunt", "LinearShuntCompensator", "7"),
    "C9": Attachment("C9", "C9", "shunt", "LinearShuntCompensator", "9"),
}
grid = GridGraph("bus", nodes, branches, attachments)

short, long = ("vertical", 1.2), ("vertical", 2.6)
positions = Layout(
    {
        "1": (0, 4),
        "5": (2.5, 4),
        "6": (5, 4),
        "7": (8, 4),
        "8": (11, 4),
        "9": (14, 4),
        "10": (17, 4),
        "11": (19.5, 4),
        "3": (22, 4),
        "2": (5, 1.5),
        "4": (17, 1.5),
    },
    bars={
        "1": short,
        "3": short,
        "5": short,
        "6": short,
        "10": short,
        "11": short,
        "7": long,
        "8": long,
        "9": long,
        "2": ("horizontal", 1.2),
        "4": ("horizontal", 1.2),
    },
)

diagram = draw(
    grid, kind="sld", layout=positions, style="ieee_2col", title="Two-area system"
)
diagram.callout("TCSC", "L8-9a").callout("P-POD", "9", to="L9-10")
diagram.brace("1", "2", "5", "6", label="Area 1")
diagram.brace("3", "4", "10", "11", label="Area 2")

assert diagram.scene.meta["bar_overlaps"] == 0
print(diagram.to_svg())
```

Bars 7, 8 and 9 run vertically as the layout says; the parallel circuits get
separate ports and run side by side; a link to the bar directly in line leaves
from the end of the bar and runs straight.

## How it decides

- **Bars.** A node is a bar, horizontal unless the layout says otherwise. A bar
  given no length is sized to its busier side, one pitch per port plus one.
- **Ports.** Links leave from the side their far end lies on, in the order of
  that far end along the bar, so links going opposite ways never cross at the
  bar. A bar directly in line, beyond an end, is joined from that end. Loads,
  generators and shunts take the quieter side, and on a vertical bar the lower
  ports.
- **Links.** Between facing ports a link goes out, makes one jog across the
  channel between the bars, and goes in. Links sharing a channel get separate
  tracks; ports on one side get a U round the outside, short ones inside long
  ones. Waypoints in the layout are kept, with a corner wherever two do not line
  up.
- **Equipment.** A transformer or series compensator sits in the middle of the
  longest straight run of its link, facing along it, and each half of a
  transformer's link takes the colour of its own voltage.

## From automatic to hand-made

Without a layout, a single-line diagram takes the stress layout and snaps it to
a grid, so the bars line up in rows and columns. That is readable, not pretty.
The way to a diagram worth printing is a round trip: draw it, save the layout,
edit the positions and the bars' `["vertical", 2.6]` in the JSON file, draw
again with `layout="grid.layout.json"`. Bar lengths are in layout units;
`figure.scene.meta["scale"]` says how many points one unit became.

```python exec="on" source="above" html="1" session="sld"
import os
import tempfile

automatic = draw(grid, kind="sld")
path = automatic.layout.save(os.path.join(tempfile.mkdtemp(), "grid.layout.json"))

again = draw(grid, kind="sld", layout=path)
assert again.layout.positions == automatic.layout.positions
```

A model's own diagram can supply the arrangement too: `layout="diagram"` places
the bars where the diagram draws them, with the length and direction of a
busbar drawn as a line.

```python exec="on" source="above" html="1" session="sld"
from lazycim.demo import load_nordic44

substations = draw(
    load_nordic44(),
    kind="sld",
    level="substation",
    layout="diagram",
    style="ieee_2col",
    title="Nordic44, one bar per substation",
)

assert len(substations.scene.of_kind("bar")) == 44
print(substations.to_svg())
```

*Drawn from the Nordic44 test model, Statnett SF, licensed CC BY-NC-SA 4.0.* On
a grid this size the automatic result is crowded: many circuits between few
substations. Tidy the layout, or draw a part of the grid where a diagram has
room.
