# Performance

LazyCIM's cost model is **round trips to the store**. Over a remote SPARQL
endpoint that count, not local CPU time, is what you wait for, so the library
spends CPU freely to avoid queries.

```python
from lazycim import F, L
from lazycim.demo import load_nordic44

repo = load_nordic44()
```

## Measuring

`measure()` reports the backend work done inside a block:

```python
with repo.measure() as work:
    repo.query(L.ACLineSegments).all()

print(work)
assert work.queries > 0
```

```text
QueryStats(queries=6, rows=3541, seconds=1.746, writes=0, catalog=1, instance=2, ontology=2, plan=1, hits=68)
```

| Field | Meaning |
| --- | --- |
| `queries` | read round trips |
| `rows` | rows they returned |
| `seconds` | wall clock inside the block |
| `write_calls` | write round trips |
| `triples_written`, `triples_removed` | triples in those writes |
| `by_kind` | queries split by purpose |
| `cache_hits` | lookups by URI or mRID answered from the cache (`hits=` in the printout) |
| `objects_expired`, `objects_refreshed`, `objects_evicted` | what the [cache policy](caching.md) did: objects found expired, reloaded in place, dropped because the store no longer holds them |

The printout shows the cache counters only when they are not zero.

The kinds are `ontology` (schema discovery), `instance` (loading objects),
`refresh` (reloading objects whose fields expired), `plan` (the query itself),
`catalog`, `lookup`, `probe` (fingerprinting the store to see whether it
changed) and `other`. A block dominated by `ontology` or `catalog` is doing
first-touch work that will not repeat.

`repo.reset_stats()` zeroes the counters outside a block.

## The guarantees

Measured on the 68-line Nordic44 model, with the schema already read and no
object cached. The first query of a repository costs more, as the figure in
brackets shows:

| Operation | Queries | Grows with model size? |
| --- | --- | --- |
| `count()`, `exists()` | 1 | no |
| `all()` on 68 objects | 3 (6 the first time) | no |
| DataFrame, 68 rows across a relationship (`name`, `Terminals.ConnectivityNode.name`) | 7 (10) | no |
| DataFrame along a deeper path, to `BaseVoltage.nominalVoltage` through the `ConnectivityNodeContainer` | 11 (14) | no |
| `len(collection)` | 0 | no |

The important column is the last one. Loading 68 objects costs the same number
of queries as loading 6800 — the work is batched, not per-object. The test
suite asserts the *slope*, so a regression that adds a query per object fails
CI even if the absolute count looks small.

```python
with repo.measure() as work:
    repo.query(L.ACLineSegments).count()

assert work.queries == 1
```

```python
cold = load_nordic44()
with cold.measure() as first:
    cold.query(L.ACLineSegments).all()

warm = load_nordic44()
warm.query(L.ACLineSegments).count()  # reads the schema
with warm.measure() as second:
    warm.query(L.ACLineSegments).all()

assert (first.queries, second.queries) == (6, 3)
```

## Where the queries go

Loading a set of objects costs:

1. one **plan** query returning the matching URIs
2. **ontology** queries, once per repository: the store's namespaces, and the
   whole schema (every class's ancestors and properties) in one read
3. **instance** queries, two per batch: one for the objects' own triples, one
   for references pointing at them

Only the third grows with how much you load, and it grows per *batch*, not per
object.

The ontology cost is paid once per repository, whatever classes follow:

```python
fresh = load_nordic44()

with fresh.measure() as first:
    fresh.query(L.Substations).all()

with fresh.measure() as second:
    fresh.query(L.Substations).all()

assert second.by_kind["ontology"] == 0
```

## Batching { #batching }

`batch_size` controls how many resources are fetched per round trip. The
default is 200, chosen to keep a `VALUES` block inside the request-size limits
of typical endpoints.

```python
big = load_nordic44(batch_size=500)

assert big.batch_size == 500
```

Raise it to cut round trips on a fast link; lower it if your endpoint rejects
large queries.

Iterating a collection fetches a batch at a time, so breaking out early costs
at most one batch rather than the whole collection.

## Prefetching

When you know you are about to touch many objects, warm the cache in one go:

```python
uris = [obj.uri for obj in repo.query(L.Substations).all()]

with repo.measure() as work:
    repo.prefetch(uris)

assert work.queries >= 0
```

`prefetch()` never reloads something already cached — it will not replace an
object you are holding, and never discards pending edits.

You rarely need it by hand: `.all()` and `to_dataframe()` already do it.

## Avoiding the N+1

The classic mistake is filtering in Python:

```python
# Loads every line, then discards most of them.
slow = [line for line in repo.query(L.ACLineSegments).all() if "ARENDAL" in line.name]

# Filters in the database; only matches come back.
fast = repo.query(L.ACLineSegments).where(F.name.contains("ARENDAL")).all()

assert len(slow) == len(fast) == 4
```

Same for collections — prefer `collection.where(...)` to a comprehension over
it, and `F.Terminals.count` to `len(obj.Terminals)` when you only want to
filter on the size.

## DataFrames are already batched

A projection does not cost a query per row. LazyCIM walks every column one
relationship at a time, warming the cache level by level, so the cost depends
on how deep your paths go rather than how many rows there are:

```python
with repo.measure() as work:
    repo.query(L.ACLineSegments).to_dataframe(
        name=F.name,
        node=F.Terminals.ConnectivityNode.name,
    )

assert work.queries < 40
```

## Writes

`commit()` sends batched calls rather than one per triple. A backend with an
`apply()` method sends the whole commit as one SPARQL update, which the store
applies as a single transaction, also when it writes to
[named graphs](named-graphs.md): that is `GraphDBBackend`,
`OxigraphServerBackend` (one HTTP request) and the embedded `OxigraphBackend`
(no request at all). A backend without it (`InMemoryGraphBackend`,
`KGraphPyBackend`) gets roughly four calls for a mixed commit, and is not atomic.
See [Transactions](transactions.md#what-a-commit-actually-sends).

Accumulate your changes and commit once. Committing in a loop is the write-side
N+1.

## Caches, and when to drop them

Everything is cached per repository: loaded objects, the schema (inheritance
and properties, read once), the predicate catalogue. Loaded fields
expire only under a [cache policy](caching.md); the rest never does.

That means memory grows with what you touch, and without a policy a model
another writer changes underneath you is not noticed. To drop the caches:

```python
repo.invalidate_caches()  # everything
repo.invalidate_caches(instances=False)  # just the schema
repo.invalidate_caches(ontology=False)  # just the objects
```

Pending changes always survive — an object with unsaved edits is never evicted.

For a long-running process over a changing store, either give the repository a
cache policy or use a fresh repository per unit of work, rather than
invalidating a shared one.

## What expiry costs

A refetch costs what loading costs: two queries per batch of `batch_size`
objects. Expiry keeps the batching:

| Operation after expiry | Queries |
| --- | --- |
| reading a field that has not expired | none |
| reading an expired field | one refetch batch, shared with the objects fetched alongside it |
| `query.all()`, `first()`, a DataFrame | the plan query plus one batch, missing and expired together |
| iterating an expired `LazyList` | one batch per chunk |
| a field with TTL `0` | two on **every** read |
| profile rules | two ontology queries, once, when the index is read from the store |

```python
from lazycim import CachePolicy, L
from lazycim.demo import load_toy

now = [0.0]
repo = load_toy(cache_policy=CachePolicy(default=60), clock=lambda: now[0])
lines = repo.query(L.ACLineSegments).all()
now[0] = 60

with repo.measure() as work:
    [line.length for line in lines]

assert work.queries == 2
assert work.objects_refreshed == 3
```

`work.objects_expired`, `objects_refreshed` and `objects_evicted` say what the
cache did inside a `measure()` block. See
[Live data and cache expiry](caching.md).

## Choosing a backend

The embedded `OxigraphBackend` (`pip install 'LazyCIM[oxigraph]'`) parses and
queries several times faster than the rdflib backend. On Nordic44, on one
laptop (median of five runs), against the rdflib backend's copy of the model the
demo has already parsed:

| | rdflib backend | `OxigraphBackend` |
| --- | --- | --- |
| Load the model and its profiles | 1.2 s | 0.35 s |
| First query (`count()` of the 68 lines) | 740 ms | 37 ms |
| `.all()` of the 68 lines | 170 ms | 44 ms |
| A DataFrame across a relationship | 345 ms | 95 ms |

These are one machine's numbers, not a benchmark; the query counts are the same
on both. See [Backends](backends.md#oxigraph). `OxigraphServerBackend` speaks to
an Oxigraph server over HTTP, so there the round trips matter again.

## Local is not remote

Every number on this page was measured against an in-memory graph, where a
query costs microseconds. The query *counts* carry over to a remote store; the
seconds do not. When tuning for GraphDB, watch `queries` and `write_calls`, not
`seconds`.
