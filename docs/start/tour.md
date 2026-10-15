# Tour of the API

Everything LazyCIM does, in one scroll, on the real Nordic44 grid model. Every
block runs; the numbers are asserted, not quoted.

The first query on Nordic44 emits a harmless `NamespaceAliasWarning`; see
[The demo models](demo-data.md#the-nordic44-model) to silence it.

For depth on any section, follow the link at its end.

```python
from lazycim import F, L, debug_object
from lazycim.demo import load_nordic44

repo = load_nordic44()
```

## Counting and fetching

```python
assert repo.query(L.ACLineSegments).count() == 68
assert repo.query(L.Substations).count() == 44

lines = repo.query(L.ACLineSegments).all()
first = repo.query(L.ACLineSegments).first()

assert len(lines) == 68
assert repo.query(L.ACLineSegments).exists() is True
assert repo.query(L.ACLineSegments).where(F.name == "NOT A LINE").exists() is False
```

`count()` and `exists()` never load an object. Singular and plural both work:
`L.ACLineSegment` and `L.ACLineSegments` name the same class.

Fetch by identity when you already know what you want:

```python
by_uri = repo.from_uri(first.uri)

assert by_uri is first
```

The repository is an identity map: ask for the same resource twice and you get
the same Python object back.

→ [Querying](../guide/querying.md)

## Filtering

Comparisons and string tests:

```python
assert repo.query(L.ACLineSegments).where(F.name.contains("ARENDAL")).count() == 4
assert repo.query(L.ACLineSegments).where(F.name.startswith("420")).count() == 52
assert repo.query(L.ACLineSegments).where(F.name.endswith("HVDC")).count() == 1
assert repo.query(L.BaseVoltages).where(F.nominalVoltage >= 300).count() == 2
```

Boolean algebra with `&`, `|` and `~`:

```python
both = repo.query(L.ACLineSegments).where(
    F.name.startswith("420") & ~F.name.contains("HJALTA")
)
either = repo.query(L.ACLineSegments).where(
    F.name.contains("HJALTA") | F.name.contains("KRISTIAN")
)

assert both.count() == 45
assert either.count() > 1
```

Tests over relationships, all compiled into the query rather than run in
Python:

```python
assert repo.query(L.ACLineSegments).where(F.Terminals.has()).count() == 68
assert repo.query(L.ACLineSegments).where(~F.Terminals.has()).count() == 0
assert repo.query(L.ACLineSegments).where(F.Terminals.count == 2).count() == 68
assert repo.query(L.ConnectivityNodes).where(F.Terminals.count >= 2).count() == 89
assert (
    repo.query(L.ACLineSegments).where(F.Terminals.any(F.sequenceNumber == 1)).count()
    == 68
)
```

Filters can follow a chain of relationships:

```python
high = repo.query(L.ACLineSegments).where(F.BaseVoltage.nominalVoltage >= 400)

assert high.count() == 52
```

→ [Filtering with F](../guide/filtering.md)

## Navigating

```python
line = repo.query(L.ACLineSegments).where(F.name.contains("ARENDAL")).first()

assert len(line.Terminals) == 2

terminal = line.Terminals[0]
node = terminal.ConnectivityNode

assert node is not None
assert terminal.ConductingEquipment == line
```

Nothing above is fetched until it is touched. `len()` costs no query, and
comparing two references compares their URIs without loading either.

Attribute lookup is forgiving — case, plural and common CIM aliases all
resolve:

```python
assert line.mrid == line.mRID
assert line.Terminal is line.Terminals
```

→ [Lazy navigation](../guide/navigation.md)

## Traversing in the query

A query can step across a relationship and return the far end:

```python
terminals = repo.query(L.ACLineSegments).Terminals

assert len(terminals.all()) == 136
```

Filters apply at the scope where you add them; `F.Path(0)` reaches back to the
root of the traversal:

```python
hjalta_terminals = repo.query(L.Substations).VoltageLevels.where(
    F.Path(0).name.contains("HJALTA")
)

assert hjalta_terminals.count() == 1
```

→ [Querying](../guide/querying.md#traversal)

## DataFrames

Name your columns with `F` paths:

```python
frame = repo.query(L.ACLineSegments).to_dataframe(
    name=F.name,
    kind=F.cim_class,
    first_terminal=F.Terminals[0].mRID,
    nodes=F.Terminals.ConnectivityNode.name,
)

assert len(frame) == 68
assert list(frame.columns) == ["name", "kind", "first_terminal", "nodes"]
assert set(frame["kind"]) == {"ACLineSegment"}
```

Or take every field, with `depth` pulling in the objects you traversed through:

```python
automatic = repo.query(L.ACLineSegments).to_dataframe()

assert len(automatic) == 68
assert "name" in automatic.columns
```

Object references flatten to their `mRID`, collections to lists, so a column of
relationships is still useful:

```python
assert set(frame["nodes"].apply(len)) == {2}
```

→ [DataFrames](../guide/dataframes.md)

## Creating, editing, deleting

Edit an existing object:

```python
substation = repo.query(L.Substations).where(F.name == "ARENDAL").first()
substation.name = "ARENDAL (renamed)"
```

Create one. `repo.L` is the *bound* class factory — note it is `repo.L`, not
the bare `L` used for queries:

```python
analog = repo.L.Analog(name="PMU_ARENDAL_CurrentMagnitude")

assert analog.mRID is not None
```

Field names are validated against the ontology, so a typo fails immediately
rather than writing a triple nobody will ever read back:

```python
try:
    repo.L.Analog(nmae="typo")
except TypeError as error:
    assert "ontology field" in str(error)
else:
    raise AssertionError("expected a TypeError")
```

Inspect what is pending, then apply or discard it:

```python
status = repo.status()

assert status.has_changes

repo.commit()

assert repo.status().has_changes is False
```

→ [Creating and editing](../guide/writing.md) · [Transactions](../guide/transactions.md)

## Measuring the cost

Round trips are the cost model. `measure()` reports them:

```python
fresh = load_nordic44()

with fresh.measure() as work:
    fresh.query(L.ACLineSegments).all()

assert work.queries > 0
print(work)
```

Loading 68 lines takes a bounded handful of queries, not one per object — see
[Performance](../guide/performance.md) for the guarantees and the knobs
(`batch_size`, `prefetch()`, `invalidate_caches()`).

## Inspecting an object

```python
debug_object(line)
```

Prints each field, whether it is loaded or still a proxy, and whether it came
from the ontology or was discovered in the data.

→ [Troubleshooting](../guide/troubleshooting.md)

## Other backends

The demo uses an in-memory rdflib graph. A remote SPARQL endpoint looks the
same from the outside:

```py
from lazycim import CIMRepository, GraphDBBackend

backend = GraphDBBackend("http://localhost:7200/repositories/cim")
repo = CIMRepository(backend, default_namespace="http://iec.ch/TC57/CIM100#")
```

Backends can also be configured from the environment:

```python
from lazycim import InMemoryGraphBackend

InMemoryGraphBackend.show_config("nordic44")
```

→ [Backends](../guide/backends.md)

## Getting a model back out

```python
turtle = repo.db.serialize(format="turtle")

assert "ARENDAL" in turtle
```

!!! warning "This is not a CGMES export"

    `serialize()` writes the whole merged graph as one file. To write a model
    back as the EQ/SSH/TP/SV/GL files it was loaded from, load it with
    `KGraphPyBackend` and call `repo.export()`, which changes only what you
    edited. See [CGMES profiles](../guide/profiles.md).

→ [Exporting](../guide/exporting.md)
