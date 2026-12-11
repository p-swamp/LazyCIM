# Batching

The property the library works hardest to hold: **cost does not grow per
object.** Loading 68 resources and 6800 resources takes the same number of
queries per batch, not one query each.

## Why it matters

Over a remote endpoint a round trip dominates everything. The instrumentation
module says it plainly:

> Over a remote triplestore that count, not the local CPU time, is what a user
> waits for.

So the measurements that matter are query counts, and the test suite asserts
the **slope** rather than the absolute number — extra queries per additional
object. A fixture gaining a triple should not move a threshold, but a
regression that adds a query per object must fail.

## Where batching happens

### Loading instances

`batch_size` resources per chunk (200 by default), and two queries per chunk —
forward and reverse. See [The read path](read-path.md#4-loading-the-instances).

The default is chosen to keep a `VALUES` block inside the request-size limits
of typical SPARQL endpoints.

### Refreshing expired objects

Expiry reuses the same two queries. `prefetch` splits what it is given into
missing and expired objects and loads both with one fetch, counted as
`instance` queries, or `refresh` when nothing was missing. Objects fetched
together remember it. When one of them is read after its field expired, the
others whose same field expired are refreshed with it, so a loop over a result
list costs one batch rather than one refetch per object. See
[Live data and cache expiry](../guide/caching.md#batches-not-one-query-per-object).

### Schema discovery

One query for an entire inheritance chain rather than one per class. A CGMES
leaf sits six levels deep, so the per-class form cost six round trips to learn
one schema.

### Iterating a collection

Chunked, so a full pass is batched while a caller who breaks out early pays for
at most one chunk:

```python
from lazycim import L
from lazycim.demo import load_nordic44

repo = load_nordic44()
line = repo.query(L.ACLineSegments).first()

for terminal in line.Terminals:
    break  # costs one chunk, not the whole collection
```

### DataFrame projection

The most involved case. A two-column projection across a relationship used to
cost roughly fifteen queries **per row**; it now costs the same at four rows as
at four hundred.

`_prefetch_for_projection` warms the cache before any row is built:

1. Prefetch every matched URI, across all scopes.
2. Build a frontier per column, rooted at that column's scope.
3. Advance **every column one segment at a time, in lockstep**, so a level
   costs one batch no matter how many columns share it.
4. Run one level *past* the last segment — flattening a leaf loads it to read
   its `mRID`, and a class projection loads it to read its `rdf:type`.

Each level is strictly two-phase: collect, then fetch, then expand. The split
matters because expanding a collection iterates it, which would otherwise
resolve members one at a time and put the per-row cost straight back.

```python
from lazycim import F

with repo.measure() as work:
    repo.query(L.ACLineSegments).to_dataframe(
        name=F.name,
        node=F.Terminals.ConnectivityNode.name,
    )

assert work.queries < 40
```

!!! info "The prefetch pass is advisory"

    It loads nothing that path evaluation would not load anyway, just in
    batches. Evaluation is untouched, so a URI the pass misses is still
    resolved on demand and an over-fetch changes nothing but the cache.

    That is why it can swallow exceptions and speculate: **a bug there can cost
    queries but cannot corrupt a result.**

### Commits

Operations are collected in order and coalesced into contiguous runs, so a
mixed commit is about four backend calls. A backend with `apply`
(`GraphDBBackend`, `FusekiBackend`, `OxigraphServerBackend`, the embedded
`OxigraphBackend`)
takes every run at once and sends the whole commit as one SPARQL update: one
request, whatever the size. The one request per chunk is the fallback, in
`add_triples` and `remove_triples`: triples go 1000 to a request, and removals
are partitioned by pattern shape, so deleting 500 objects is two requests there. See [The write path](write-path.md).

## Measured

On the 68-line Nordic44 model:

| Operation | Queries | Per object? |
| --- | --- | --- |
| `count()` / `exists()` | 1 | no |
| `.all()` | 6 cold, 3 once the schema is loaded | no |
| `len(collection)` | 0 | no |
| DataFrame across a relationship | 10 cold, 7 once the schema is loaded | no |
| DataFrame down to `BaseVoltage.nominalVoltage` | 14 cold, 11 once the schema is loaded | no |
| touching an absent collection 50× | 0 | no |
| second object of a known class | 0 ontology | no |

```python
with repo.measure() as work:
    repo.query(L.ACLineSegments).count()

assert work.queries == 1
```

## The trade

**Batching versus early exit.** A collection could be loaded in one query, but
then `for x in collection: break` would pay for all of it. Chunking splits the
difference.

**`batch_size` versus request size.** Larger batches mean fewer round trips and
bigger `VALUES` blocks. Raise it on a fast link to a tolerant endpoint; lower
it if your endpoint rejects large queries.

**Prefetch versus over-fetch.** The projection pass may load objects a row
never reads. Being advisory is what makes that safe.

→ [Performance](../guide/performance.md) · [Laziness and caching](laziness.md)
