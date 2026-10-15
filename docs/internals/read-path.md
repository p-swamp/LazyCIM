# The read path

What happens between `repo.query(...).all()` and a list of objects.

## The sequence

```mermaid
sequenceDiagram
    autonumber
    participant U as Your code
    participant Q as CIMQuery
    participant C as _SparqlCompiler
    participant R as CIMRepository
    participant B as Backend

    U->>Q: repo.query(L.ACLineSegments)
    Note over Q: builds a plan;<br/>no I/O
    U->>Q: .where(F.name.contains("ARENDAL"))
    Note over Q: returns a NEW query
    U->>Q: .all()

    Q->>C: _compile_plan()
    C-->>Q: patterns + result variable

    Q->>R: _query(SELECT DISTINCT ?resource)
    R->>B: execute(sparql)
    B-->>R: matching URIs
    Note right of R: 1 query, kind="plan"

    Q->>R: from_uris(uris)
    R->>R: skip anything already cached

    loop per batch of batch_size
        R->>B: forward: VALUES ?s { ... } ?s ?p ?o
        R->>B: reverse: VALUES ?target { ... } ?s ?p ?target
    end
    Note right of R: 2 queries per batch,<br/>kind="instance"

    R->>R: _group_instance_rows (pure, no I/O)
    R->>R: _materialize → schema, class, validate
    R-->>U: list of objects
```

## Step by step

### 1. Building the plan

`repo.query(L.ACLineSegments)` creates a `CIMQuery` holding a root class and
nothing else. `.where()` appends a `_ScopedExpression` — the expression plus
the traversal depth at which it was added, which is how a filter knows which
scope it applies to. Attribute access extends the traversal tuple.

All of this is pure construction. `CIMQuery` is a frozen dataclass and every
method returns a new one.

### 2. Compiling

`_compile_plan()` produces patterns, a result variable, and the variables bound
at each scope:

- **Root**: with a namespace, `?root a <NS#ACLineSegment>`, or a `VALUES` over
  the class, its subclasses and the names an alias gives them. Without a
  namespace, a `?root a ?t` plus a `STRENDS` filter on the class name. With
  explicit URIs, a `VALUES` block.
- **Traversal**: one variable pair per segment. Collections compile in the
  *reverse* direction, because that is how RDF stores them.
- **Filters**: each at the scope where it was added.

See [SPARQL compilation](sparql.md).

### 3. The plan query

One query, returning URIs and nothing else:

```sparql
SELECT DISTINCT (?root AS ?resource) WHERE {
    ?root <rdf:type> <http://iec.ch/TC57/CIM100#ACLineSegment> .
    ?root <http://iec.ch/TC57/CIM100#IdentifiedObject.name> ?value_2 .
    FILTER(CONTAINS(STR(?value_2), "ARENDAL"))
}
```

`count()` wraps the same patterns in `COUNT(DISTINCT ...)` and stops here —
which is why it never materialises anything.

### 4. Loading the instances

`from_uris()` skips whatever is already cached and still fresh, then fetches the
rest in batches of `batch_size` (200 by default). Cached objects whose fields
expired under the [cache policy](../guide/caching.md) ride in the same batches
as the missing ones and are refreshed in place rather than rebuilt; without a
policy nothing is ever expired. **Two queries per batch:**

```sparql
SELECT ?s ?p ?o WHERE {
    VALUES ?s { <uri1> <uri2> ... }
    ?s ?p ?o .
}
```

```sparql
SELECT ?target ?s ?p ?type WHERE {
    VALUES ?target { <uri1> <uri2> ... }
    ?s ?p ?target .
    OPTIONAL { ?s <rdf:type> ?type . }
}
```

The first gets each object's own triples. The second finds what points *at*
them, which is where reverse collections come from. Selecting `rdf:type` in
that second query rather than filtering it out removed a third query per
object.

The reverse query is wrapped in a `try/except`: some backends reject the
pattern, and reverse collections are better absent than fatal.

### 5. Grouping

`_group_instance_rows` is **pure** — no I/O at all, which makes it cheap to
reason about and to test. It splits each object's rows into:

- **literals**, coerced to the schema's type
- **one reference** → a `LazyObject`
- **several references** → a `LazyList`
- **reverse references** → a `LazyList` on the target

Whether a value is a reference is decided by `looks_like_uri` in `_rows.py`: a
`urn:` value, or one that starts with any RFC-3986 scheme followed by `://`, so
that stores which emit `file://` resource IRIs still read as references. The
write path's `to_term` is narrower: it takes only `http://`, `https://` and
`urn:`. A string such as `ftp://host` is therefore read as a reference but
written as a literal; write it as a `URIRef` to keep it one.

```python
from rdflib import Literal, URIRef

from lazycim._rdf import to_term
from lazycim._rows import looks_like_uri

assert looks_like_uri("ftp://host") and looks_like_uri("file:///a")
assert to_term("https://host") == URIRef("https://host")
assert to_term("ftp://host") == Literal("ftp://host")
```

### 6. Materialising

For each object: resolve its `rdf:type`, get the schema (cached after the first
of its class), get or build the Pydantic class, validate, and cache it under
**both** its URI and its mRID.

That cache is the identity map:

```python
from lazycim import L
from lazycim.demo import load_toy

repo = load_toy()
line = repo.query(L.ACLineSegments).first()

assert repo.from_uri(line.uri) is line
```

## The cost

```python
from lazycim import L
from lazycim.demo import load_nordic44

repo = load_nordic44()

with repo.measure() as work:
    repo.query(L.ACLineSegments).all()

assert work.by_kind["plan"] == 1
assert work.queries < 20
```

One plan query, a fixed ontology cost per class, and two instance queries per
batch. Sixty-eight objects and six thousand eight hundred cost the same number
of queries — the batch count differs, not the per-object cost.

→ [Batching](batching.md) · [Laziness and caching](laziness.md)
