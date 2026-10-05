# Writing a backend

A backend is anything that can answer a SPARQL query. LazyCIM duck-types it —
you do not have to inherit anything.

## The minimum

One method:

```python
from rdflib import Graph

from lazycim import CIMRepository
from lazycim._rdf import result_to_sparql_json


class TinyBackend:
    """A read-only backend over an rdflib graph."""

    def __init__(self, graph):
        self.graph = graph

    def execute(self, query: str) -> dict:
        return result_to_sparql_json(self.graph.query(query))


repo = CIMRepository(TinyBackend(Graph()))

assert repo.query is not None
```

That is a working read-only backend.

## The contract

`execute()` returns SPARQL-JSON:

```python
result = {
    "head": {"vars": ["s", "name"]},
    "results": {
        "bindings": [
            {
                "s": {"type": "uri", "value": "urn:cim#_line1"},
                "name": {"type": "literal", "value": "NORTH-SOUTH-1"},
            }
        ]
    },
}

assert result["head"]["vars"] == ["s", "name"]
```

Rules:

- `type` is `"uri"`, `"literal"` or `"bnode"`.
- `value` is always a string. LazyCIM coerces it using the schema it
  discovered.
- An **unbound** variable is *omitted* from its binding, not present as null.
  A `UNION` branch that does not project every variable produces a short row,
  which is legal and must not raise.

A list of plain row dicts is also accepted, for stores that already return one.

## Writing

Add two methods:

```py
def add_triple(self, subject: str, predicate: str, obj: object) -> None: ...


def remove_triple(self, subject, predicate=None, obj=None) -> None: ...
```

`None` in a removal is a **wildcard**. Deletion relies on this: it removes both
`(uri, None, None)` and `(None, None, uri)`.

Whether a value is a reference or a literal follows one rule, which
[`lazycim._rdf.to_term`](../api/backends.md) implements: a string beginning
`http://`, `https://` or `urn:` is an IRI, anything else is a literal. The read
path uses the same rule, so values round trip consistently. **If you write your
own conversion, match it** — otherwise a URI you store as a literal comes back
as a string.

## Batch writing

Optional, and the reason a remote backend is usable at all:

```py
def add_triples(self, triples) -> None: ...


def remove_triples(self, patterns) -> None: ...
```

The repository **probes** for these with `getattr` and falls back to looping
the single-triple methods. Implement them if a write costs a round trip: one
request per commit rather than one per triple is the difference between a
second and a minute.

!!! warning "Removal patterns are alternatives, not a conjunction"

    `remove_triples` receives several patterns and must remove everything
    matching **any** of them. A backend that folds them into a single basic
    graph pattern makes them conjunctive and deletes nothing.

    `GraphDBBackend` partitions them by shape — fully concrete, subject
    wildcard, object wildcard — and emits a suitable statement for each.

## Configuration

Declare the environment variables you understand and get `from_env()` and
`show_config()`:

```python
from lazycim.config import EnvSetting

settings = (
    EnvSetting("URL", "Endpoint URL", required=True),
    EnvSetting("TIMEOUT", "Seconds", default="60"),
)

assert settings[0].required is True
```

Variables are namespaced by client name, so several backends of the same kind
coexist: `{NAME}_URL`. Raise `MissingSettingError` for a missing required one.

## Inheriting the Protocol

`GraphBackendModel` exists mainly as documentation and to supply the looping
defaults for the batch methods. Subclassing is optional — the shipped
`InMemoryGraphBackend` does, the test suite's store does, and neither is
required to.

```python
from lazycim import GraphBackendModel

assert hasattr(GraphBackendModel, "execute")
assert hasattr(GraphBackendModel, "add_triples")
```

## Testing yours

The strongest check available: point the existing test suite at it. The
suite's own store is a subclass of the shipped in-memory backend, which is why
every test in the repository doubles as a conformance test for it.

For your own, start with these:

- a `SELECT` returning URIs, literals and blank nodes
- a query with an unmatched `OPTIONAL` — the row must be short, not an error
- a `UNION` whose branches project different variables
- single and batch writes
- removal with each wildcard position
- `from_env()` with and without the required variables

## What LazyCIM never assumes

- **No SPARQL UPDATE.** Writes go through the triple methods.
- **No transactions.** `commit()` is a batched flush.
- **No reasoning.** It walks `rdfs:subClassOf` itself. If your store *does*
  reason and materialises every ancestor type, that is handled —
  `Ontology.most_specific_type` picks the leaf.
- **No prefixes.** Every query is emitted with full IRIs, since SPARQL 1.1
  predefines none.
- **No result ordering.** Anything order-dependent is sorted explicitly.

→ [The write path](write-path.md) · [Backends](../guide/backends.md)
