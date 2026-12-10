# The write path

How an assignment becomes triples in a store.

## The sequence

```mermaid
sequenceDiagram
    autonumber
    participant U as Your code
    participant O as DynamicCIMObject
    participant R as CIMRepository
    participant B as Backend

    U->>O: line.name = "NEW"
    O->>O: reject fields the ontology<br/>does not declare
    O->>R: _record_modification(old, new)
    Note right of R: _modified[uri][field] = (old, new)

    U->>R: repo.L.Analog(name=...)
    R->>R: validate field names<br/>mint urn:uuid:<mRID>
    Note right of R: _created[uri] = obj

    U->>O: obj.delete()
    O->>R: _deleted[uri] = obj

    U->>R: commit()
    R->>R: collect operations, in order
    R->>R: coalesce contiguous runs

    R->>B: add_triples(created)
    R->>B: remove_triples(old values)
    R->>B: add_triples(new values)
    R->>B: remove_triples(deleted)
    Note right of B: ~4 calls for a mixed commit
```

## Tracking

Three dicts on the repository:

```text
_created:  uri -> object
_modified: uri -> field -> (old, new)
_deleted:  uri -> object
```

`DynamicCIMObject.__setattr__` is the hook. It rejects fields outside the
ontology, then records the change. Two details make the record correct rather
than merely present:

**Created objects are skipped.** Their fields are written wholesale at commit,
so recording individual modifications would duplicate the work.

**Changes coalesce.** The *original* value is preserved across repeated edits,
and setting a field back to it **deletes the entry**:

```python
from lazycim import L
from lazycim.demo import load_toy

repo = load_toy()
line = repo.query(L.ACLineSegments).first()
original = line.name

line.name = "A"
line.name = "B"
line.name = original

assert repo.status().has_changes is False
```

A field edited five times commits as one write.

The key is the field's short name, or the predicate IRI when the edit came
through a qualified key (`line["eu:IdentifiedObject.shortName"] = ...`). Both
can exist for one predicate; the commit keeps one addition for each
`(subject, predicate)`, the last edit's, and a rollback restores the latest
edit first so a field edited both ways ends at its original value.

## Which predicate, which term

An edit is a removal of what the store holds and an addition of the new value.
Both are decided from what was *read*, not from the Python value:

- **The predicate.** A field's own predicate: the one the object already states
  for it if it states one (an alias of the declared predicate counts), else the
  one the ontology declares. A new value in a namespace that is an alias uses
  the ontology's namespace; stored data is never rewritten. A short name that
  two namespaces declare on the class is settled by the name rule (the first
  namespace of `search_order` that declares it, else the default namespace's,
  else an error) unless the object holds one of them. A qualified key names it.
- **The removal.** The exact RDF term that was read — `"0.05"` plain or
  `"0.05"^^xsd:double` — kept on the object (`_terms`) when it was
  materialised. Removing the Python value's own spelling would leave a typed
  literal behind and the store with two values. With no term to go by (an
  object not read from the store) it falls back to the value's spellings.
- **The addition.** A stored reference stays a reference and a stored literal
  keeps its datatype and language. With nothing stored, an XSD range types the
  value, a `cims:dataType` attribute is written plain (CIM/XML has no
  datatypes), and a string with a URI scheme becomes an IRI only when the field
  is not an attribute: a URL in a description is text.

## Creating

`repo.L.VoltageLevel(name=..., Substation=sub)` goes through `_create_object`:

1. Resolve the class IRI. A namespace you name wins (`repo.L.eu.X(...)`, an IRI
   or a registered prefix). Otherwise the name is settled among the namespaces
   whose ontology declares a class of that name, `default_namespace` being the
   pick where it is one of them unless `search_order` names another first. No
   class and no default is a `ValueError` — there is nowhere to mint a URI.
2. Validate every field name against the ontology schema of that class.
3. Build the class from **ontology fields only**, never discovered ones.
4. Generate an `mRID` (a uuid4) unless given, and derive the URI as
   `urn:uuid:<mRID>`.
5. Remember the class IRI as the object's `rdf:type`, so commit types it in the
   namespace it was created in, whatever the default is.
6. Register in `_created` and in the object cache, under both keys.

## Relating

`collection.add(obj)` has to work out which field on the *child* points back at
the owner. `_resolve_child_predicate` scans the child's ontology schema for a
predicate whose `rdfs:range` matches the owner's class — accepting an
**ancestor** range, because real CGMES declares `Measurement.Terminal` over
`ACDCTerminal` rather than `Terminal`.

If the candidate set is not exactly one, it raises rather than guessing.

The link is then recorded as a modification **of the child**, which matches how
RDF stores it.

## Commit

An ordered, coalesced flush, atomic only where the backend makes it so (see below):

```text
created additions
modification removals   (old values)
modification additions  (new values)
deletion removals
```

Order is **preserved rather than grouped by kind**, because a removal can match
a triple added earlier in the same commit. Running every addition first would
change what a commit means.

Removals are hoisted ahead of additions only *within* the modification phase,
where a removal targets `(uri, predicate, old value)` and each `(uri,
predicate)` is modified at most once — so it cannot match another field's
addition.

Contiguous runs of the same kind are then coalesced. A backend with `apply`
takes every run at once and sends them as one SPARQL update, the operations
joined by `;`: one round trip per commit, which the store applies as one
transaction. Any other backend gets one call per run.

### Capability probing

Backends are duck-typed, so the repository asks rather than assumes:

```py
whole = getattr(backend, "apply", None)
batch = getattr(backend, "add_triples", None)
```

`apply` present, and the commit is one call. Else `add_triples` present, and
each run is one call. Neither, and the single-triple method is looped.
Third-party backends do not inherit the Protocol, so `isinstance` would be
wrong here.

### Named graphs

With a [graph layout](../guide/named-graphs.md), each operation becomes a quad
before it is sent: `_placed` gives it the graph it applies to.

- A removal goes to the graph(s) its old term was read from. Every loaded
  value's `Term` records its graph, from the `GRAPH ?g` of the value fetch.
- An addition goes where the field's current value is held, else to the graph
  of the profile that owns the predicate (`ProfileIndex`, then CGMES order),
  else to the layout's `unowned` graph, else `UnownedPredicateError`, raised
  before anything is sent.
- A new object's `rdf:type` is added in every graph that receives one of its
  values.
- A deletion's wildcard patterns carry the tuple of model graphs and become
  `DELETE { GRAPH ?g { … } } WHERE { VALUES ?g { … } GRAPH ?g { … } }`.

Only `apply` takes quads; a layout on a backend without it raises `TypeError`.
The update names each graph with `GRAPH <g>`, never `WITH`, so the same text
works whether or not the store unions its graphs into the default one. Schema
graphs are never a target: `GraphLayout` refuses one that is also a write
target.

### Deletion cascades

A delete emits two wildcard patterns — `(uri, *, *)` and `(*, *, uri)` — so
nothing is left pointing at a resource that no longer exists.

### A trap worth knowing

Writing a created object skips `LazyList` values explicitly. Because an unset
capitalised field reads as an empty `LazyList` rather than `None` (see
[Laziness](laziness.md#3-empty-collections-that-do-not-exist-yet)), a naive
"write every non-None field" once serialised `"<LazyList count=0>"` into the
graph as a literal — including where the value had to be an IRI.

## Rollback

```python
repo = load_toy()
line = repo.query(L.ACLineSegments).first()
original = line.name

line.name = "MISTAKE"
repo.rollback()

assert line.name == original
```

Field values are restored **untracked** — the repository reference is
temporarily cleared so the restoration does not itself record a change — and
created objects are evicted from the cache.

## What it is not

!!! warning "There is no atomicity"

    `commit()` is a batched flush. On a backend without `apply`, if a call
    fails partway, some triples are written and some are not, and
    `_created`/`_modified`/`_deleted` are cleared regardless. There is no
    backend-side rollback. A backend with `apply` sends the commit as one update,
    which the store applies as one transaction, but the repository adds nothing
    to that.

    For transactions across commits, drive them at the store.

## Cost

| Operation | Backend calls |
| --- | --- |
| any commit, backend with `apply` (`GraphDBBackend`, `FusekiBackend` and `OxigraphServerBackend` over HTTP, `OxigraphBackend` embedded) | 1 request |
| 100 created objects, without `apply` | ~2 |
| a mixed commit, without `apply` | ~4 |

Accumulate and commit once; committing in a loop is the write-side N+1.

→ [Transactions](../guide/transactions.md) · [Writing a backend](backend-protocol.md)
