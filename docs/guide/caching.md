# Live data and cache expiry

A repository keeps every object it loads. Over a file that is exactly right:
nothing changes underneath you. Over a live store such as GraphDB, other
writers keep changing the data, and at very different rates. In CGMES the
state variables (SV) change every second, the steady-state hypothesis (SSH)
every few seconds, and the equipment (EQ) hardly ever.

A **cache policy** says, field by field, how long a loaded value may be served
from the cache before it is read again. Without one nothing ever expires, which
is how the library has always behaved.

## A first policy

The examples on this page move time by hand, so they run instantly. A real
repository uses `time.monotonic`.

```python
from lazycim import CachePolicy, L
from lazycim.demo import load_toy


class Clock:
    """A clock moved by hand."""

    now = 0.0

    def __call__(self) -> float:
        return self.now


clock = Clock()
repo = load_toy(cache_policy=CachePolicy({L.ACLineSegment.r: 10}), clock=clock)
line = repo.from_mRID("LINE-1")

assert line.r == 0.05
```

Now another writer changes the line's resistance in the store. The toy model
lives in memory, so the example plays that writer itself:

```python
from rdflib import Literal, URIRef

CIM = "http://iec.ch/TC57/CIM100#"
repo.db.graph.set((URIRef(line.uri), URIRef(f"{CIM}ACLineSegment.r"), Literal(0.07)))

assert line.r == 0.05  # still inside its ten seconds: served from the cache

clock.now = 10
with repo.measure() as work:
    assert line.r == 0.07

assert work.queries == 2
```

Once the ten seconds were up, reading `line.r` refetched the line. That cost 2
queries, the same as loading it, and updated the line **in place**. Everything
that holds `line` sees the new value:

```python
assert repo.from_mRID("LINE-1") is line
```

Only `r` has a TTL, so every other field is still served from the cache:

```python
clock.now = 1000
with repo.measure() as work:
    line.x
    line.name

assert work.queries == 0
```

## Writing rules

A rule maps a key to a TTL:

| Key | Covers |
| --- | --- |
| `L.ACLineSegment.r` | One field, on the class and its subclasses |
| `"ACLineSegment.r"` or a predicate IRI | Every field read from that predicate |
| `L.ACLineSegment` | Every field of the class and its subclasses |
| `"SV"` or a profile IRI | Every field whose predicate that CGMES profile declares (see [below](#by-cgmes-profile)) |

When several rules match a field, the **most specific one wins**:

1. a field rule;
2. the class rule nearest the object's own class: `L.ACLineSegment` beats
   `L.Equipment` on a line;
3. a profile rule;
4. `default`.

When two rules are equally specific, the shorter TTL wins. A rule of `None`
counts like any other rule, so it can exempt one field from a broader rule:

```python
from datetime import timedelta

policy = CachePolicy(
    {
        L.ACLineSegment: timedelta(hours=24),
        L.ACLineSegment.name: None,  # except the name: never
    },
    default=timedelta(minutes=5),
)

assert policy.default == 300
```

`mRID` never expires, whatever the rules say. It is the object's identity,
and equality and the cache's mRID keys depend on it.

### TTL values

| Value | Means |
| --- | --- |
| `None` | Never expires. This is the default. |
| seconds (`int` or `float`) or a `timedelta` | Expires that long after the object was fetched |
| `0` | Refetched on every read |

`0` costs a refetch on *every* read, 2 queries each time. A TTL of half a
second or more is usually what you want.

Infinity means the same as `None`. A negative or NaN TTL raises `ValueError`,
and anything that is not a number or a `timedelta` (a string, or a boolean)
raises `TypeError`:

```python
import math

assert CachePolicy({L.ACLineSegment.r: math.inf}) is not None

for bad, error in [(-1, ValueError), (math.nan, ValueError), ("5", TypeError)]:
    try:
        CachePolicy({L.ACLineSegment.r: bad})
    except error:
        pass
    else:
        raise AssertionError(f"expected {error.__name__} for {bad!r}")
```

### Changing the policy

`repo.cache_policy` can be replaced at any time. The new policy applies to
objects already loaded, too:

```python
repo.cache_policy = CachePolicy()  # stop all expiry
clock.now = 10**6

with repo.measure() as work:
    line.r

assert work.queries == 0
```

The environment variable `LAZYCIM_CACHE_TTL`, in seconds, sets the default TTL
of any repository built without a policy.

## What a refetch does

- **The whole object is reloaded**, and every field restarts its time from
  that moment. The TTL decides *when* an object is refetched; a refetch always
  brings everything.
- **The object is updated in place**, so it keeps its identity. A reference
  that still points at the same object keeps what it already resolved.
- **A collection you are holding is a snapshot**, like a number you read
  earlier: read `line.Terminals` again to get the fresh one. Members you
  already resolved are the same objects in both.
- **Your pending edits win.** A field you changed but have not committed keeps
  your value. The edit is rebased onto what the store now holds, so
  `rollback()` restores the store's current value and `commit()` replaces it.
- **Objects you created are never refetched** before you commit them.

```python
repo = load_toy(cache_policy=CachePolicy(default=10), clock=clock)
line = repo.from_mRID("LINE-1")
line.name = "RENAMED LOCALLY"

clock.now += 10
line.r  # expired: the line is refetched

assert line.name == "RENAMED LOCALLY"
assert repo.status().has_changes
```

## Batches, not one query per object

Expiry keeps the library's cost model: round trips are what you pay for.

- `query.all()`, `first()`, `prefetch()` and DataFrame projections refresh
  expired objects **in the same batch** as the ones they load.
- Iterating a `LazyList` refreshes its expired members a chunk at a time.
- Reading an expired field also refreshes the objects **fetched in the same
  batch** whose same field expired too. A loop over a result list therefore
  costs one batch after expiry, not one refetch per item:

```python
repo = load_toy(cache_policy=CachePolicy({L.ACLineSegment.r: 10}), clock=clock)
lines = repo.query(L.ACLineSegments).all()
clock.now += 10

with repo.measure() as work:
    resistances = [line.r for line in lines]

assert len(resistances) == 3
assert work.queries == 2
```

## Refreshing and expiring by hand

`repo.refresh()` reloads now, in one batch. It takes objects, proxies,
collections, or any iterable of them. `obj.refresh()` does the same for one
object:

```python
with repo.measure() as work:
    repo.refresh(lines)

assert work.queries == 2
assert lines[0].refresh() is lines[0]
```

`repo.expire()` queries nothing. It marks fields as expired, so their next read
refetches them. Use it when something outside the store tells you the data
changed, for example a message that a new SV snapshot was written:

```python
repo.expire(lines[0])  # every field of one object
repo.expire(L.ACLineSegment)  # every loaded line, and subclasses
repo.expire(L.ACLineSegment.r)  # one field on every loaded line
repo.expire(profile="SV")  # every field an SV predicate fills
repo.expire()  # everything
```

Pending work is never expired.

## Seeing another repository's commits

Each repository has its own cache, so a commit made through another
repository, or by anything else that writes to the store, stays invisible to
this one until its values expire or are refreshed. There is no change feed to
subscribe to. Three tools cover it, from most to least targeted. The examples
play the other writer with a second repository over the same store:

```python
from lazycim import CIMRepository, F, L
from lazycim.demo import load_toy

mine = load_toy()
theirs = CIMRepository(mine.db, default_namespace=mine.default_namespace)


def write(value):
    """Commit a new resistance for LINE-1 through the other repository."""
    theirs.from_mRID("LINE-1").r = value
    theirs.commit()


frame = mine.query(L.ACLineSegment).to_dataframe(r=F.r)
write(0.07)

stale = mine.query(L.ACLineSegment).to_dataframe(r=F.r)
assert 0.07 not in set(stale["r"])  # served from the cache
```

**`fresh=True`** makes one query read what it touches from the store, even
when that is cached. It works on `all()`, `first()` and `to_dataframe()`. The
cached objects are updated in place, so whatever holds them sees the new
values:

```python
with mine.measure() as work:
    current = mine.query(L.ACLineSegment).to_dataframe(fresh=True, r=F.r)

assert 0.07 in set(current["r"])
assert work.objects_refreshed > 0
```

Only what the query matches and the projection reaches is read again, and it
costs one batch per level of the paths however many rows there are. An object
reached twice is read once. `fresh` is an option of the query, so a projection
column cannot be called `fresh`.

**`repo.refresh_all()`** reloads every object the repository has loaded, in one
batch, whether or not a query touches it:

```python
line = mine.from_mRID("LINE-1")
write(0.09)
mine.refresh_all()

assert line.r == 0.09
```

Both keep what `refresh()` keeps: objects stay the same Python objects,
uncommitted edits survive and are rebased onto the new store value, and
objects pending creation or deletion are skipped.

### Asking first

`refresh_all()` costs a reload however little changed. When the data changes
rarely, ask the store first. `repo.change_token()` fingerprints it with one
aggregate query, and `repo.changed_since(token)` says whether it differs now.
Neither loads anything:

```python
token = mine.change_token()
assert not mine.changed_since(token)

write(0.11)
assert mine.changed_since(token)
```

`repo.refresh_if_changed(token)` combines the two: one probe when nothing
changed, the probe plus one reload when something did. Keep the token it
returns and pass it next time, which makes a polling loop:

```python
token = mine.refresh_if_changed(token)

assert line.r == 0.11
assert not mine.changed_since(token)
assert mine.refresh_if_changed(token) == token  # nothing to do
```

Pass a class to `change_token(L.ACLineSegment)` to fingerprint only the
instances of that class, so a busy part of the model does not trigger a reload
for a quiet one. The scope is stored in the token. It decides *whether* to
reload; `refresh_if_changed` still reloads everything that is loaded.

The probe is a **heuristic**. It counts the statements and totals the length
and numeric value of what they hold, plus a checksum of each value's digest. A
difference proves the data changed. No difference means it almost certainly
did not, but an edit that leaves all of those unchanged goes unseen. The probe
scans the triples, so on a very large store, scope it or probe less often.
Probes are recorded under their own query kind, `by_kind["probe"]`.

## Keeping a table up to date

A DataFrame is a copy: it does not change when the store does. `query.frame()`
takes the same columns as `to_dataframe()` and returns a `LiveFrame`, which
keeps what it needs to bring its table up to date. The table is `frame.df`,
indexed by the mRID of each matched resource:

```python
from lazycim import F

watched = load_toy(cache_policy=CachePolicy({L.ACLineSegment.r: 10}), clock=clock)
frame = watched.query(L.ACLineSegments).frame(r=F.r)
row = watched.from_mRID("LINE-1")

assert frame.df.loc["LINE-1", "r"] == 0.05
```

`frame.refresh()` reads again what the cache policy has expired, and nothing
else. With nothing expired it costs no query. Once something has, it costs the
same batch a projection costs, however many rows the frame holds:

```python
watched.db.graph.set((URIRef(row.uri), URIRef(f"{CIM}ACLineSegment.r"), Literal(0.09)))

with watched.measure() as work:
    assert not frame.refresh()  # inside its ten seconds

assert work.queries == 0

clock.now += 10
with watched.measure() as work:
    delta = frame.refresh()

assert work.queries == 2
assert [(c.mrid, c.column, c.old, c.new) for c in delta.changes] == [
    ("LINE-1", "r", 0.05, 0.09)
]
assert frame.df.loc["LINE-1", "r"] == 0.09
```

The returned `FrameDelta` lists each value that moved as a `CellChange`. The
values of `frame.df` are patched in place.

The policy says when a value may have changed. It says nothing about which
rows exist, so two options go further:

- **`refresh(members=True)`** runs the query's plan again, one query, and adds
  the rows the store gained and drops the ones it lost. They are listed in
  `delta.added` and `delta.removed`, by mRID. When rows come or go `frame.df` is
  replaced by a new table, so read it from the frame rather than keeping it.
- **`refresh(force=True)`** treats the objects of the rows as expired, whatever
  the policy says. What a column reaches *through a relationship* still follows
  the policy.

A row whose object the store no longer holds is dropped by any refresh that
reads it again.

**Several frames** refresh for fewer queries together than one by one.
`refresh_frames([a, b, c])` from `lazycim.frame` reads the rows of all of them
in one batch, and with `members=True` runs the plans of the frames that match
every instance of a class as one query. A path that ends in `.mRID` loads the
object it passes through when missing but does not refresh it: an mRID never
expires.

[Simulator models](simulation.md#keep-a-model-up-to-date) are built from
frames, which is how a model can follow the store.

## Objects deleted in the store

If a refetch finds nothing left of an object, the object is evicted from the
cache. Reading its fields then raises `ObjectDeletedError`; its `uri` and its
`repr` still work:

```python
from lazycim import ObjectDeletedError

line = lines[0]
repo.db.graph.remove((URIRef(line.uri), None, None))
repo.refresh(line)

try:
    line.r
except ObjectDeletedError as error:
    assert error.uri == line.uri
else:
    raise AssertionError("expected ObjectDeletedError")

assert line.uri not in repo.object_cache
```

`repo.refresh()` itself never raises for a deleted object. `obj.refresh()`
does.

## Watching it work

`repo.stats`, and every `repo.measure()` block, count what the cache did:

| Counter | Counts |
| --- | --- |
| `cache_hits` | Lookups by URI or mRID answered from the cache |
| `objects_expired` | Cached objects found expired |
| `objects_refreshed` | Objects reloaded in place |
| `objects_evicted` | Objects dropped because the store no longer held them |

Refetches are recorded under their own query kind, `by_kind["refresh"]`.

## By CGMES profile

`CachePolicy.cgmes_realtime()` is a starting point for a CGMES model that a
live system keeps updating:

| Profile | TTL |
| --- | --- |
| SV | 1 s |
| SSH | 10 s |
| TP | 10 s |
| EQ, GL, OP, everything else | never |

Every value can be overridden, and more rules can be added:
`CachePolicy.cgmes_realtime(ssh=60, rules={L.Analog: 1})`.

A profile rule needs to know which profile declares each predicate. CGMES
terms do not say: `SvVoltage.v` carries no mention of SV. Only the vocabulary
document it sits in does. So the **profile index** is built from each
vocabulary on its own:

- **From the store**, the default (`profile_index="store"`). This works when
  each vocabulary is loaded into **a named graph of its own**. The index is
  read once per repository, in 2 queries. See
  [Backends](backends.md#vocabularies-for-cache-expiry).
- **From the files**, `ProfileIndex.from_files(...)`. This works whatever the
  store looks like, including a store that merged every vocabulary into one
  graph, as the demo models do:

```python
from lazycim import ProfileIndex
from lazycim.demo import cgmes_profile_files, load_nordic44

index = ProfileIndex.from_files(*cgmes_profile_files())
repo = load_nordic44(
    cache_policy=CachePolicy.cgmes_realtime(profile_index=index), clock=clock
)
voltage = repo.query(L.SvVoltages).first()
line = repo.query(L.ACLineSegments).first()
clock.now += 3600

with repo.measure() as work:
    line.r  # EQ: never expires
assert work.queries == 0

with repo.measure() as work:
    voltage.v  # SV: expired after one second
assert work.by_kind["refresh"] == 2
```

If profile rules find no vocabulary graphs in the store, the repository warns
once, and no field matches those rules.

A predicate that several profiles declare, such as `IdentifiedObject.name`,
belongs to the **first** of them in the precedence EQ, TP, SSH, SV, GL, OP.
So `name` follows EQ, not SV. Change the order with
`CachePolicy(..., profile_precedence=(...))`.

Only CGMES 3.0 vocabularies name their profile (`dcat:keyword`). CGMES 2.4.15
is not supported yet.

## Limits

- **Expiry is lazy.** Nothing refreshes in the background: a value is checked
  when it is read. An object you never read again costs nothing.
- **Another repository's commits are not pushed to you.** They are seen when
  values expire, or when you ask: `fresh=True`, `refresh_all()` or
  `refresh_if_changed()`. See
  [Seeing another repository's commits](#seeing-another-repositorys-commits).
- **One thread per repository.** Nothing is locked.
- **The schema never expires.** Class hierarchies, domains and ranges are
  still cached for good. Call `invalidate_caches(ontology=True)` if another
  writer changes the ontology.
- **A DataFrame is not a snapshot.** With TTLs shorter than the projection
  takes, rows can come from different refetches.
- **A reverse collection follows its forward predicate.** `line.Terminals` is
  made of `Terminal.ConductingEquipment` statements, so rules on `L.Terminal`
  or on that predicate apply to it, not `L.ACLineSegment`. To target it on the
  line, use `L.ACLineSegment.Terminals`.

→ [Laziness and caching](../internals/laziness.md) · [Performance](performance.md)
