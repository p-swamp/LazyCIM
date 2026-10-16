# Troubleshooting

The failures that actually happen, and what they mean.

```python
from lazycim import F, L, debug_object
from lazycim.demo import load_toy

repo = load_toy()
```

## Inspecting an object

`debug_object()` prints every field, whether it is loaded or still a proxy, and
where its definition came from:

```python
line = repo.query(L.ACLineSegments).first()

debug_object(line)
```

Each field is marked `LOADED`, `LAZY` or `LAZY_LIST`, and `ONTOLOGY`,
`DISCOVERED` or `TRAVERSAL`. **`DISCOVERED` is the interesting one**: it means
the field appears in your data but is not declared in the ontology you loaded —
usually a missing RDFS profile, sometimes a genuinely non-standard extension.

## Relationships are all `None` or empty

Almost always a **base URI** problem: the profile files were parsed separately,
so a `Terminal` declared in EQ and referenced from TP became two unrelated
resources.

```python
line = repo.query(L.ACLineSegments).first()

assert line.Terminals[0].ConductingEquipment == line
```

If that fails on your own model, load every profile through one backend:

```py
backend = InMemoryGraphBackend("mygrid").load("EQ.xml", "TP.xml", "SSH.xml")
```

rather than parsing each into its own graph and merging. See
[Bring your own model](../start/your-data.md#load-every-profile-into-one-graph).

## Every object in a file became one object

A query returns one object where there should be hundreds, or objects carry
each other's attributes. If the file was parsed by kgraphpy directly — its
`load_cimxml_graph()`, or `format="cimxml"` in rdflib — look at the file's
**path**: if it contains a UUID, kgraphpy took that UUID for every identifier in
the file.

`KGraphPyBackend` is not affected: it parses under a fixed base URI, so where
the file lives makes no difference. When calling kgraphpy yourself, keep UUIDs
out of the paths, or parse with an explicit base:

```py
graph.parse(
    data=path.read_bytes(), format="cimxml", publicID="http://example.org/model"
)
```

## A field I expect is `None`

CGMES models are partial by design. Check, in order:

1. **Is the profile loaded?** `normallyInService` lives in SSH,
   `Terminal.ConnectivityNode` in TP. No profile, no field. See
   [CGMES profiles](profiles.md).
2. **Does the data state it?** A filter matches only what is written down —
   one Nordic44 line has no `normallyInService` value at all.
3. **Is the ontology loaded?** Without RDFS the field may exist but be
   untyped.

## `has no ontology field`

```python
try:
    repo.L.VoltageLevel(nmae="typo")
except TypeError as error:
    assert "ontology field" in str(error)
else:
    raise AssertionError("expected a TypeError")
```

Either a typo, or the class's profile is not loaded. `Analog` needs the
Operation profile; without it the class has no fields at all.

The same message from an assignment means the same thing:

```python
line = repo.query(L.ACLineSegments).first()

try:
    line.nmae = "typo"
except AttributeError as error:
    assert "ontology field" in str(error)
else:
    raise AssertionError("expected an AttributeError")
```

## `repo.L` is unavailable

Creating objects needs the ontology in the graph, and a namespace to put the
object in: the one you name (`repo.L.eu.BoundaryPoint(...)`), else the one the
ontology declares the class in, with `default_namespace` settling it where
several do. In `namespace_mode="explicit"` the namespace has to be the
`default_namespace` or named, and without one the error says so. Without RDFS
there is nothing to validate against.

## `AmbiguousNameError`

A short name such as `Equipment` is declared in more than one namespace, and
nothing says which one you mean: no namespace in `search_order` declares it, and
neither does the `default_namespace`. The message names the qualified forms
that settle it:

```py
repo.query("cim:Equipment")
repo.query(L.cim.Equipments)
```

To choose once for the whole repository, set a `default_namespace` that
declares it, or pass `search_order=["cim"]`. See
[Namespaces](namespaces.md#when-a-short-name-is-ambiguous).

## `NamespaceAliasWarning`

The data states a namespace under another IRI than the ontology declares it
in (Nordic44's `eu:` under `CIM100-EuropeanExtension/1/0#`), and LazyCIM has
treated them as one. It is shown once per repository, naming both IRIs, how
many names matched, and the `namespace_aliases={...}` mapping that says it
outright, which looks for nothing and warns about nothing. `"off"` does not
look. Stored data is never rewritten by it. See [Aliases](namespaces.md#aliases).

A store that binds no prefixes (a SPARQL server) cannot show an alias this way;
name it with `namespace_aliases={data IRI: ontology IRI}`.

## `Unknown namespace prefix 'eu'`

A prefix in `"eu:..."`, `L.eu.X` or `F["eu:X.y"]` is not one the repository
knows. The error lists the ones it does. `F.eu.y` is different: it does not
check the prefix, and reads an unknown one as a field called `eu`, which
matches nothing and raises nothing. Prefixes are labels the store's files bound,
so the same namespace can be `eu1` when two files bind `eu` differently; name it
yourself with `namespaces={"eu": "http://iec.ch/TC57/CIM100-European#"}`. See
[Prefixes are labels](namespaces.md#prefixes-are-labels).

## A query for a general class returns more than I expected

A class stands for its subclasses, so `L.Equipments` counts lines too, and
`L.ConductingEquipments` (abstract, with no instance of its own) finds them all.
For the exact `rdf:type` the data states, pass `polymorphic=False`. See
[Queries include subclasses](namespaces.md#queries-include-subclasses).

## A filter returns everything, or nothing

If a **numeric** comparison looks wrong, check you are on a current version —
comparisons against untyped CIM/XML literals were fixed by casting explicitly.

```python
line = repo.query(L.ACLineSegments).first()

assert repo.query(L.ACLineSegments).where(F.length > 1000).count() == 0
assert repo.query(L.ACLineSegments).where(F.length > 100).count() == 1
```

If a **string** comparison returns nothing, remember they are case-sensitive,
and that CIM names are often padded — Nordic44's connectivity node names carry
trailing spaces. Prefer `.contains()` to `==` for names.

## `and`/`or` raises a `TypeError`

```python
try:
    bool(F.name.contains("NORTH"))
except TypeError as error:
    assert "truth value" in str(error)
else:
    raise AssertionError("expected a TypeError")
```

Use `&`, `|` and `~`, with parentheses around comparisons:
`F.a.contains("x") & (F.b > 1)`. The error is deliberate — Python cannot
overload `and`, so allowing it would silently drop half your filter.

## Indices rejected in `.where()`

```python
try:
    repo.query(L.ACLineSegments).where(F.Terminals[0].sequenceNumber == 1)
except ValueError:
    pass
else:
    raise AssertionError("expected a ValueError")
```

RDF collections are unordered, so the database cannot filter on "the first".
Use `F.Terminals.any(...)`. Indices *are* allowed in DataFrame projections.

## A commit did not show up

Two different things:

**In the store but not on your object.** What you already hold does not
re-query itself. The targeted fix is to reload just what you hold:
`repo.refresh(obj)` for some objects, `repo.refresh_all()` for everything
loaded, or `repo.refresh_if_changed(token)` to do it only when the store has
changed. See [Live data and cache expiry](caching.md#refreshing-and-expiring-by-hand).
`repo.invalidate_caches(instances=True)` is the blunt one: it drops every
loaded object, and the ontology caches too unless you pass `ontology=False`,
so the next read re-discovers the schema. See
[Creating and editing](writing.md#a-committed-change-is-not-reloaded).

**Not in the store.** `commit()` raised, and the pending state was kept. On a
backend with `apply()` (GraphDB, Oxigraph) a commit is one SPARQL update that
the store applies as a transaction, so nothing was written. On a backend
without it (in-memory, KGraphPy) a commit is written triple by triple, so some
triples may have been. See
[Transactions](transactions.md#what-this-is-not). Check the backend's own
errors.

## Data does not change, though the store did

With no [cache policy](caching.md), nothing expires: a loaded field is read
once and kept, so a value another writer changed is not noticed. Give the
repository a policy (`CachePolicy({L.ACLineSegment.r: 10})`), or
`refresh()` what you hold.

## `ObjectDeletedError`

```text
http://example.org/model#LINE-1 was deleted from the store
```

A refetch found nothing left of the object, so it was evicted from the cache,
and you read a field of the copy you still hold. Its `uri` and `repr` still
work. It is a `LookupError`, not an `AttributeError`, so `getattr(obj, name,
default)` does not hide it. See
[Objects deleted in the store](caching.md#objects-deleted-in-the-store).

```python
from lazycim import ObjectDeletedError

assert issubclass(ObjectDeletedError, LookupError)
assert not issubclass(ObjectDeletedError, AttributeError)
```

## `NamedGraphWarning`

```text
This store keeps data in named graphs (such as <graph>), but this repository has
no graph layout, so its changes go to the default graph and an edited value
stays where it was. Pass graphs='discover' or a layout to CIMRepository to read
and write the named graphs.
```

Shown once, on the first commit of a repository that has no graph layout to a
store that holds named graphs. Do as it says. See
[Named graphs](named-graphs.md#writing-without-a-layout).

## The cache policy has profile rules, but the store holds no vocabulary named graphs

```text
The cache policy has profile rules, but the store holds no vocabulary named
graphs, so no field matches them. Load each CGMES vocabulary into its own named
graph, or pass profile_index=ProfileIndex.from_files(...).
```

A `UserWarning` from a policy with rules such as `{"SV": 1}`. Profile rules
need to know which profile declares each field, and the store merged its
vocabularies into one graph, so none matches and nothing expires. Pass an index
built from the vocabulary files, as in
[CGMES profiles](profiles.md#freshness-per-profile).

## `SimExportError`

```text
2 problems building the tops model:
  <mRID>: has no r, x or bch
  <mRID>: joins a bus to itself
```

The graph holds something the simulator model cannot represent, such as a line
with no `r`, `x` or `bch`, or a transformer with more than two windings. It is a `ValueError`; `error.problems` lists each
mRID with the reason. The message starts with "1 problem" when there is one.
`refresh()` raises it too, and leaves the model as it was. See
[Simulator models](simulation.md).

## `call build() before refresh()`

A `RuntimeError` from `Exporter.refresh()` on an exporter that has not built a
model yet. Call `build()` first.

## `CorpusUnavailable`

The demo data is not cached and could not be downloaded:

```python
from lazycim.demo import CorpusUnavailable

assert issubclass(CorpusUnavailable, RuntimeError)
```

Run `python -m lazycim.demo` once while online, or set `LAZYCIM_DATA_DIR` to a
cache you already have. `load_toy()` never needs the network.

## Slower than expected

Check the query count rather than the clock:

```python
with repo.measure() as work:
    repo.query(L.ACLineSegments).all()

print(work)
```

A count that grows with the number of objects means something is loading one at
a time — usually a Python-side loop that should be a `.where()`. See
[Performance](performance.md).

## Turning on logging

LazyCIM logs through [loguru](https://loguru.readthedocs.io/). Raise the level
to see the queries it builds:

```py
import sys

from loguru import logger

logger.remove()
logger.add(sys.stderr, level="INFO")
```

`TRACE` shows every SPARQL query sent, labelled with what it is for, and every
object and model built from the answers. It is verbose but definitive when a
filter is not doing what you meant.
