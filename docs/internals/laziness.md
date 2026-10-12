# Laziness and caching

There are **four** distinct deferral mechanisms, at different layers. None use
descriptors; they are proxies, attribute interception and deferred compilation.

## 1. `LazyObject` — a single reference

When grouping instance rows finds one object-valued reference, it stores a
proxy holding only a repository and a URI:

```python
from lazycim import L
from lazycim.demo import load_toy

repo = load_toy()
terminal = repo.query(L.Terminals).first()

node = terminal.ConnectivityNode  # still a proxy here
assert node.name is not None  # this is what resolved it
```

`__getattr__` forwards to the loaded object, and so does `__setattr__` — a
write through a proxy reaches the real object and its change tracking.

The interesting method is `__eq__`, which **compares URIs without loading
either side**:

```python
line = repo.query(L.ACLineSegments).first()

assert line.Terminals[0].ConductingEquipment == line
```

That costs nothing.

## 2. `LazyList` — a collection

Holds the member URIs plus a parallel cache of resolved objects. The URIs
arrive with the parent, so size is free:

```python
with repo.measure() as work:
    size = len(line.Terminals)

assert size == 2
assert work.queries == 0
```

Iteration is **chunk-prefetched**: members are fetched a batch at a time, so a
full pass is batched while a caller who breaks out early pays for at most one
chunk.

`.where()` on a collection does not load it either — it builds a `CIMQuery`
rooted in the member URIs, keeping the filter in the database.

## 3. Empty collections that do not exist yet

The subtle one. When a capitalised attribute reads as `None`,
`DynamicCIMObject.__getattribute__` asks the repository whether the ontology
declares a reverse collection there, and synthesises an **empty, attachable**
`LazyList`.

That is what makes this work before any terminal exists:

```python
node = repo.query(L.ConnectivityNodes).first()

# Even where the data states no terminals, this is a collection you can
# attach to rather than None.
assert node.Terminals is not None
```

It is also the hottest path in the library — it fires on every capitalised
attribute access that is `None` — which is why the resolution is cached. Only
the *resolution* is: the `LazyList` itself is rebuilt per caller so each stays
bound to its own owner.

!!! note "This caused a real bug"

    Because an unset relationship reads as an empty `LazyList` rather than
    `None`, the commit path once stringified one into the graph as the literal
    `"<LazyList count=0>"` — including where the value had to be an IRI. The
    write path now skips `LazyList` values explicitly.

## 4. `CIMQuery` — deferred compilation

A frozen dataclass. `__getattr__` extends the traversal, `.where()` appends an
expression, and both return a new query. Nothing touches the backend until a
terminal operation.

```python
query = repo.query(L.ACLineSegments).Terminals.ConnectivityNode

with repo.measure() as work:
    pass

assert work.queries == 0
```

## The caches

All per-repository, unbounded, process-local:

| Cache | Key → value | Dropped by |
| --- | --- | --- |
| `object_cache` | URI **and** mRID → object | `invalidate_caches(instances=True)`; refreshed in place by expiry, `refresh()` and `expire()` |
| TTL tables | rdf:type → field → TTL | rebuilt when the policy or the ontology cache changes |
| profile index | predicate → profiles | read at most once; dropped with the ontology |
| model factory | class name → Pydantic class | never |
| `schema_cache` | rdf:type → fields | `invalidate_caches(ontology=True)` |
| ontology schema | class → field → (type, predicate) | idem |
| inheritance chains | class → chain | idem |
| ranges | predicate → range (**including misses**) | idem |
| domain properties | class → properties | idem |
| empty collections | (class, field) → predicate | idem |
| namespace predicates | namespace → local name → URIs | idem |

Two details worth knowing.

**Negative results are cached.** A predicate with no declared range is
remembered *as* having none — an undeclared range that is not remembered is
re-queried forever.

**Eviction spares pending work.** Dropping the instance cache keeps anything
created, modified or deleted:

```python
repo = load_toy()
line = repo.query(L.ACLineSegments).first()
line.name = "PENDING"

repo.invalidate_caches(instances=True)

assert repo.status().has_changes
```

Replacing an object a caller is holding would silently discard their edits.

## What this costs you

**Memory grows with what you touch.** Strong references, no weakrefs, no LRU.
The only lever is `invalidate_caches()`.

**Instances go stale only as long as the policy allows.** Without a
[cache policy](../guide/caching.md) a loaded object is never re-read. With
one, each field has a time to live, and reading a field past it refetches its
object in place.

**The schema is never re-checked.** The ontology caches are a snapshot
from when they were first needed. A schema another writer changes is not
noticed until you drop them with `invalidate_caches(ontology=True)`.

## Expiry

Expiry applies the same laziness to freshness: nothing is checked until it is
read. Every loaded object carries three pieces of bookkeeping, stamped when it
is fetched:

| Attribute | Holds |
| --- | --- |
| `_fetched_at` | The clock reading when it was fetched |
| `_ttl_fields` | Its class's TTL table: field → seconds, only for fields that can expire |
| `_fetch_group` | The URIs it was fetched with |

A refetch always reloads the whole object, so one timestamp serves every
field: a field expires `ttl` seconds after `_fetched_at`.

**The check is on the hot path, so it is one dict lookup.**
`DynamicCIMObject.__getattribute__` asks whether the name read is in
`_ttl_fields`. Methods, dunders, pydantic internals and fields that never
expire are not, so reading them costs one miss on a small dict. Only a name in
the table reaches the slow path, which compares the clock with `_fetched_at`.
The table is shared by every object of a class and changed in place, so a new
policy reaches objects already loaded without visiting them.

**An expired read refetches its batch.** The slow path refreshes the object
together with the objects in its `_fetch_group` whose same field expired. This
is what keeps a loop over a result list at one batch after expiry. The
refreshed values are written straight into the object's storage, so no change
is recorded and pending edits are left alone. A guard keeps a read made during
a refresh from starting another.

**Batches check expiry too.** `prefetch` sorts what it is given into missing
and expired, and loads both in one fetch. `LazyList` and the DataFrame
prefetch treat an expired resolved member like an unresolved one.

**A deleted object gets a tombstone table,** which claims every data field.
Reading one raises `ObjectDeletedError`; everything else still works.

The TTLs themselves come from `CachePolicy.resolve`, a pure function of the
field name, the predicates it was read from and the class chain. The
repository memoises it per class and field, so a policy costs nothing per
object.

→ [Batching](batching.md) · [Performance](../guide/performance.md)
