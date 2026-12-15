# Transactions

Changes accumulate on the repository until you apply or discard them.

```python
from lazycim import F, L
from lazycim.demo import load_toy

repo = load_toy()
```

## Seeing what is pending

```python
line = repo.query(L.ACLineSegments).first()
line.name = "RENAMED"

status = repo.status()

assert status.has_changes
print(status)
```

`status()` returns a snapshot with three groups — created, modified and
deleted:

```python
repo = load_toy()

repo.L.VoltageLevel(name="NEW VL")
repo.query(L.ACLineSegments).first().name = "RENAMED"
repo.query(L.Terminals).first().delete()

status = repo.status()

assert len(status.created) == 1
assert len(status.modified) == 1
assert len(status.deleted) == 1
```

It is a snapshot, not a live view — take it again after further edits.

## Applying

```python
repo.commit()

assert repo.status().has_changes is False
```

`commit()` writes everything pending and clears the pending state.

### What a commit actually sends

Not one call per triple. Operations are collected, kept in order, and
coalesced into contiguous runs of additions and removals:

1. triples for created objects
2. removals of the old values of modified fields
3. additions of the new values
4. removals for deleted objects

Order is preserved rather than grouped by kind, because a removal can match a
triple added earlier in the same commit.

What happens next depends on the backend. One with an `apply()` method
(`GraphDBBackend`, `FusekiBackend`, `OxigraphServerBackend` and the embedded
`OxigraphBackend`) takes all the runs together and sends them as one SPARQL update, which the store
applies as a single transaction. Any other backend (`InMemoryGraphBackend`,
`KGraphPyBackend`) gets one call per run, so a mixed commit is roughly four
backend calls.

```python
repo = load_toy()

for index in range(20):
    repo.L.VoltageLevel(name=f"VL-{index}")

with repo.measure() as work:
    repo.commit()

assert work.write_calls > 0
assert repo.query(L.VoltageLevels).count() == 22
```

On a remote store this is the difference between a second and a minute — see
[Performance](performance.md).

## What a commit returns

`commit()` returns a `Revision`, or `None` when nothing changed. It lists what
the commit did, per object, and the exact triples it added and removed per
profile:

```python
from lazycim import L
from lazycim.demo import load_toy

published = []
repo = load_toy(on_commit=[published.append])

line = repo.query(L.ACLineSegments).first()
line.name = "RENAMED"
revision = repo.commit()

assert published == [revision]
assert revision.changes[0].attribute == "IdentifiedObject.name"
print(revision.to_json()["changes"])
```

`on_commit` hooks run after the store holds the change, in order. A hook that
raises is logged, not raised: the commit has already happened. With a hook,
the change list is exact, at the cost of one query per commit. Without one,
the revision is built from the edits alone and costs nothing. Pass
`valid_time=` (timezone-aware) to say when the change is valid; it defaults to
now, in UTC. `repo.pending_changeset()` shows the exact change before you
commit:

```python
line.name = "RENAMED AGAIN"

pending = repo.pending_changeset()

assert not pending.is_empty()
assert repo.status().has_changes  # nothing was written
```

## Discarding

```python
repo = load_toy()
line = repo.query(L.ACLineSegments).first()
original = line.name

line.name = "MISTAKE"
assert repo.status().has_changes

repo.rollback()

assert line.name == original
assert repo.status().has_changes is False
```

`rollback()` restores modified fields in memory and drops created objects from
the cache. It touches the store only in the sense that it never reached it.

## What this is not

!!! warning "`commit()` is atomic only on a backend with `apply()`"

    On GraphDB, Fuseki and Oxigraph the whole commit is one SPARQL update, so
    the store writes all of it or none of it. On a backend without `apply()` (in-memory,
    KGraphPy) it is a batched flush: there is no backend-side transaction, and
    if the store fails partway through, some triples are written and some are
    not.

    Either way the exception reaches you and the pending state is **kept**, so
    you can look at `repo.status()` and retry or `rollback()`.

```python
repo = load_toy()
repo.L.VoltageLevel(name="PENDING")


def store_down(*args, **kwargs):
    raise OSError("store down")


repo.db.add_triples = store_down

try:
    repo.commit()
except OSError:
    pass

assert repo.status().has_changes  # the pending state is kept
```

Likewise, LazyCIM's caches are a snapshot taken when it first needed them. A
model another writer changes underneath you is not noticed until you call
`invalidate_caches()`.

## Cancelling a change by reverting it

Setting a field back to its original value removes the pending change rather
than recording a second one:

```python
repo = load_toy()
line = repo.query(L.ACLineSegments).first()
original = line.name

line.name = "A"
line.name = "B"
line.name = original

assert repo.status().has_changes is False
```

The original value is remembered from the first edit, so a field modified
several times still commits as one write.

## Objects built elsewhere

An object created outside the repository can be handed to it:

```python
repo = load_toy()
level = repo.L.VoltageLevel(name="TRACKED")

assert repo.status().has_changes
```

`repo.L` already tracks what it builds. `repo.add(obj)` is there for an object
assembled some other way.

## Cost

```python
repo = load_toy()
repo.query(L.ACLineSegments).first().name = "RENAMED"

with repo.measure() as work:
    repo.commit()

print(work)
assert work.write_calls >= 1
```

`QueryStats` counts reads, rows, writes and elapsed time. See
[Performance](performance.md).
