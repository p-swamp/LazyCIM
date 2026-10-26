# Results and notes

A figure's methods add to it: values as colour, flow arrows, highlights,
callouts, regions, braces and marks. Each changes the figure and returns it, as
on a matplotlib axes, so call them one by one or chain them; both draw the
same.

```python exec="on" source="above" html="1" session="results"
from lazycim import L
from lazycim.demo import load_nordic44, load_toy
from lazycim.viz import draw, select

repo = load_toy()

figure = (
    draw(repo)
    .values({"LINE-1": 0.45, "LINE-2": 0.92, "LINE-3": 0.60}, label="Loading (p.u.)")
    .highlight("LINE-2")
    .callout("N-1 overload", "LINE-2")
    .mark("LINE-3", kind="outage")
    .region("CN-3", "CN-4", label="South")
)
print(figure.to_svg())
```

| Method | Adds |
| --- | --- |
| `values(data, label=, cmap=, vmin=, vmax=, target=)` | a colour per element, and a colour bar |
| `flows(data=None)` | an arrow along each branch, the way power flows |
| `highlight(*targets, color=)` | a soft halo |
| `callout(text, near, to=, side=, box=True)` | a note, boxed or plain, optionally pointing elsewhere |
| `region(*targets, label=, margin=)` | an outline around a group; with no targets, the whole drawing |
| `brace(*targets, label=, side="below")` | a curly brace under or over a group: "Area 1" |
| `land(source=None, sea=, fill=, edge=, colors=, by=)` | land, and sea, under a map; see [Placing it](layout.md#land-and-sea) |
| `mark(*targets, kind="fault")` | a fault or outage symbol |

A target is an mRID, a repository object, a query, or a
[selection](select.md), which stands for its nodes and the branches between
them. Targets the drawing does not contain are left out, with one warning per
call that names them, so equipment gathered from the whole model can be passed
to a drawing of part of it and a typo still shows. To turn the warnings into
errors, use `warnings.simplefilter("error", UserWarning)`.

```python exec="on" source="above" html="1" session="results"
lines = repo.query(L.ACLineSegments)
figure = draw(repo).highlight(lines).callout("feeder", "CN-4", box=False)
assert len(figure.scene.of_kind("highlight")) == 3

line = lines.first()  # objects cannot key a dict, so give pairs
figure = draw(repo).values([(line, 0.7)], label="Share")
assert figure.scene.meta["values"][line.mRID] == {"Share": 0.7}
```

Values use `cividis`, a perceptually uniform map that reads with colour
blindness, or shades of gray in a grayscale style. `cmap`, `vmin` and `vmax`
change the scale, `target="node"` or `"branch"` colours one kind only.

## From a solved case

A model with state variables brings its results with it. Name them, and LazyCIM
reads `SvVoltage`, `SvPowerFlow` and the current limits with a few bulk queries:

| Call | Shows |
| --- | --- |
| `values("voltage")` | node voltage in kV |
| `values("angle")` | node voltage angle in degrees |
| `values("loading")` | each branch's current over its lowest current limit |
| `flows()` | an arrow along each branch, the way active power flows |

```python exec="on" source="above" html="1" session="results"
nordic44 = load_nordic44()

solved = draw(
    nordic44,
    layout="diagram",
    attachments=False,
    style="ieee_2col",
    title="A solved case",
)
solved.values("voltage").values("loading").flows()

assert len(solved.scene.of_kind("flow_arrow")) > 50
print(solved.to_svg())
```

*Drawn from the Nordic44 test model, Statnett SF, licensed CC BY-NC-SA 4.0.*
Each end of a branch is measured on its own: the current at that terminal,
at the nominal voltage of the node there, over that terminal's lowest current
limit. A line's end without a limit takes the other end's; a transformer's end
needs its own. A branch shows its more loaded end, and one with no rating is
left out. Flow arrows read the first terminal, or the last one turned round.

## When it is drawn

The drawing itself (page, labels, legend) is built when it is needed: when the
figure is saved, shown in a notebook, or its `scene` is read. `figure.draw()`
builds it there and then, which is the moment to check what it found, such as
labels that had no room; with nothing new added, drawing again does nothing.

```python exec="on" source="above" html="1" session="results"
figure = draw(nordic44, style="ieee_1col").draw()
print(len(figure.scene.meta["dropped_labels"]), "labels did not fit")

figure.callout("Here", next(iter(figure.graph.nodes)))
assert figure.scene.of_kind("callout")  # drawn afresh, with the callout
```
