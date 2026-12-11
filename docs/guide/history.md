# History and past views

Opt in with `history=True`, and every `commit()` also records a revision in
the store, in the same request as the data. Each revision has a *valid
time*: when the change holds in the real world, such as the time of the
measurement it came from. `repo.history.as_of(t)` then opens the model as it
was at `t`, as a read-only repository.

History needs a [graph layout](named-graphs.md), because every triple must
belong to a profile, and a backend with `apply()` and `update()`. Oxigraph,
Fuseki and GraphDB all qualify.

## Recording revisions

<!-- requires: pyoxigraph -->
```python
from datetime import UTC, datetime, timedelta

from lazycim import L
from lazycim.demo import load_nordic44
from lazycim.history import BackdatedChangeError, HistoryConfig

repo = load_nordic44(backend="oxigraph", history=True)
breaker = repo.query(L.Breakers).first()
was_open = breaker.open

t1 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
breaker.open = not was_open
r1 = repo.commit(valid_time=t1)
assert r1.seq == 1 and r1.changes[0].attribute == "Switch.open"

breaker.open = was_open
r2 = repo.commit(valid_time=t1 + timedelta(minutes=5))
assert r2.previous == r1.id
assert repo.history.head().id == r2.id
```

`commit()` returns the [revision](transactions.md#what-a-commit-returns): its
`seq` (1, 2, …), the `previous` revision, and what changed per object and
per triple. `valid_time` defaults to now. It must be timezone-aware; a naive
datetime raises `ValueError`.

The first commit also writes *genesis* (seq 0): a copy of every profile as it
was before that commit. Every replay starts from genesis or from a later
copy.

`repo.history` reads the record back:

- `head()` returns the latest revision.
- `at(t)` returns the revision valid at `t`: the latest with a valid time at
  or before `t`.
- `revisions(since, until)` returns the revisions with a valid time after
  `since` and up to `until`, in order.

Revisions read back this way carry their object changes, not their triples.

## Linear time

History is linear: a commit's valid time may equal the head's but not be
earlier. An earlier one raises `BackdatedChangeError` before anything is
sent, and the edits stay pending:

<!-- requires: pyoxigraph -->
```python
breaker.open = not was_open
try:
    repo.commit(valid_time=t1)
except BackdatedChangeError:
    repo.rollback()
```

## Opening the past

<!-- requires: pyoxigraph -->
```python
then = repo.history.as_of(t1 + timedelta(minutes=1))
assert then.from_mRID(breaker.mRID).open is (not was_open)
assert then.read_only

only_ssh = repo.history.as_of(t1, profiles=["SSH"])
assert list(only_ssh.graphs.model) == ["SSH"]
```

`as_of(t)` rebuilds each profile in an in-memory Oxigraph store and returns a
repository over it. That repository has the same layout, restricted to
`profiles` when given, and the same namespace settings. It is read-only:
setting a field, creating, adding or deleting an object, and committing all
raise `ReadOnlyRepositoryError`. A profile with no data at `t` is an empty
graph.

Each profile is rebuilt from its latest full copy at or before `t`, by
applying the revisions in between. When undoing the latest revisions from
the live graph touches fewer of them, that is done instead. Each revision is
checked against the state it is applied to: when a replay meets a triple
that a write outside LazyCIM added or removed, it raises
`HistoryDivergedError`. An outside write to triples no replayed revision
touches is not detected. A replay that starts from a copy never sees it; a
replay that undoes revisions from the live graph keeps it.

A profile that joins the layout after genesis, such as an SV graph that
`graphs="discover"` finds later, is copied by the next commit as it was at
the head before that commit. `as_of` gives an empty graph for it at earlier
times. Keywords that name the same graph are one profile, under the first
keyword in sorted order.

`as_of` needs the `oxigraph` extra: `pip install 'lazycim[oxigraph]'`.

## Storage policies

`HistoryConfig` says what a revision stores for each profile:

| Setting | What a revision stores | Default |
| --- | --- | --- |
| `diff` | The triples it added and removed | Every profile but SV |
| `snapshot` | The profile's whole graph after the commit | SV |
| `checkpoint_every=N` | Also, every N revisions, a whole copy of every `diff` profile, so that a replay never starts further back than N revisions | 500 |

SV defaults to `snapshot` because a state-estimator run rewrites almost
every SV value, which makes a diff about twice the size of a copy. On
Nordic44, one SV snapshot is roughly 3,000–5,000 triples. At one SE run
every 5 s, that comes to about 17,000 revisions and 50–90 million triples a
day.

```py
repo = CIMRepository(
    backend,
    graphs="discover",
    history=HistoryConfig(
        policy={"SV": "snapshot", "SSH": "snapshot"}, checkpoint_every=200
    ),
)
```

## Retention

Every revision is kept for now (`retention=KeepAll()`, the only policy).
`HistoryConfig.retention` and the `lzh:compacted` flag on each revision are
reserved for a retention policy, and `as_of` already skips compacted
revisions. The policy will be decided from the Nordic44 load test.

## Where history lives

History lives in named graphs of the same store, under
`urn:lazycim:history:`:

- A meta graph holds the head, genesis and one record per revision.
- One graph per revision and profile holds that revision's added and
  removed triples, or its copy.

LazyCIM reads only the data graphs of the layout, so history never shows up
in queries or object loads. `graphs="discover"` ignores the history graphs.
A layout with a graph inside the history namespace is refused.

!!! warning "`unionDefaultGraph`"
    On a Fuseki dataset with `tdb2:unionDefaultGraph true`, other tools that
    query without `FROM` or `GRAPH` see every named graph, history included.
    Readers should use LazyCIM or name their graphs with `FROM`.

### Opening it without `history=`

A repository made without `history=` still reads the latest version:

- With `graphs=` or `graphs="discover"`, it reads the layout's data graphs.
- With no `graphs=`, it asks the store whether it keeps a history. When it
  does, the repository discovers its layout as `graphs="discover"` would,
  because a default graph that is the union of every graph also holds the
  history's copies. A store whose graphs are not named
  `cgmes:model:<keyword>` raises `HistoryLayoutError`; pass `graphs=`.

It cannot write to it, because the history would not record the commit:
`commit()` raises `HistoryNotEnabledError` before anything is sent, and the
edits stay pending. Open the store with `history=True`, or with the
`HistoryConfig` the history was written with.

The question is asked once per repository, of the default namespace
`urn:lazycim:history:` only. A history kept under another namespace, or
started after the repository asked, is not seen.

## Two writers

A commit is guarded by the head it was built on: the head it read before
reading the store to work out its exact change. When another writer
commits first, nothing is written and the commit raises
`HistoryConflictError`, with the edits still pending. To recover, discard
them with `rollback()`, reload what you need, and make the edits again.

## Limitations

- The state before the first commit cannot be reached through `as_of`:
  genesis takes the first commit's valid time.
- Writes made outside LazyCIM are not recorded, and only partly detected: a
  replay raises `HistoryDivergedError` when they touch the triples it
  replays.
- Data graphs must hold no blank nodes; a history copy would not keep their
  identity.
- `as_of` needs `lazycim[oxigraph]`.

## Errors

All are importable from `lazycim.history` and derive from `HistoryError`.

| Error | When |
| --- | --- |
| `HistoryNotEnabledError` | `repo.history`, or a commit to a store that keeps a history, on a repository made without `history=` |
| `HistoryLayoutError` | `history=` without a graph layout, or on a backend without `apply()` and `update()`; no `graphs=` on a store that keeps a history in graphs not named by the convention |
| `BackdatedChangeError` | A valid time before the head's; nothing is sent |
| `HistoryConflictError` | Another writer moved the head first; nothing is written |
| `HistoryDivergedError` | A replay found the store written outside LazyCIM |
| `BeforeGenesisError` | `at(t)` or `as_of(t)` before the first revision |
| `ReadOnlyRepositoryError` | A write on an `as_of` view |
| `DifferenceConflictError` | Reserved for importing difference files |
