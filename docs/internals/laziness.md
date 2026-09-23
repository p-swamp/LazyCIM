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

node = terminal.ConnectivityNode   # still a proxy here
assert node.name is not None       # this is what resolved it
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
| `object_cache` | URI **and** mRID → object | `invalidate_caches(instances=True)` |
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

**Staleness is not detected.** The ontology caches are a snapshot from when
they were first needed. A schema another writer changes is not noticed until
you drop them. For a long-running process over a changing store, prefer a fresh
repository per unit of work.

→ [Batching](batching.md) · [Performance](../guide/performance.md)
