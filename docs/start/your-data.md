# Bring your own model

The demo models exist to get you started. This page points LazyCIM at your own
CIM/XML.

## The short version

```py
from lazycim import CIMRepository, InMemoryGraphBackend

CIM = "http://iec.ch/TC57/CIM100#"

backend = InMemoryGraphBackend("mygrid").load(
    "MyGrid_EQ.xml",
    "MyGrid_TP.xml",
    "MyGrid_SSH.xml",
)
backend.load("Equipment-AP-Voc-RDFS2020.rdf")  # the ontology

repo = CIMRepository(backend, default_namespace=CIM)
```

Three things matter, and each has a section below: **load every profile into
one graph**, **load the ontology into that same graph**, and **set the
namespace**.

## Load every profile into one graph

CGMES splits a model across files — EQ, TP, SSH, SV, GL — that refer to each
other by bare fragment: a `Terminal` declared in EQ is referenced as
`#_abc123` from TP. Those fragments resolve against a *base URI*, so every file
has to be parsed under the same one, or the two halves of a resource become two
unrelated resources.

`InMemoryGraphBackend` handles this. Pass all your files to one backend:

```py
backend = InMemoryGraphBackend("mygrid").load(
    "MyGrid_EQ.xml",
    "MyGrid_TP.xml",
    "MyGrid_SSH.xml",
    "MyGrid_SV.xml",
)
```

or equivalently at construction:

```py
backend = InMemoryGraphBackend("mygrid", files=["MyGrid_EQ.xml", "MyGrid_TP.xml"])
```

!!! danger "Do not parse each file into its own graph and merge afterwards"

    That is the one way to get this wrong, and it fails quietly: every query
    still works, terminals simply have no equipment and nothing connects to
    anything. If a model looks oddly disconnected, this is the first thing to
    check.

The base URI defaults to `urn:cim` and is configurable:

```py
backend = InMemoryGraphBackend("mygrid", public_id="urn:mycompany:grid")
```

It only has to be *consistent*, not meaningful.

## Load the ontology into the same graph

LazyCIM has no built-in CIM class list. It reads `rdfs:subClassOf`,
`rdfs:domain` and `rdfs:range` from the graph it is querying, so the RDFS
profiles must go into the same backend as your instance data:

```py
backend.load(*rdfs_profile_paths)
```

For CGMES those are the ENTSO-E application profiles, the same ones the demo
uses. You can see where the demo's copies are:

```python
from lazycim.demo import cgmes_profile_files

paths = cgmes_profile_files()

assert len(paths) == 8
assert all(path.suffix == ".rdf" for path in paths)
```

### Without an ontology

It still works, with less:

| | With RDFS | Without |
| --- | --- | --- |
| Query and filter | Yes | Yes |
| Typed fields | From `rdfs:range` | Inferred from the values seen |
| Predicates in filters | Bound by URI | Matched by string suffix |
| Reverse collections | Declared | Guessed from predicate names |
| `repo.L.X(...)` creation | Yes | **No** |
| Field-name validation on write | Yes | No |

If you only want to read and explore, skip the ontology. If you intend to
create or modify objects, load it.

## Set the namespace

`default_namespace` tells LazyCIM which namespace to resolve `L.ACLineSegment`
against, and which to mint new objects into:

```py
repo = CIMRepository(backend, default_namespace="http://iec.ch/TC57/CIM100#")
```

Use the namespace your model actually uses — CIM16 and CIM17 models will differ.
A namespace not ending in `#` or `/` gets a `#` appended.

Without one, LazyCIM falls back to matching class and predicate names by string
suffix. That works, but it is slower and looser. (When the store's RDFS declares
the class, creation finds its namespace without one. `namespace_mode="explicit"`
reads nothing from the store: it knows only the `namespaces` and
`default_namespace` you pass, so no `eu:` or `nc:` namespace is discovered, and
creating an object without a `default_namespace` raises a `ValueError`.)

### Models that mix namespaces

`default_namespace` is the namespace short names fall back to, not the only one
LazyCIM knows. CGMES 3.0 adds `eu:` to `cim:`, and the Network Codes add `nc:`
and a second CIM namespace; LazyCIM reads those from the store's RDFS and
prefix bindings, so a field of another namespace reads and writes by its short
name, and `L.eu.BoundaryPoints` or `repo.query("eu:BoundaryPoint")` names one
explicitly. Pass `namespaces={"cim": ..., "eu": ...}` to name them yourself,
which is worth doing when a store holds several versions of CIM, since the
prefixes a store binds can depend on load order.

→ [Namespaces](../guide/namespaces.md)

## Formats other than CIM/XML

The format is inferred from the file suffix, so Turtle, N-Triples and JSON-LD
work without saying anything:

```py
backend = InMemoryGraphBackend("mygrid").load("grid.ttl", "ontology.ttl")
```

Force it when the suffix is unhelpful:

```py
backend.load("grid.dat", format="xml")
```

!!! tip "Turtle carries datatypes; CIM/XML does not"

    CIM/XML writes every value as untyped text, so LazyCIM casts explicitly
    when you compare against a number. Nothing you need to do — but it is why a
    Turtle export of the same model may behave subtly differently at the edges.

## From the environment

Useful for scripts and CI, where the paths differ per machine:

```python
from lazycim import InMemoryGraphBackend

InMemoryGraphBackend.show_config("mygrid")
```

```py
import os

os.environ["MYGRID_FILES"] = "MyGrid_EQ.xml,MyGrid_TP.xml"
backend = InMemoryGraphBackend.from_env("mygrid")
```

## A remote store instead

If your model already lives in a triple store, point at it rather than loading
files:

```py
from lazycim import GraphDBBackend

backend = GraphDBBackend("http://localhost:7200/repositories/cim")
```

Everything else is identical. See [Backends](../guide/backends.md).

## Check it loaded

```python
from lazycim import F, L
from lazycim.demo import load_nordic44

repo = load_nordic44()

# Something came back at all.
assert repo.query(L.ACLineSegments).count() > 0

# The ontology is present: fields are typed, not just discovered.
line = repo.query(L.ACLineSegments).first()
assert "mRID" in type(line).model_fields

# The profiles were merged: a Terminal resolves to its equipment.
assert line.Terminals[0].ConductingEquipment == line
```

That third check is the one that catches a base-URI mistake. If
`ConductingEquipment` is `None` on a model that should have it, your profiles
were parsed separately.

→ [Troubleshooting](../guide/troubleshooting.md)
