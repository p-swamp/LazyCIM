# DataFrames

Any query becomes a pandas DataFrame. This is usually the fastest way out of
the object graph and into analysis.

```python
from lazycim import F, L
from lazycim.demo import load_toy

repo = load_toy()
```

## Naming your columns

Each keyword argument is a column, and its value is an `F` path:

```python
frame = repo.query(L.ACLineSegments).to_dataframe(
    name=F.name,
    length=F.length,
    resistance=F.r,
)

assert list(frame.columns) == ["name", "length", "resistance"]
assert len(frame) == 3
assert frame["length"].sum() == 258.75
```

Paths can cross relationships:

```python
frame = repo.query(L.ACLineSegments).to_dataframe(
    name=F.name,
    node=F.Terminals[0].ConnectivityNode.name,
)

assert list(frame["node"]) == ["Node 1", "Node 1", "Node 3"]
```

## Everything, automatically

Called with no columns, `to_dataframe()` projects every field the matched
objects actually have:

```python
frame = repo.query(L.ACLineSegments).to_dataframe()

assert len(frame) == 3
assert set(frame.columns) == {
    "mRID",
    "name",
    "length",
    "r",
    "x",
    "Terminals",
    "BaseVoltage",
}
```

Good for a first look at an unfamiliar model.

### Pulling in what you traversed

After a traversal the rows are the far end, and `depth` adds the objects you
came through, prefixed:

```python
frame = repo.query(L.ACLineSegments).Terminals.to_dataframe(depth=1)

assert len(frame) == 6
assert "sequenceNumber" in frame.columns
assert "root.name" in frame.columns
```

Six rows — one per terminal — each carrying its own fields plus the line it
belongs to under `root.`.

`depth` belongs to the automatic projection only. When you name columns it is
ignored, so ask for what you want with a path (`line=F.Terminals.name`).

## How values are flattened

A DataFrame cell holds a value, not an object graph, so:

| Value | Becomes |
| --- | --- |
| a literal | itself |
| a reference to an object | its `mRID`, or its URI if it has none |
| a collection | a list of those identifiers |

```python
frame = repo.query(L.ACLineSegments).to_dataframe(
    name=F.name,
    terminals=F.Terminals,
)

assert frame["terminals"].iloc[0] == ["TERM-1-1", "TERM-1-2"]
assert list(frame["terminals"].apply(len)) == [2, 2, 2]
```

Which makes counting relationships a one-liner.

## Indexing

Collections can be indexed in a projection:

```python
frame = repo.query(L.ACLineSegments).to_dataframe(
    name=F.name,
    first=F.Terminals[0].mRID,
    last=F.Terminals[-1].mRID,
)

assert frame["first"].iloc[0] == "TERM-1-1"
assert frame["last"].iloc[0] == "TERM-1-2"
```

An index beyond the end yields `None` rather than raising, because rows differ:

```python
frame = repo.query(L.ACLineSegments).to_dataframe(
    name=F.name,
    third=F.Terminals[2].mRID,
)

assert frame["third"].isna().all()
```

!!! note "Indices work here but not in `.where()`"

    A projection already holds the objects, so "the first terminal" is well
    defined. A filter runs in the database, where RDF collections have no
    order, so the same expression is rejected — use `F.Terminals.any(...)`
    instead. See [Filtering](filtering.md#what-cannot-go-in-a-filter).

## The class of each row

```python
frame = repo.query(L.ACLineSegments).to_dataframe(
    name=F.name,
    kind=F.cim_class,
    kind_uri=F.cim_class_uri,
)

assert set(frame["kind"]) == {"ACLineSegment"}
assert frame["kind_uri"].iloc[0].endswith("#ACLineSegment")
```

Useful when a query spans a class hierarchy and the rows are not all the same
type.

## Columns from both ends of a traversal

After a traversal there are several scopes in play, and `F.Path(i)` picks which
one a column reads from:

```python
frame = repo.query(L.ACLineSegments).Terminals.to_dataframe(
    line=F.Path(0).name,
    terminal=F.name,
    sequence=F.sequenceNumber,
)

assert len(frame) == 6
assert set(frame["line"]) == {"NORTH-SOUTH-1", "NORTH-SOUTH-2", "SOUTH-TIE-LINE"}
```

`F.Path(0)` is the root; a bare `F.name` is the current scope.

## Filtering first

`.where()` applies before projection, as you would expect:

```python
frame = (
    repo.query(L.ACLineSegments)
    .where(F.name.contains("NORTH"))
    .to_dataframe(name=F.name, length=F.length)
)

assert len(frame) == 2
```

Filter in the query rather than in pandas — it keeps the rows out of Python
entirely.

## Cost

Building a projection does **not** cost a query per row. LazyCIM warms its
cache for the whole frame first, advancing every column one relationship at a
time, so a two-column projection across a relationship costs the same at 4 rows
as at 400.

```python
with repo.measure() as work:
    repo.query(L.ACLineSegments).to_dataframe(
        name=F.name,
        node=F.Terminals.ConnectivityNode.name,
    )

assert work.queries < 20
```

→ [Performance](performance.md)

## Seeing another writer's changes

The objects behind a frame are cached per repository, so a frame built twice
shows the same values even if another repository committed in between. Pass
`fresh=True` to read everything the projection touches from the store again:

```python
frame = repo.query(L.ACLineSegments).to_dataframe(fresh=True, name=F.name)
```

It costs one batch per level of the paths, not per row. `fresh` is an option,
so a column cannot be called `fresh`.

`.all()` and `.first()` take `fresh=True` in the same way.
`repo.query(...).frame(**columns)` takes the same columns as `to_dataframe()`
and returns a `LiveFrame`, a table that can bring itself up to date later
without a new query.

→ [Seeing another repository's commits](caching.md#seeing-another-repositorys-commits),
[Keeping a table up to date](caching.md#keeping-a-table-up-to-date)

## Empty results

A query that matches nothing gives an empty frame with no columns, whether or
not you named any, so check `len(frame)` rather than `frame.columns`:

```python
frame = (
    repo.query(L.ACLineSegments)
    .where(F.name == "NO SUCH LINE")
    .to_dataframe(name=F.name)
)

assert len(frame) == 0
assert list(frame.columns) == []
```

## Validation

Columns must be `F` paths, and `depth` must be a non-negative integer:

```python
try:
    repo.query(L.ACLineSegments).to_dataframe(name="name")
except TypeError as error:
    assert "Path" in str(error)
else:
    raise AssertionError("expected a TypeError")
```
