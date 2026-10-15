# Lazy navigation

Relationships are ordinary attributes, and they resolve when you touch them —
not before. This is where the library's name comes from.

```python
from lazycim import F, L
from lazycim.demo import load_toy

repo = load_toy()
line = repo.query(L.ACLineSegments).where(F.name == "NORTH-SOUTH-1").first()
```

## To-one relationships

A reference to a single object is a proxy until you use it:

```python
terminal = line.Terminals[0]
node = terminal.ConnectivityNode

assert node.name == "Node 1"
```

Reading `node.name` is what fetched it. Until then `node` held only a URI.

You rarely need to care, because the proxy forwards everything — attribute
reads, attribute writes, `repr`. One case is worth knowing: **comparing two
references does not load either of them**, because it compares URIs.

```python
assert terminal.ConductingEquipment == line
```

That is free. It is also how you check "do these point at the same thing?"
without paying for both sides.

## To-many relationships

A collection is a `LazyList`. It holds the identifiers of its members from the
moment its parent is loaded, so some things cost nothing:

```python
assert len(line.Terminals) == 2
```

`len()` runs no query, nor does asking whether the list is empty. Members are
fetched when you actually read one. An index fetches that one member (two
queries the first time); a slice such as `line.Terminals[0:2]` loads its
members together:

```python
first = line.Terminals[0]

assert first.sequenceNumber == 1
```

```python
other = load_toy()
fresh_line = other.query(L.ACLineSegments).first()
fresh_line.Terminals  # the parent is loaded, so the members are known

with other.measure() as work:
    len(fresh_line.Terminals)
    bool(fresh_line.Terminals)

assert work.queries == 0

with other.measure() as work:
    fresh_line.Terminals[0:2]

assert work.queries > 0
```

Iterating fetches in batches rather than one member per query:

```python
names = [terminal.ConnectivityNode.name for terminal in line.Terminals]

assert names == ["Node 1", "Node 2"]
```

If you break out of the loop early you pay for at most one batch. See
[Performance](performance.md#batching).

### Loading a whole collection at once

```python
terminals = line.Terminals.load()

assert len(terminals) == 2
assert line.Terminals.is_loaded
```

### Filtering without loading

`.where()` on a collection builds a query rather than iterating it, so the
filtering happens in the database:

```python
node = repo.query(L.ConnectivityNodes).where(F.name == "Node 1").first()

matching = node.Terminals.where(F.sequenceNumber == 1).all()

assert len(matching) == 2
```

Prefer this to a list comprehension over the collection when the collection is
large.

## Reverse relationships

CIM declares associations in one direction, but LazyCIM exposes both ends. A
terminal names its equipment, and the equipment gets a collection of terminals:

```python
assert line.Terminals[0].ConductingEquipment == line
assert len(line.Terminals) == 2
```

The same holds for containers:

```python
substation = repo.query(L.Substations).where(F.name == "NORTH").first()
level = substation.VoltageLevels[0]

assert level.Substation == substation
assert level.name == "NORTH 400"
```

## Forgiving attribute names

CIM naming is inconsistent enough that LazyCIM is deliberately relaxed about
it. Case, plural and a small set of aliases all resolve to the same field:

```python
assert line.mrid == line.mRID
assert line.Terminal is line.Terminals
```

An unknown field is still an error — the leniency covers spelling, not
invention.

## Empty collections still work

A relationship with no members is an empty collection rather than `None`, so
you can attach to it:

```python
node = repo.query(L.ConnectivityNodes).where(F.name == "Node 4").first()

assert len(node.Terminals) == 1
```

This matters for writing: a collection that does not exist yet in the data can
still be the thing you add to. See [Creating and editing](writing.md).

## When a relationship is `None`

An absent to-one reference reads as `None`:

```python
line = repo.query(L.ACLineSegments).first()

assert line.BaseVoltage is not None
```

CGMES models are routinely partial — a profile you did not load simply is not
there. If something you expect is `None`, check which profiles are in the
graph before suspecting a bug. See
[Troubleshooting](troubleshooting.md).

## Refreshing

The repository caches objects, so the same resource is always the same Python
object. To re-read one from the store, updating it in place:

```python
with repo.measure() as work:
    assert line.refresh() is line

assert line.name == "NORTH-SOUTH-1"
assert work.queries == 2
```

`repo.refresh(objects)` does the same for many objects, in one batch. To have
fields re-read on their own once they are old enough, give the repository a
cache policy; see [Live data and cache expiry](caching.md).

To drop the instance cache wholesale, use
`repo.invalidate_caches(instances=True)` — pending changes are never discarded
by it.

## What costs a query

| Operation | Queries |
| --- | --- |
| `len(obj.Xs)` | none |
| `obj.Xs[0]` | that member only: two queries, first time |
| `obj.Xs[0:2]` | its members, loaded together |
| iterating `obj.Xs` | one per batch of `batch_size` |
| `obj.ref` (first touch) | one |
| `obj.ref == other` | none |
| `obj.Xs.where(...)` | one, when you call `.all()` |

→ [Performance](performance.md)
