# Querying

A query is built by chaining, and nothing reaches the database until you ask
for a result. `CIMQuery` is immutable — every method returns a new query — so
a partly-built query is safe to keep and reuse.

```python
from lazycim import F, L
from lazycim.demo import load_nordic44

repo = load_nordic44()
```

## Starting a query

`repo.query()` takes a class token from `L`:

```python
lines = repo.query(L.ACLineSegments)

assert lines.count() == 68
```

`L` resolves names against the ontology in your model, so there is nothing to
import and nothing to generate. Singular and plural both name the same class:

```python
assert repo.query(L.ACLineSegment).count() == repo.query(L.ACLineSegments).count()
```

A class stands for its subclasses too, so a query for an abstract class finds
its concrete ones. `polymorphic=False` asks for the exact `rdf:type` instead:

```python
assert repo.query(L.ConductingEquipments).count() > 0
assert repo.query(L.ConductingEquipments, polymorphic=False).count() == 0
```

A model that mixes namespaces can name the class's namespace too
(`L.eu.BoundaryPoints`, `repo.query("eu:BoundaryPoint")`); see
[Namespaces](namespaces.md).

Passing a bare class name, or anything other than an `L` token or a qualified
name, is refused, rather than guessed at:

```python
try:
    repo.query("ACLineSegment")
except TypeError as error:
    assert "L." in str(error)
else:
    raise AssertionError("expected a TypeError")
```

## Getting results

| Method | Returns | Loads objects? |
| --- | --- | --- |
| `.all()` | every match | yes, in batches |
| `.first()` | the first match or `None` | one |
| `.count()` | how many match | no |
| `.exists()` | whether any match | no |
| `.to_dataframe()` | a pandas DataFrame | yes |

```python
assert repo.query(L.Substations).count() == 44
assert repo.query(L.Substations).exists() is True

first = repo.query(L.Substations).first()
assert first is not None

everything = repo.query(L.Substations).all()
assert len(everything) == 44
```

`count()` and `exists()` are the cheap ones — they answer from the database
without materialising anything. Prefer them to `len(q.all())`.

## Fetching by identity

When you already know what you want, skip the query:

```python
line = repo.query(L.ACLineSegments).first()

same = repo.from_uri(line.uri)

assert same is line
```

That `is` holds because the repository is an identity map: one Python object
per resource, so edits made through one reference are visible through every
other.

`from_mRID()` looks up by master resource identifier, and `from_uris()` fetches
many at once in a bounded number of queries:

```python
uris = [obj.uri for obj in repo.query(L.Substations).all()[:5]]
batch = repo.from_uris(uris)

assert len(batch) == 5
```

A missing identifier is an error rather than a silent `None`:

```python
try:
    repo.from_mRID("NO-SUCH-MRID")
except ValueError:
    pass
else:
    raise AssertionError("expected a ValueError")
```

## Filtering

`.where()` narrows a query and returns a new one:

```python
arendal = repo.query(L.ACLineSegments).where(F.name.contains("ARENDAL"))

assert arendal.count() == 4
```

Calling it repeatedly combines conditions:

```python
narrow = (
    repo.query(L.ACLineSegments)
    .where(F.name.contains("ARENDAL"))
    .where(F.name.startswith("300"))
)

assert narrow.count() == 3
```

Conditions accumulate, so that matches the three of the four ARENDAL lines that
are on the 300 kV level.

The full filter vocabulary has its own page: [Filtering with F](filtering.md).
A field in a given namespace is written `F.eu.shortName` or
`F["eu:IdentifiedObject.shortName"]`; see [Namespaces](namespaces.md).

## Traversal

Attribute access on a query steps across a relationship, and the query then
returns the far end:

```python
terminals = repo.query(L.ACLineSegments).Terminals

assert len(terminals.all()) == 136
```

That is 68 lines × 2 terminals, resolved in the database rather than by
iterating in Python.

Traversals chain:

```python
nodes = repo.query(L.ACLineSegments).Terminals.ConnectivityNode

assert nodes.count() > 0
```

### Filtering at each scope

A `.where()` applies at the point in the traversal where you add it. This
filters the *substations*, then returns their voltage levels:

```python
levels = repo.query(L.Substations).where(F.name.contains("HJALTA")).VoltageLevels

assert levels.count() == 1
```

This filters the *voltage levels* instead, because the `.where()` comes after
the step:

```python
levels = repo.query(L.Substations).VoltageLevels.where(F.name.contains("HJALTA"))

assert levels.count() == 1
```

### Reaching back with `F.Path`

Once you have traversed, `F.Path(i)` addresses an earlier scope by position —
`F.Path(0)` is the root, and `F._root` is a synonym for it:

```python
levels = repo.query(L.Substations).VoltageLevels.where(
    F.Path(0).name.contains("HJALTA")
)

assert levels.count() == 1
```

Negative indices count back from the current scope, so `F.Path(-1)` is where
you are now.

!!! note "`F.Path(i)` and `F.Terminals[0]` are different things"

    `F.Path(i)` picks a *scope* along the query's traversal. `F.Terminals[0]`
    picks an *element* of a collection. They share bracket-ish syntax and mean
    unrelated things. Collection indices are also rejected in `.where()` — see
    [DataFrames](dataframes.md#indexing) for why.

## Querying inside a collection

A collection on a loaded object can be filtered without loading it:

```python
node = repo.query(L.ConnectivityNodes).first()

matching = node.Terminals.where(F.sequenceNumber == 1).all()

assert len(matching) <= len(node.Terminals)
```

`.where()` on a `LazyList` builds a query rooted in that list's URIs, so the
filtering happens in the database.

## Queries are reusable

Because each step returns a new query, a base query can be branched:

```python
base = repo.query(L.ACLineSegments).where(F.name.startswith("420"))

with_hjalta = base.where(F.name.contains("HJALTA"))

assert base.count() == 52
assert with_hjalta.count() == 7
```

`base` is unchanged by the second line.

## Next

- [Filtering with F](filtering.md) — comparisons, existence, counts, `any`.
- [Lazy navigation](navigation.md) — what happens when you touch a relationship.
- [Performance](performance.md) — what each of these costs in round trips.
