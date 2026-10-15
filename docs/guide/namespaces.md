# Namespaces

Most models live in one namespace, and for those nothing on this page is
needed: set `default_namespace` and use short names, as everywhere else in this
guide.

A model that mixes namespaces is different. CGMES 3.0 adds its European
extension (`eu:`) to the CIM100 classes (`cim:`); the Network Codes add `nc:`
and a second CIM namespace (`cu:`) that declares many of the same class names
as `cim:`. LazyCIM names a class or a field by its short name, so on such a model
a short name can mean more than one thing. This page says when LazyCIM chooses
for you, how you tell it which one you mean, and what you can leave alone.

```python
import warnings

from lazycim import F, L
from lazycim.demo import load_nordic44
from lazycim.namespaces import NamespaceWarning

CIM = "http://iec.ch/TC57/CIM100#"
EU = "http://iec.ch/TC57/CIM100-European#"
```

## What the repository knows

`repo.namespaces` lists the namespaces the repository works in, where each came
from, and the default one:

```python
repo = load_nordic44()

assert repo.namespaces["cim"].uri == CIM
assert repo.namespaces["cim"].is_ontology
assert EU in repo.namespaces.prefixes.values()
```

Printed, it is a table of prefix, IRI and sources:

```text
cim  http://iec.ch/TC57/CIM100#            [default, ontology, backend]
eu   http://iec.ch/TC57/CIM100-European#   [ontology, backend]
alias: http://iec.ch/TC57/CIM100-EuropeanExtension/1/0# -> http://iec.ch/TC57/CIM100-European#
```

Nothing is queried until something needs it. The first query that needs the
namespaces reads them from the store once: one query for the RDFS and the
prefixes it binds, and later, for the aliases below, one query that checks a
few names. None of these reads more than the vocabulary, whatever the size of
the data. See [What it costs](#what-it-costs).

## Where namespaces come from

`namespace_mode` says where the repository takes them from:

| Mode | Knows | Use it when |
| --- | --- | --- |
| `"auto"` (default) | what you name with `namespaces=` and `default_namespace`, plus what the store's RDFS declares and its backend binds. A prefix you name wins a clash. | almost always |
| `"explicit"` | only `namespaces=` and `default_namespace`. Nothing is read from the store, and nothing is looked for. | you want exactly the behaviour from before namespaces were tracked, or no discovery queries |

With nothing named, `"auto"` knows only what the store declares. `"explicit"`
reads nothing from the store, so no `eu:` or `nc:` namespace is discovered: a
namespace you want to write as `eu:` has to be in `namespaces=`.

```python
explicit = load_nordic44(namespace_mode="explicit", namespaces={"eu": EU})

assert set(explicit.namespaces.prefixes) == {"cim", "eu"}
assert explicit.namespaces.aliases == ()
assert explicit.query(L.ACLineSegments).count() == 68
```

Prefixes are only labels for the IRIs behind them; see
[Prefixes are labels](#prefixes-are-labels) for why that matters.

## Fields of another namespace need no prefix

A line is a `cim:ACLineSegment`, but `shortName` is declared in `eu:`. If no
other namespace declares a `shortName` for that class there is nothing to
choose, so it reads, writes and filters by its short name, with no prefix and
no warning:

```python
repo = load_nordic44()
line = repo.query(L.ACLineSegments).first()

line.shortName = "NORTH-1"
repo.commit()

assert line.shortName == "NORTH-1"
assert repo.query(L.ACLineSegments).where(F.shortName == "NORTH-1").count() == 1
```

The value was written with the predicate of the namespace that declares the
field, `eu:IdentifiedObject.shortName`. Nothing hides where a value comes from:
`debug_object` marks every field whose namespace differs from its class's.

```python
import contextlib
import io

from lazycim import debug_object

shown = io.StringIO()
with contextlib.redirect_stdout(shown):
    debug_object(line)

assert any(row.startswith("shortName  [eu]") for row in shown.getvalue().splitlines())
```

## When a short name is ambiguous

A choice is needed only when two namespaces declare the same short name for the
same class: `cim:Equipment` and `cu:Equipment`, or a `shortName` declared in
both `cim:` and `eu:`. One rule settles it, in order:

1. the first namespace in `search_order` that declares the name;
2. else the `default_namespace` one;
3. else it is an `AmbiguousNameError`, which spells the qualified names that
   settle it.

`search_order` is a list of prefixes (or IRIs), most preferred first. The rule
depends only on what you configured and what the vocabulary declares, so every
repository over the same store resolves a name the same way, and it never
warns. Qualified names (below) never go through it: they are the way to settle
it yourself.

Svedala is the model for this. Its RDFS declares every class in both CIM100 and
the CIM18 namespace, and its default namespace is CIM100:

```python
from lazycim import AmbiguousNameError
from lazycim.demo import load_svedala

CIM18 = "https://cim.ucaiug.io/ns#"

svedala = load_svedala()
with warnings.catch_warnings():
    warnings.simplefilter("error")
    count = svedala.query(L.Equipments).count()

assert count == svedala.query("cim:Equipment").count()
```

A `search_order` puts another namespace first:

```python
ordered = load_svedala(
    namespaces={"cim": CIM, "cim18": CIM18}, search_order=["cim18", "cim"]
)

assert ordered.query(L.Equipments).count() == ordered.query("cim18:Equipment").count()
```

Every entry must be a prefix or a namespace IRI that the repository knows. In
`"explicit"` mode, where the namespaces are all known up front, an unknown entry
is a `ValueError`. In `"auto"` mode the store's namespaces are not known until
the first query, so an unknown entry is ignored and a `NamespaceWarning` says so:

```python
try:
    load_nordic44(namespace_mode="explicit", namespaces={"eu": EU}, search_order=["zz"])
except ValueError as error:
    assert "search_order" in str(error)
else:
    raise AssertionError("expected a ValueError")

with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always")
    load_nordic44(search_order=["zz"]).query(L.ACLineSegments).count()

assert any(
    issubclass(w.category, NamespaceWarning) and "search_order" in str(w.message)
    for w in caught
)
```

With neither a `search_order` nor a default namespace that declares the name,
there is nothing to go by, and the error says how to write it:

```python
from lazycim import CIMRepository

nameless = CIMRepository(svedala.db)

try:
    nameless.L.Equipment(name="E")
except AmbiguousNameError as error:
    assert "Write the qualified name" in str(error)
else:
    raise AssertionError("expected an AmbiguousNameError")
```

## Qualified names

A qualified name states its namespace, so it is never ambiguous. Every place a
short name is accepted takes a prefixed form too:

| What | Short | Qualified |
| --- | --- | --- |
| a query | `L.ACLineSegments` | `L.cim.ACLineSegments`, `repo.query("cim:ACLineSegment")`, `repo.query(CIM + "ACLineSegment")` |
| creating | `repo.L.BoundaryPoint(...)` | `repo.L.eu.BoundaryPoint(...)` |
| a field on an object | `line.shortName` | `line["eu:IdentifiedObject.shortName"]` |
| a filter | `F.shortName` | `F.eu.shortName`, `F["eu:IdentifiedObject.shortName"]` |

```python
repo = load_nordic44()

assert repo.query(L.cim.ACLineSegments).count() == 68
assert repo.query("cim:ACLineSegment").count() == 68
assert repo.query(CIM + "ACLineSegment").count() == 68

point = repo.L.eu.BoundaryPoint(name="BP-1")
repo.commit()

assert repo.query("eu:BoundaryPoint").count() == 1
assert repo.query(L.eu.BoundaryPoints).count() == 1

line = repo.query(L.ACLineSegments).first()
line["eu:IdentifiedObject.shortName"] = "NORTH-2"
assert line.shortName == "NORTH-2"

repo.commit()
assert repo.query(L.ACLineSegments).where(F.eu.shortName == "NORTH-2").count() == 1

# A prefix nothing has: F.zz.shortName is read as a field path and matches nothing.
assert repo.query(L.ACLineSegments).where(F.zz.shortName == "x").count() == 0
```

`F.eu.shortName` reads as "the field `shortName` in the namespace `eu`", and
the `eu` there is a prefix only when it is a registered one. A field that is
itself called `eu` wins, and a `NamespaceWarning` says the prefix was not used
(write `eu:shortName` to use the namespace). A bare class name given to
`repo.query` is still a `TypeError`, as it names no namespace.

`NamespaceWarning` is the base class of every warning on this page, the alias
warning included (`NamespaceAliasWarning`). Filter on it to silence or escalate
them all: `warnings.simplefilter("error", NamespaceWarning)`.

The dotted form `F.eu.shortName` does not check the prefix, so `F.zz.shortName`
raises nothing: it is read as a path through a field called `zz`, and matches
nothing. The explicit forms do check. A prefix that no namespace has is a
`KeyError` that lists the ones it knows, for `F["zz:IdentifiedObject.shortName"]`
in a query, `L.zz.Xs` and `repo.query("zz:X")` alike:

```python
for use in (
    lambda: (
        repo.query(L.ACLineSegments)
        .where(F["zz:IdentifiedObject.shortName"] == "x")
        .count()
    ),
    lambda: repo.query(L.zz.ACLineSegments).count(),
    lambda: repo.query("zz:ACLineSegment"),
):
    try:
        use()
    except KeyError as error:
        assert "zz" in str(error)
    else:
        raise AssertionError("expected a KeyError")
```

## Aliases

Nordic44's data states the European extension as
`http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#`, while the RDFS declares it
as `http://iec.ch/TC57/CIM100-European#`. They are the same namespace under two
IRIs, and without help no predicate of the data would ever match the
ontology's. LazyCIM finds this out for itself, and says so:

```python
repo = load_nordic44()

with warnings.catch_warnings(record=True) as caught:
    warnings.simplefilter("always")
    [alias] = repo.namespaces.aliases

assert alias.data_uri == "http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#"
assert alias.canonical_uri == EU
assert (alias.matched, alias.total) == (6, 32)
assert alias.applied
assert len(caught) == 1  # a NamespaceAliasWarning, once per repository
```

How it finds out: the data's files and the RDFS both call their namespace
`eu`, and a store binds one prefix to one IRI only, so it binds the second as
`eu1`. A namespace the store binds beside an ontology namespace of the same
prefix is a candidate, and one query asks which of the names *only* that
ontology namespace declares are stated under the candidate's IRI; here 6 of its
32 are. At least three make an alias. That query looks each name up by itself,
so it costs what the vocabulary is, never what the data is. Two namespaces the
ontology itself declares (CIM100 and the CIM18 namespace) are never merged.

A store that binds no prefixes, such as a SPARQL server, gives nothing to pair.
Name the alias yourself there; it is used as given, with nothing looked for:

```python
named = load_nordic44(
    namespace_aliases={"http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#": EU}
)

[alias] = named.namespaces.aliases
assert alias.canonical_uri == EU
```

`namespace_aliases` takes:

| `namespace_aliases` | |
| --- | --- |
| `"apply"` (default) | looks as above, treats each pair as one namespace, and emits a `NamespaceAliasWarning` naming both IRIs, the evidence, and the mapping that says it outright |
| `{data IRI: ontology IRI}` | treats those pairs as one; looks for nothing and says nothing |
| `"off"` | does not look; no query, no warning |

Once applied:

- **Reads and filters match both IRIs.** A filter on `eu:OperationalLimitType.kind`
  finds the data stated under the data's IRI, and an object typed in the data's
  namespace is found by the class of the ontology's, with that class's fields.
- **Writes keep what is stored.** Editing a value that exists keeps the
  predicate it was stated with; a new value, or a new object, uses the ontology's
  namespace. Stored data is never rewritten.

```python
repo = load_nordic44()
limits = repo.query(L.OperationalLimitTypes).where(
    F["eu:OperationalLimitType.kind"].has()
)
assert limits.count() == 13

without = load_nordic44(namespace_aliases="off", namespaces={"eu": EU})
unmatched = without.query(L.OperationalLimitTypes).where(
    F["eu:OperationalLimitType.kind"].has()
)
assert unmatched.count() == 0
```

!!! note "The prefix follows the alias"

    A store numbers a prefix that two files bind to different IRIs: the data's
    `eu` and the RDFS's `eu1`. Once the alias is known the ontology's namespace
    takes the plain `eu`, which is what the data's files call it, and the
    data's prefix is accepted for it too. Looking at `repo.namespaces` (its
    printout, or `.aliases`) is what looks for the alias; asking only for
    `repo.namespaces.prefixes` does not, so it can still show `eu1` until
    something has.

## Prefixes are labels

A prefix is a name a file gave a namespace, not part of its identity, and a
store holding several versions of CIM can bind the same prefix to different
IRIs depending on which file was loaded first. Svedala's RDFS declares the CIM18
namespace, which is a different IRI from CIM100 but is bound as `cim1`, because
`cim` was taken by the file loaded first. Load the files in another order and
the labels can swap.

For a store like that, name the namespaces yourself, so the labels in your code
do not depend on load order. A prefix you name always wins a clash:

```python
svedala = load_svedala(namespaces={"cim": CIM, "cim18": CIM18})

assert svedala.namespaces["cim18"].uri == CIM18
assert svedala.query("cim18:Equipment").count() == 1
```

Recommendation: for anything that mixes versions of CIM, or that you keep in
scripts for a long time, pass `namespaces=` with every prefix your code uses.
For a model in one namespace, or in CGMES 3.0 with `eu:`, the discovered ones
are stable enough.

## Queries include subclasses

A class stands for itself and everything beneath it:

```python
from lazycim.demo import load_toy

toy = load_toy()

# ACLineSegment is a ConductingEquipment is an Equipment.
assert toy.query(L.ACLineSegments).count() == 3
assert toy.query(L.ConductingEquipments).count() == 3
assert toy.query(L.Equipments).count() == 3
```

`ConductingEquipment` is abstract, so no resource is typed with it, and a query
for it used to find nothing. The same goes for the collections a query steps
through: the terminals of a `ConductingEquipment` query are those of its lines.

```python
assert toy.query(L.ConductingEquipments).Terminals.count() == 6
```

The class hierarchy is read once per repository, from one query over the RDFS
`subClassOf` triples, and then served from memory. A store whose reasoner has
materialised the ancestor types (so a line is also typed `Equipment`) counts
each resource once. An object typed in an aliased data namespace is found as
well, through the class of the ontology's.

To ask for the exact `rdf:type` the data states, as before, pass
`polymorphic=False`:

```python
assert toy.query(L.ConductingEquipments, polymorphic=False).count() == 0
assert toy.query(L.ACLineSegments, polymorphic=False).count() == 3
```

The flag applies to the whole query, including every collection hop in it.

## What it costs

A repository that mixes namespaces pays a few one-off reads, each the first
time something needs it, and none of them reads more than the vocabulary:

1. the store's namespaces, from the RDFS and the backend's prefix bindings;
2. the whole schema in one read: every class's ancestors (for subclasses) and
   every property's domain and range, so no class costs a query of its own;
3. the predicate catalog, from each property's `rdfs:domain`, which the
   compiler binds fields from when something filters;
4. for aliases, one query that checks the names of a candidate namespace.

After that a `count()` is one query again, and the reads cost the same on a
store of any size: no query the repository makes on its own walks every triple.
`namespace_mode="explicit"` skips the first, and a named or `"off"`
`namespace_aliases` the last. A store with no RDFS at all is the exception: its
catalog can only be read from the data. See [Performance](performance.md).

→ [Querying](querying.md) · [Filtering with F](filtering.md) ·
[Creating and editing](writing.md) · [Troubleshooting](troubleshooting.md)
