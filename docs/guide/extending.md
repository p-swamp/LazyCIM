# Data outside the graph

A CIM graph describes *what is measured*: an `Analog` on a terminal, perhaps an
`AnalogValue` snapshot. The readings themselves usually live elsewhere, in a
historian, a Kafka topic or a file. LazyCIM has no code for any of these.
Instead it lets you attach your own functions to lazy collections, so that
reading them feels like any other terminal operation:

```py
for value in repo.query(L.Analogs).AnalogValues.all():  # the graph
    ...
for value in repo.query(L.Analogs).AnalogValues.historic(t0, t1):  # your function
    ...
```

## A model with measurements

The toy model declares the measurement classes but holds no instances, so
create a few Analogs first:

```python
from datetime import UTC, datetime, timedelta

from lazycim import F, L
from lazycim.demo import load_toy

repo = load_toy()
terminal = repo.from_mRID("TERM-1-1")
terminal.Measurements.create(repo.L.Analog, mRID="P-1", name="Line 1 P")
terminal.Measurements.create(repo.L.Analog, mRID="V-1", name="Line 1 V")
repo.commit()

assert repo.query(L.Analogs).count() == 2
# A class query includes subclasses: the Analogs are found as Measurements.
assert len(repo.query(L.Terminals).Measurements.all()) == 2
```

## A historian to read from

A dictionary of readings, keyed by the Analog's `mRID`, stands in for a real
historian here. Its `read` fetches several tags at once, as real ones do:

```python
t0 = datetime(2026, 1, 1, tzinfo=UTC)
minutes = [t0 + timedelta(minutes=i) for i in range(3)]

series = {
    "P-1": [(ts, 100.0 + i) for i, ts in enumerate(minutes)],
    "V-1": [(ts, 400.0 + i) for i, ts in enumerate(minutes)],
}


def read(tags, start, end):
    return [
        (tag, ts, value)
        for tag in tags
        for ts, value in series.get(tag, [])
        if start <= ts < end
    ]
```

## Attaching a method

`repo.extend` attaches functions to every collection whose elements are of the
given class. Each one is called with a context, `ctx`, followed by whatever
arguments the caller passed:

```python
def historic(ctx, start, end):
    by_tag = {analog.mRID: analog for analog in ctx.owners()}
    for tag, ts, value in read(by_tag, start, end):
        yield ctx.new(by_tag[tag], timeStamp=ts, value=value)


repo.extend(L.AnalogValues, historic=historic)
```

It can now be called on a query:

```python
values = list(
    repo.query(L.Analogs).AnalogValues.historic(t0, t0 + timedelta(minutes=2))
)

assert len(values) == 4
assert {v.Analog.mRID for v in values} == {"P-1", "V-1"}
assert type(values[0]).__name__ == "AnalogValue"
```

and on the collection of a single object:

```python
analog = repo.query(L.Analogs).where(F.mRID == "V-1").first()

latest = list(analog.AnalogValues.historic(t0, t0 + timedelta(minutes=3)))[-1]

assert latest.value == 402.0
assert latest.Analog is analog
```

The graph side is untouched. `.all()` still reads only what the graph stores,
and there is no AnalogValue in it:

```python
assert repo.query(L.Analogs).AnalogValues.all() == []
```

## What the function receives

| `ctx.` | What it is |
| --- | --- |
| `owners()` | The objects the collection hangs off (here the Analogs), loaded in one batch on first call. `None` for a query rooted in the class itself, such as `repo.query(L.AnalogValues)`. |
| `target_class` | The class of the collection's elements, `"AnalogValue"`. |
| `target_class_iri` | Its IRI when the repository knows it, else `None`. Two classes in different namespaces can share a `target_class`; this tells them apart. |
| `association` | The association the collection was reached through, `"AnalogValues"`, or `None`. |
| `filters` | Filters placed on the collection itself (see below). |
| `new(owner, **fields)` | A CIM object of `target_class` linked to `owner`. |
| `repo` | The repository. |

Whatever the function returns is handed back unchanged: a list, a generator,
a DataFrame, rows of your own.

`ctx.new` checks its fields against the ontology, as `repo.L.AnalogValue(...)`
does, and sets the link back to the owner (`AnalogValue.Analog`). The object is
**not** part of the repository: it is never cached, tracked or committed.

```python
try:
    repo.extend(L.AnalogValues, bad=lambda ctx: ctx.new(None, colour="red"))
    analog.AnalogValues.bad()
except TypeError as error:
    assert "colour" in str(error)
else:
    raise AssertionError("expected a TypeError")

assert not repo.status().has_changes
```

## Filters

Filters placed *before* the association select the owners, and run in the
graph as usual:

```python
query = repo.query(L.Analogs).where(F.name == "Line 1 P").AnalogValues
values = list(query.historic(t0, t0 + timedelta(minutes=1)))

assert [(v.Analog.mRID, v.value) for v in values] == [("P-1", 100.0)]
```

A filter on the collection *itself* is about the external data, so the graph
cannot evaluate it. It is never dropped silently. Unless the method was
registered with `accepts_filters=True`, the call is refused:

```python
try:
    repo.query(L.Analogs).AnalogValues.where(F.value > 400).historic(t0, t0)
except ValueError as error:
    assert "accepts_filters" in str(error)
else:
    raise AssertionError("expected a ValueError")
```

A method registered with `accepts_filters=True` receives them in
`ctx.filters`, as `F` expressions, and applies them itself: pushed down to the
source, or checked in Python. This one understands `F.value > x` and refuses
anything else:

```python
import operator

from lazycim.expressions import ComparisonExpression

COMPARE = {">": operator.gt, ">=": operator.ge, "<": operator.lt, "<=": operator.le}


def above(ctx, start, end):
    checks = []
    for f in ctx.filters:
        if not (isinstance(f, ComparisonExpression) and f.path.segments == ("value",)):
            raise ValueError(f"unsupported filter: {f}")
        checks.append(lambda v, f=f: COMPARE[f.operator](v, f.value))
    return [v for v in historic(ctx, start, end) if all(c(v.value) for c in checks)]


repo.extend(L.AnalogValues, accepts_filters=True, readings=above)
```

It works on a query and on the collection of a single object alike:

```python
end = t0 + timedelta(minutes=3)

high = repo.query(L.Analogs).AnalogValues.where(F.value > 401).readings(t0, end)
assert [v.value for v in high] == [402.0]

p1 = repo.from_mRID("P-1").AnalogValues.where(F.value >= 101).readings(t0, end)
assert [v.value for v in p1] == [101.0, 102.0]
```

## Class hierarchy

A method registered on a class applies to its subclasses, as the ontology
declares them. When several match, the most specific registration wins.

```python
repo.extend(L.MeasurementValues, describe=lambda ctx: f"{ctx.target_class} values")

assert analog.AnalogValues.describe() == "AnalogValue values"
```

The namespace follows the token you register on. `L.AnalogValues` applies to a
class of that name in any namespace; `L.eu.AnalogValues` applies to the `eu:`
class only (see [Namespaces](namespaces.md)).

## Names that cannot be used

A method cannot take the name of an existing collection method such as `all`,
`first` or `where`, so those keep one meaning everywhere:

```python
try:
    repo.extend(L.AnalogValues, all=historic)
except ValueError as error:
    assert "built-in" in str(error)
else:
    raise AssertionError("expected a ValueError")
```

## Sketches of real sources

These are not run. They show the shape, not a finished client.

A historian that reads a time range for many tags in one request:

```py
def historic(ctx, start, end):
    by_tag = {analog.mRID: analog for analog in ctx.owners()}
    frame = client.read(tags=list(by_tag), start=start, end=end)  # one round trip
    for row in frame.itertuples():
        yield ctx.new(by_tag[row.tag], timeStamp=row.time, value=row.value)


repo.extend(L.AnalogValues, historic=historic)
```

A Kafka topic, where each message carries readings for several Analogs:

```py
def stream(ctx):
    by_tag = {analog.mRID: analog for analog in ctx.owners()}
    consumer.subscribe(["telemetry"])
    for message in consumer:
        yield [
            ctx.new(by_tag[r["tag"]], timeStamp=r["time"], value=r["value"])
            for r in message.value
            if r["tag"] in by_tag
        ]


repo.extend(L.AnalogValues, stream=stream)

for batch in repo.query(L.Analogs).AnalogValues.stream():
    ...
```

## Limits

- **Methods live on collections only**, not on single objects:
  `analog.AnalogValues.historic()`, not `analog.historic()`.
- **A filtered collection needs an owner.** `analog.AnalogValues.where(...)`
  remembers the Analog it came from. A collection with no owner does not, and
  neither does a filtered collection navigated further
  (`analog.AnalogValues.where(...).Analog`), so a method cannot be called on
  either. Pass the filter as an argument to your function instead.
- **Class queries include subclasses.** `repo.query(L.Terminals).Measurements`
  finds the Analogs, though the graph types them `Analog`, not `Measurement`,
  and navigating from an object, `terminal.Measurements`, does the same. A
  method registered on a class applies to its subclasses in the same way.
- **A single forward reference is not a collection.** A graph that stores
  exactly one value on a forward link, such as `Analog.AnalogValues`, gives a
  lazy reference rather than a collection, so it has no methods. CGMES writes
  the link the other way round (`AnalogValue.Analog`), which gives a
  collection.
