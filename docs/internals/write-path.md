# The write path

How an assignment becomes triples in a store.

## The sequence

```mermaid
sequenceDiagram
    autonumber
    participant U as Your code
    participant O as DynamicCIMObject
    participant R as CIMRepository
    participant B as Backend

    U->>O: line.name = "NEW"
    O->>O: reject fields the ontology<br/>does not declare
    O->>R: _record_modification(old, new)
    Note right of R: _modified[uri][field] = (old, new)

    U->>R: repo.L.Analog(name=...)
    R->>R: validate field names<br/>mint urn:uuid:<mRID>
    Note right of R: _created[uri] = obj

    U->>O: obj.delete()
    O->>R: _deleted[uri] = obj

    U->>R: commit()
    R->>R: collect operations, in order
    R->>R: coalesce contiguous runs

    R->>B: add_triples(created)
    R->>B: remove_triples(old values)
    R->>B: add_triples(new values)
    R->>B: remove_triples(deleted)
    Note right of B: ~4 calls for a mixed commit
```

## Tracking

Three dicts on the repository:

```text
_created:  uri -> object
_modified: uri -> field -> (old, new)
_deleted:  uri -> object
```

`DynamicCIMObject.__setattr__` is the hook. It rejects fields outside the
ontology, then records the change. Two details make the record correct rather
than merely present:

**Created objects are skipped.** Their fields are written wholesale at commit,
so recording individual modifications would duplicate the work.

**Changes coalesce.** The *original* value is preserved across repeated edits,
and setting a field back to it **deletes the entry**:

```python
from lazycim import L
from lazycim.demo import load_toy

repo = load_toy()
line = repo.query(L.ACLineSegments).first()
original = line.name

line.name = "A"
line.name = "B"
line.name = original

assert repo.status().has_changes is False
```

A field edited five times commits as one write.

## Creating

`repo.L.VoltageLevel(name=..., Substation=sub)` goes through `_create_object`:

1. Resolve the namespace, from the argument or `default_namespace`. Neither
   means a `ValueError` — there is nowhere to mint a URI.
2. Validate every field name against the ontology schema.
3. Build the class from **ontology fields only**, never discovered ones.
4. Generate an `mRID` (a uuid4) unless given, and derive the URI as
   `urn:uuid:<mRID>`.
5. Register in `_created` and in the object cache, under both keys.

## Relating

`collection.add(obj)` has to work out which field on the *child* points back at
the owner. `_resolve_child_predicate` scans the child's ontology schema for a
predicate whose `rdfs:range` matches the owner's class — accepting an
**ancestor** range, because real CGMES declares `Measurement.Terminal` over
`ACDCTerminal` rather than `Terminal`.

If the candidate set is not exactly one, it raises rather than guessing.

The link is then recorded as a modification **of the child**, which matches how
RDF stores it.

## Commit

Not a transaction — an ordered, coalesced flush:

```text
created additions
modification removals   (old values)
modification additions  (new values)
deletion removals
```

Order is **preserved rather than grouped by kind**, because a removal can match
a triple added earlier in the same commit. Running every addition first would
change what a commit means.

Removals are hoisted ahead of additions only *within* the modification phase,
where a removal targets `(uri, predicate, old value)` and each `(uri,
predicate)` is modified at most once — so it cannot match another field's
addition.

Contiguous runs of the same kind are then coalesced into one backend call.

### Capability probing

Backends are duck-typed, so the repository asks rather than assumes:

```py
batch = getattr(backend, "add_triples", None)
```

Present, and it gets one call. Absent, and the single-triple method is looped.
Third-party backends do not inherit the Protocol, so `isinstance` would be
wrong here.

### Deletion cascades

A delete emits two wildcard patterns — `(uri, *, *)` and `(*, *, uri)` — so
nothing is left pointing at a resource that no longer exists.

### A trap worth knowing

Writing a created object skips `LazyList` values explicitly. Because an unset
capitalised field reads as an empty `LazyList` rather than `None` (see
[Laziness](laziness.md#3-empty-collections-that-do-not-exist-yet)), a naive
"write every non-None field" once serialised `"<LazyList count=0>"` into the
graph as a literal — including where the value had to be an IRI.

## Rollback

```python
repo = load_toy()
line = repo.query(L.ACLineSegments).first()
original = line.name

line.name = "MISTAKE"
repo.rollback()

assert line.name == original
```

Field values are restored **untracked** — the repository reference is
temporarily cleared so the restoration does not itself record a change — and
created objects are evicted from the cache.

## What it is not

!!! warning "There is no atomicity"

    `commit()` is a batched flush. If the backend fails partway, some triples
    are written and some are not, and `_created`/`_modified`/`_deleted` are
    cleared regardless. There is no backend-side rollback.

    For real transactions, drive them at the store.

## Cost

| Operation | Backend calls |
| --- | --- |
| 100 created objects | ~2 |
| a mixed commit | ~4 |
| 500 deletes (GraphDB) | 2 requests |

Accumulate and commit once; committing in a loop is the write-side N+1.

→ [Transactions](../guide/transactions.md) · [Writing a backend](backend-protocol.md)
