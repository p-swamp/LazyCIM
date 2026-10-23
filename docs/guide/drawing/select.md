# Choosing what to draw

`draw` takes the whole model by default. `select=` picks part of it, `level=`
says what a node stands for, and two defaults keep a figure readable. The
examples use the small toy model, then Nordic44.

```python exec="on" source="above" html="1" session="select"
from lazycim import F, L
from lazycim.demo import load_toy
from lazycim.viz import draw, select

repo = load_toy()
```

## Part of a grid

`select=` takes a query, objects or mRIDs: the drawing shows them and whatever
connects them.

```python exec="on" source="above" html="1" session="select"
tie = repo.query(L.ACLineSegments).where(F.name == "SOUTH-TIE-LINE")

figure = draw(repo, select=tie)
assert set(figure.graph.nodes) == {"CN-3", "CN-4"}

assert set(draw(repo, select=["CN-1", "CN-4"]).graph.nodes) >= {"CN-1", "CN-4"}
```

Every query has the same as a shortcut, `query.draw()`, which takes everything
`draw` takes:

```python exec="on" source="above" html="1" session="select"
figure = tie.draw(title="The tie line")
print(figure.to_svg())
```

For a part described rather than listed, build a selection from
`lazycim.viz.select`, and combine them with `&` (both), `|` (either) and `-`
(the first without the second):

| Selection | Keeps |
| --- | --- |
| `select.around(obj, hops=1)` | an object and everything within `hops` branches of it |
| `select.containers(*objs)` | everything inside substations, voltage levels or regions |
| `select.voltage(min_kv=, max_kv=)` | the nodes in a voltage range |
| `select.from_objects(*objs)` | the objects, and the shortest paths that join them |

```python exec="on" source="above" html="1" session="select"
near = draw(repo, select=select.around("CN-3", hops=1))
assert set(near.graph.nodes) == {"CN-1", "CN-3", "CN-4"}

both = draw(repo, select=select.around("CN-3", hops=2) & select.voltage(min_kv=300))
assert len(both.graph.nodes) == 4
```

A voltage selection moves the loads, generators and shunts of the nodes it leaves
out onto the nearest node it keeps, so a distribution network still shows as
demand on its transmission bus; `select.voltage(..., lift_attachments=False)`
drops them instead. A selection that keeps nothing is an error, not an empty
page.

## What a node is

| `level=` | or the class | A node is | For |
| --- | --- | --- | --- |
| `"bus"` | `L.TopologicalNode` | an electrical bus | the usual bus-branch picture |
| `"node"` | `L.ConnectivityNode` | a connectivity node | breakers and disconnectors |
| `"substation"` | `L.Substation` | a whole substation | an overview |
| `"auto"` (default) | | the finest the model has | |

```python exec="on" source="above" html="1" session="select"
assert draw(repo).graph.level == "node"  # the toy model has no buses
assert draw(repo, level=L.ConnectivityNode).graph.level == "node"
```

Two defaults keep a bus-branch figure readable:

- **Switches** are left out above node level, along with any node only a switch
  reached: an open disconnector joins nothing, and drawn as an edge it pulls the
  layout about. `switches=True` draws them, open and closed shown apart.
- **Loads, generators and shunts** are left out when a figure is crowded, above
  ten nodes per inch of width. `attachments=True` draws them anyway.

## Nordic44: one substation, inside and around

```python exec="on" source="above" html="1" session="select"
from lazycim.demo import load_nordic44

nordic44 = load_nordic44()
arendal = nordic44.query(L.Substations).where(F.name == "ARENDAL").first()

inside = draw(
    nordic44,
    level="node",
    select=select.containers(arendal),
    labels="nodes",
    style="ieee_2col",
    title="Inside Arendal",
)
around = draw(nordic44, select=select.around(arendal, hops=2), style="ieee_2col")

assert len(inside.graph.nodes) == 15
assert any(b.closed is False for b in inside.graph.branches.values())
print(inside.to_svg(), around.to_svg())
```

*Drawn from the Nordic44 test model, Statnett SF, licensed CC BY-NC-SA 4.0.*
At node level the breakers and disconnectors of Arendal appear, closed ones
filled and open ones hollow.
