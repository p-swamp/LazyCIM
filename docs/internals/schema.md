# Schema discovery

How `ACLineSegment` becomes a Python class with typed fields, without anyone
having written that class.

This is the mechanism the rest of the library rests on. The ontology half of it
lives in `Ontology` (`_ontology.py`), which the repository holds one of.

## The flow

```mermaid
flowchart TD
    A["A resource arrives<br/>with one or more rdf:type"] --> B{"More than<br/>one type?"}
    B -->|yes| C["most_specific_type<br/>pick the one whose chain<br/>contains all the others"]
    B -->|no| D["chain<br/>walk rdfs:subClassOf upward"]
    C --> D
    D --> E{"Ontology<br/>present?"}

    E -->|yes| F["domain_properties<br/>ONE query for the whole chain:<br/>rdfs:domain + rdfs:range"]
    F --> G["XSD_TYPE_MAP<br/>range URI → Python type"]
    G --> H["merge leaf-first,<br/>ancestors overwrite"]

    E -->|no| I["infer from the values<br/>actually observed"]
    I --> J["widen int → float<br/>as new values appear"]

    H --> K["DynamicModelFactory<br/>pydantic.create_model"]
    J --> K
    K --> L["a class whose fields are<br/>your profile's fields"]
```

## Resolving the type

A reasoner materialises `rdf:type` for every ancestor, and SPARQL promises no
row order, so a resource can arrive claiming to be an `ACLineSegment`, a
`Conductor` and an `IdentifiedObject` all at once.

`Ontology.most_specific_type` picks the candidate whose inheritance chain contains all
the others — the leaf. `#Thing` and `#Resource` are dropped first.

## The inheritance chain

`Ontology.chain` walks `rdfs:subClassOf` upward. A CGMES leaf sits about
six levels deep:

```text
ACLineSegment → Conductor → ConductingEquipment
             → Equipment → PowerSystemResource → IdentifiedObject
```

This is the hottest ontology lookup in the library, so it is memoised per
class — including every ancestor it passes through, which means the second
class in a hierarchy is nearly free.

It is also cycle-guarded. A malformed ontology with `A → B → A` used to recurse
forever: the guard tracked only the chain being built, and the recursive call
for a parent starts from a fresh chain and never sees the child it came from.
The guard now carries a set through the recursion. A chain truncated by a cycle
is returned but **never cached**, because it is not the right answer for a
standalone lookup of that class.

`Ontology.descendants` is the same hierarchy read the other way: one query for
every `subClassOf` pair, cached, from which a class and everything beneath it
are listed (cycle-safe, each class once). It is what lets a query for
`ConductingEquipment` find its lines. `chain` is unchanged.

A class or predicate stated in a namespace that is an alias of the ontology's
has no declarations of its own. `chain` and `range_of` ask the registry for the
ontology's name for such a name (only when the ontology has nothing for it, so
its own names never pay), and the answer continues from there.

## Collecting the properties

One query for the whole chain, not one per class:

```sparql
SELECT ?cls ?property ?range WHERE {
    VALUES ?cls { <ACLineSegment> <Conductor> ... <IdentifiedObject> }
    ?property <rdfs:domain> ?cls .
    OPTIONAL { ?property <rdfs:range> ?range . }
}
```

Six levels deep would otherwise be six round trips to learn one schema.

Field names are the local name after the last `#` or `/` and the last `.`, so
`cim:ACLineSegment.r` becomes `r` and `cim:IdentifiedObject.name` becomes
`name`.

### Ancestors win collisions

Properties are merged leaf-first, with ancestors overwriting. That looks
backwards until you see what it is for:

> It is what makes `name` resolve to `IdentifiedObject.name`.

Every class in the chain might declare something ending in `.name`. The one the
write path must use is the ancestor's, because that is the predicate the data
actually carries. Properties within a class are also **sorted**, because SPARQL
does not promise an order and a collision must resolve identically on every
run.

## Types

`rdfs:range` maps through `XSD_TYPE_MAP` to a Python type, falling back to
`Any`. Every field is optional — a CGMES model split across EQ/SSH/TP/SV files
gives partial instances, so any field may legitimately be absent.

## Building the class

`DynamicModelFactory` calls `pydantic.create_model` with `DynamicCIMObject` as
the base. It keeps three parallel maps per class name: the class itself, the
accumulated fields, and which of those came from the ontology.

### Provenance is first-class

A field is either **ontology** (from `rdfs:domain`) or **discovered** (inferred
from a value in the data). The distinction is load-bearing:

- Ontology fields are never retyped. Discovered fields may widen `int → float`
  as more values appear.
- A discovered field the ontology does not declare logs a warning — it usually
  means a profile is missing.
- Only ontology fields are valid to write. This is what makes
  `repo.L.Analog(nmae=...)` fail immediately.
- `debug_object()` prints each field's provenance.

### Classes are replaced, not mutated

When a resource turns up with fields the cached class lacks, the factory merges
and calls `create_model` again. Objects created earlier keep the older class —
harmless, since the fields are additive and every field is optional.

## Without an ontology

Everything still runs, with less:

| | With RDFS | Without |
| --- | --- | --- |
| Field types | from `rdfs:range` | inferred from values |
| Predicates in filters | bound by URI | matched by string suffix |
| Collisions | ancestor wins, deterministic | whatever the data suggests |
| `repo.L.X(...)` | works | unavailable |
| Write validation | strict | none |
| mRID lookup | bound predicates | full scan |

Useful for exploring an unfamiliar dump. Not what you want for editing.

## Reverse collections

CIM declares associations in one direction. The reverse is derived while
grouping instance rows: the predicate's local name before the dot (or the
source's `rdf:type`) is pluralised, so `Terminal.ConductingEquipment` pointing
at a line gives that line a `Terminals` collection.

`pluralize` (in `lazycim/_names.py`) is naive English. A name ending in `s`,
`x`, `ch` or `sh` takes `es`, a consonant followed by `y` becomes `ies`, and
anything else takes `s`. The inverse, which turns `Terminals` back into the
class `Terminal` when you write `L.Terminals`, drops `ies` to `y`, drops the
`es` after `ses`, `xes`, `ches` and `shes`, and drops a trailing `s` unless the
name ends in `ss`. A CIM class with an irregular plural would not round-trip.
In practice CIM names are regular, and a class that ends in `s` such as
`TurbineGovernorDynamics` is `L.TurbineGovernorDynamicses`.

```python
from lazycim._names import pluralize

assert pluralize("Terminal") == "Terminals"
assert pluralize("Substation") == "Substations"
assert pluralize("Dynamics") == "Dynamicses"
assert pluralize("Entity") == "Entities"
assert pluralize("Relay") == "Relays"
```

## What it costs

Paid once per class per repository, then cached:

```python
from lazycim import L
from lazycim.demo import load_nordic44

repo = load_nordic44()

with repo.measure() as first:
    repo.query(L.Substations).all()

with repo.measure() as second:
    repo.query(L.Substations).all()

assert first.by_kind["ontology"] > 0
assert second.by_kind["ontology"] == 0
```

→ [The read path](read-path.md)
