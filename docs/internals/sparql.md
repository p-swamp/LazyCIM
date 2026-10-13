# SPARQL compilation

How an `F` expression becomes a query.

## Two layers

`expressions.py` builds a **backend-neutral AST**. It contains no SPARQL at
all. `query.py`'s `_SparqlCompiler` is the only thing that knows the target
language.

```mermaid
flowchart LR
    subgraph AST["expressions.py — no SPARQL here"]
        P["Path<br/>F.Terminals.name"]
        CE["ComparisonExpression"]
        SE["StringExpression"]
        EE["ExistsExpression"]
        AE["AnyExpression"]
        NE["NotExpression"]
        LE["LogicalExpression"]
        CC["CollectionCount"]
    end

    subgraph COMP["query.py — _SparqlCompiler"]
        V["scope variables"]
        BGP["basic graph patterns"]
        FIL["FILTER / EXISTS / subqueries"]
    end

    AST --> COMP --> OUT["SPARQL 1.1"]
```

Swapping in another query language means writing another compiler and changing
nothing else.

## The mapping

| AST node | Built by | Emitted |
| --- | --- | --- |
| `ComparisonExpression` | `F.x == 1`, `>=`, … | `FILTER(?v op literal)` |
| `ComparisonExpression` (numeric) | `F.x >= 300` | `FILTER(xsd:double(?v) >= 300)` |
| `ComparisonExpression` (bool) | `F.x == True` | `FILTER(LCASE(STR(?v)) IN ("true","1"))` |
| `StringExpression` | `.contains()` etc. | `CONTAINS` / `STRSTARTS` / `STRENDS` |
| `ExistsExpression` | `F.Xs.has()` | `FILTER EXISTS { … }` |
| `AnyExpression` | `F.Xs.any(e)` | `FILTER EXISTS { traversal + e }` |
| `NotExpression` | `~e` | `FILTER NOT EXISTS { … }` |
| `LogicalExpression` | `a & b` | `{ a b }` |
| `LogicalExpression` | `a \| b` | `{ { a } UNION { b } }` |
| `CollectionCount` | `F.Xs.count >= 2` | sub-`SELECT` + `GROUP BY` + `HAVING` |

## Untyped literals

CIM/XML declares no datatypes, so every value arrives as a plain string
literal. Two consequences the compiler has to handle explicitly.

**Booleans** are written as text, and not always the same text, so `== True`
compiles to a lexical membership test over `"true"` and `"1"` rather than a
comparison against the boolean.

**Numbers** need a cast. `FILTER(?v >= 500)` against `Literal("135")` asks
SPARQL to order a string against a number: rdflib admits every row, and an
equality matches none. Both failures are silent and in opposite directions.
The compiler therefore emits:

```sparql
FILTER(<http://www.w3.org/2001/XMLSchema#double>(?v) >= 500)
```

A value that is not numeric fails the cast and drops out, which is the right
answer for it. The cast is spelled as a full IRI because **SPARQL 1.1
predefines no prefixes** — rdflib happens to accept `xsd:double`, but a remote
endpoint is under no obligation to.

## Predicates: bound, or matched by string

Given a namespace, the compiler asks the repository's predicate catalogue for
the URIs a field name could mean (read from each property's `rdfs:domain`, with
the IRIs an alias makes them equal to), and binds them:

```sparql
?root <http://iec.ch/TC57/CIM100#IdentifiedObject.name> ?value_2 .
```

or, when several predicates share a local name:

```sparql
VALUES ?predicate_2 { <...Foo.name> <...Bar.name> }
?root ?predicate_2 ?value_2 .
```

A short name is bound to every predicate of that name the data states, in any
namespace, narrowed to the ones stated on the owner's class where that is known
(`name` on a line is not `Terminal.name`). A qualified name (`eu:X.y`, or
`F.eu.y`) is exactly its predicate, plus the same name in a namespace the data
states for it (an alias). A name no namespace has binds an IRI nothing is stated
with, so the pattern matches nothing rather than everything.

Only a store that knows no namespace at all falls back to a string test,
anchored to a separator so `Terminal` does not match `ACDCTerminal`:

```sparql
FILTER(STRENDS(STR(?predicate_2), ".name"))
```

Correct but slower, and looser. This is one of the concrete reasons to load the
ontology.

## Classes: one IRI, or a VALUES

A root class and the members of a collection hop are typed with the class, every
class beneath it, and the names an alias gives each of them. One class that
nothing else stands for keeps the plain form:

```sparql
?root <http://www.w3.org/1999/02/22-rdf-syntax-ns#type> <...#ACLineSegment> .
```

Several become a VALUES over the types:

```sparql
VALUES ?type_1 { <...#ConductingEquipment> <...#Conductor> <...#ACLineSegment> }
?root a ?type_1 .
```

The set comes from `Ontology.descendants`, which reads the whole `subClassOf`
hierarchy in one query the first time it is asked and keeps it; it is cycle-safe.
`polymorphic=False` (`repo.query(..., polymorphic=False)`) leaves the set as the
one class and its aliases, which is the exact `rdf:type` the data states. A
reasoner that materialised the ancestor types makes a resource match more than
once, which `COUNT(DISTINCT ...)` and `SELECT DISTINCT` already absorb.

## Aliased predicates

A hop picks the link from a member class to the owner by name, then by range.
The range of a predicate stated in an aliased data namespace is its ontology
twin's: `Ontology.range_of` and `Ontology.chain` ask the registry for the
ontology's name for something the ontology does not itself mention, so the range
match finds it.

## Traversal and scopes

Each traversal segment gets its own variable pair. A segment that is
capitalised and ends in `s` is treated as a collection and compiled in the
**reverse** direction, because CIM declares the association on the child:

```sparql
?node_1 a <...#Terminal> .
?node_1 <...#Terminal.ConductingEquipment> ?root .
```

Every scope's variable is recorded, so a `_ScopedExpression` added after two
traversal steps filters at step two, and `F.Path(0)` reaches back to the root.
That is also what lets a DataFrame projection pull columns from both ends of a
traversal in one frame.

## Escaping

All literal and IRI serialisation goes through `sparql.py` — one chokepoint,
shared by the compiler and the repository so the two cannot drift:

```python
from lazycim.sparql import iri, literal

assert literal("ok") == '"ok"'
assert literal(True) == "true"
assert literal(3) == "3"
assert iri("urn:cim#_a") == "<urn:cim#_a>"
```

`literal` checks `bool` **before** `int`, because `bool` is an `int` subclass
and `true` is not `1` to SPARQL. Strings are ECHAR-escaped, and a control
character **raises** rather than producing a broken query:

```python
try:
    literal("bad\x00value")
except ValueError:
    pass
else:
    raise AssertionError("expected a ValueError")
```

`iri()` validates against a forbidden set and raises too, rather than silently
producing a query that means something other than what the caller asked.

This module exists because of a real bug: an mRID was once interpolated raw, so
an identifier containing a quote produced a parse error instead of a lookup.

## Seeing the output

The compiler is internal, but the queries are logged:

```py
import sys

from loguru import logger

logger.remove()
logger.add(sys.stderr, level="TRACE")
```

Or capture them at the backend — anything with an `execute()` can record what
it was asked. That is exactly what the test suite's store does.

→ [The read path](read-path.md) · [Filtering with F](../guide/filtering.md)
