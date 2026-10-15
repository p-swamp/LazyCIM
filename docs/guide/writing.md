# Creating and editing

Changes accumulate on the repository and are written when you `commit()`.
Nothing reaches the store before that.

```python
from lazycim import F, L
from lazycim.demo import load_toy

repo = load_toy()
```

!!! warning "Writing needs the ontology"

    Creating objects and validating field names both read `rdfs:domain` and
    `rdfs:range` from the graph. Without the RDFS profiles loaded, `repo.L` is
    unavailable and field names are not checked. See
    [Bring your own model](../start/your-data.md#load-the-ontology-into-the-same-graph).

## Editing a field

Assign to it:

```python
line = repo.query(L.ACLineSegments).where(F.name == "NORTH-SOUTH-1").first()
line.name = "NORTH-SOUTH-1 (refurbished)"

assert repo.status().has_changes

repo.commit()

assert repo.query(L.ACLineSegments).where(F.name.contains("refurb")).count() == 1
```

A field the ontology does not declare is refused, rather than written as a
triple nothing will read back:

```python
try:
    line.nmae = "typo"
except AttributeError as error:
    assert "ontology field" in str(error)
else:
    raise AssertionError("expected an AttributeError")
```

Setting a field back to its original value cancels the change entirely:

```python
original = line.name
line.name = "something else"
line.name = original

assert repo.status().has_changes is False
```

## Creating an object

`repo.L` — note the `repo.`, this is not the bare `L` used for queries — is a
factory bound to your repository:

```python
substation = repo.query(L.Substations).where(F.name == "NORTH").first()

level = repo.L.VoltageLevel(name="NORTH 132", Substation=substation)

assert level.name == "NORTH 132"
assert level.mRID is not None
assert level.uri.startswith("urn:uuid:")
```

An `mRID` is generated if you do not supply one, and the URI is derived from
it. Field names are validated immediately:

```python
try:
    repo.L.VoltageLevel(nmae="typo")
except TypeError as error:
    assert "ontology field" in str(error)
else:
    raise AssertionError("expected a TypeError")
```

The object is tracked from the moment it is created:

```python
assert repo.status().has_changes

repo.commit()

assert repo.query(L.VoltageLevels).count() == 3
```

!!! tip "`L` versus `repo.L`"

    `L.VoltageLevel` is a *token* naming a class, for `repo.query()`.
    `repo.L.VoltageLevel(...)` is a *constructor*. Calling the bare `L` token
    does not work — it has no repository and no namespace to mint into.

### Creating a class the model does not contain

A class only needs to exist in the *ontology*, not in the data. On Nordic44
there are no measurements at all, but the Operation profile declares them, so
you can still add one:

```python
from lazycim.demo import load_nordic44

grid = load_nordic44()

analog = grid.L.Analog(name="PMU_ARENDAL_CurrentMagnitude")
grid.commit()

assert grid.query(L.Analogs).count() == 1
```

## Relating objects

A reverse collection can be added to:

```python
repo = load_toy()
node = repo.query(L.ConnectivityNodes).where(F.name == "Node 4").first()

terminal = node.Terminals.create(repo.L.Terminal, name="T-new", sequenceNumber=9)

assert terminal.name == "T-new"

repo.commit()
```

`.create()` builds the object and links it in one step. `.add()` attaches one
you already have:

```python
repo = load_toy()
node = repo.query(L.ConnectivityNodes).where(F.name == "Node 4").first()
spare = repo.L.Terminal(name="T-spare", sequenceNumber=8)

node.Terminals.add(spare)
repo.commit()

fresh = load_toy()
assert fresh.query(L.Terminals).count() == 6
```

LazyCIM works out which field on the *child* points back at the owner, by
matching `rdfs:range` against the owner's class and its ancestors. The link is
therefore recorded as a change to the child, which is how RDF actually stores
it.

## Deleting

```python
repo = load_toy()
line = repo.query(L.ACLineSegments).first()

line.delete()
repo.commit()

assert repo.query(L.ACLineSegments).count() == 2
```

A delete removes triples in **both** directions — the object's own statements
and any reference to it — so nothing is left pointing at a resource that no
longer exists.

`repo.delete(obj)` is equivalent.

## The profile an attribute belongs to

CGMES distributes an object's attributes across profiles, and which profile an
attribute belongs to determines which file it must end up in:

| Field | Profile |
| --- | --- |
| `ACLineSegment.r`, `.x`, `.length` | EQ |
| `Substation.name` and every `IdentifiedObject.name` | EQ |
| `Terminal.ConnectivityNode`, `Equipment.normallyInService` | EQ |
| `Terminal.TopologicalNode` | TP |
| `Equipment.inService` | SSH |
| `SvPowerFlow.p` | SV |
| `Analog.name` and the Measurement classes | OP |

LazyCIM reads and writes a single merged graph; `CIMRepository.export()` puts
each edit back in the profile file it belongs to. See
[CGMES profiles](profiles.md) and [Exporting](exporting.md).

## Where a change goes in a store with named graphs

When the repository has a graph layout (`graphs=`), `commit()` writes each
change to a named graph rather than the default one:

- an edited value goes to the graph that held the old value;
- a new value goes to the graph of the profile that declares its field;
- a new value that no profile's graph owns raises `UnownedPredicateError`
  before anything is sent, unless the layout says where such values go with
  `unowned=<graph IRI>`.

A repository with no layout that commits to a store with named graphs gets a
`NamedGraphWarning` on its first commit: its changes go to the default graph,
and an edited value stays in the named graph that held it, beside the new one.
Pass `graphs="discover"` or a layout to avoid it. The rules are in
[Named graphs](named-graphs.md#where-a-change-goes).

## A committed change is not reloaded

The repository is an identity map, and a collection you already hold does not
re-query itself after a commit:

```python
repo = load_toy()
substation = repo.query(L.Substations).where(F.name == "NORTH").first()

assert len(substation.VoltageLevels) == 1

repo.L.VoltageLevel(name="NORTH 132", Substation=substation)
repo.commit()

# The store has it...
assert repo.query(L.VoltageLevels).count() == 3

# ...but this collection was resolved before the commit.
assert len(substation.VoltageLevels) == 1
```

Re-read it when you need the new state:

```python
repo.invalidate_caches(instances=True)
substation = repo.query(L.Substations).where(F.name == "NORTH").first()

assert len(substation.VoltageLevels) == 2
```

Pending changes are never discarded by `invalidate_caches`.

## Next

- [Transactions](transactions.md) — `status()`, `commit()`, `rollback()`.
- [CGMES profiles](profiles.md) — what profile an attribute belongs to.
- [Exporting](exporting.md) — getting the edited model back out.
