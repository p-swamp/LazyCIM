# Architecture

This track explains how LazyCIM works inside. You do not need it to use the
library — start with the [Tour](../start/tour.md) for that — but you do need it
to extend it, debug it, or trust it.

## The one rule

**LazyCIM never assumes a schema. It reads one.**

There is no generated code, no hard-coded CIM class list, and no version of CIM
baked into the library. Everything it knows about `ACLineSegment` comes from
`rdfs:subClassOf`, `rdfs:domain` and `rdfs:range` statements it finds in the
graph you gave it. That is why the same library works across CIM16, CIM17,
CGMES 2.4 and 3.0 — and why the ontology has to be in the graph.

## The collaborators

```mermaid
flowchart LR
    User(["Your code"])

    subgraph LazyCIM
        Query["CIMQuery<br/><i>immutable plan</i>"]
        Compiler["_SparqlCompiler<br/><i>AST → SPARQL</i>"]
        Repo["CIMRepository<br/><i>identity map,<br/>caches, changes</i>"]
        Factory["DynamicModelFactory<br/><i>runtime Pydantic classes</i>"]
        Proxies["LazyObject / LazyList<br/><i>deferred references</i>"]
    end

    Backend[["GraphBackendModel<br/><i>execute() + writes</i>"]]
    Store[("RDF store<br/>rdflib · GraphDB")]

    User -->|"repo.query(L.X)"| Query
    User -->|"obj.field"| Proxies
    Query --> Compiler
    Compiler -->|SPARQL| Repo
    Repo --> Backend
    Backend --> Store
    Repo --> Factory
    Repo --> Proxies
    Proxies -->|"resolve on touch"| Repo
```

| Component | Module | Responsibility |
| --- | --- | --- |
| `CIMRepository` | `repository.py` | The centre. Identity map, materialisation, change tracking, commit. |
| `Ontology` | `_ontology.py` | RDFS discovery: class chains, properties, ranges and schemas, each cached. |
| `PredicateCatalog` | `_catalog.py` | The predicates each class can state, read from the vocabulary (`rdfs:domain`, `rdfs:subClassOf`), by local name and by owning class. |
| `CIMQuery` | `query.py` | An immutable query plan. Builds; does not execute. |
| `_SparqlCompiler` | `query.py` | Lowers the filter AST and traversal into SPARQL 1.1. |
| `DynamicModelFactory` | `models.py` | Builds Pydantic classes at runtime from discovered schema. |
| `LazyObject`, `LazyList` | `lazy.py` | Stand in for references until something touches them. |
| `CachePolicy` | `cache.py` | How long each loaded field may be served; tracks and refreshes what expired. |
| `ProfileIndex` | `export.py` | Which CGMES profile declares each predicate, from files or named graphs. |
| `F` expressions | `expressions.py` | A backend-neutral filter AST. |
| `ExtensionRegistry` | `extensions.py` | User methods attached to collections by element class (`repo.extend`). |
| `GraphBackendModel` | `backend.py` | The Protocol a store satisfies. |

Supporting modules: `sparql.py` (escaping, the single chokepoint), `stats.py`
(round-trip instrumentation), `debug.py` (`debug_object`), `_rows.py` (turning
a resource's rows into field values), `_names.py`, `constants.py`,
`changes.py`, `config.py`, `_rdf.py`, `_corpora.py`, `demo.py`. Also:

- `graphs.py`: `GraphLayout`, which named graph of a store holds each profile
  and each vocabulary, so reads and writes can name them;
- `namespaces.py` and `_namespaces.py`: the namespaces a repository works in,
  how a short name that two of them declare is settled, and the warnings and
  error for the case it cannot be (`repo.namespaces`);
- `frame.py`: `LiveFrame`, a query result that refreshes without asking the
  store again, and `refresh_frames`, which refreshes many in few queries;
- `probe.py`: a fingerprint of the store, to learn cheaply whether anything
  changed;
- `export.py`: writes the merged graph back out as the CGMES files it came
  from, and holds `ProfileIndex`;
- `cimxml_text.py`: reads and patches CIM/XML text line by line, so an edit
  leaves every other line byte-identical;
- `_header.py`: the model header of an exchange file, in its W3C or CIM form;
- `cim_loader.py`: a compatibility module that re-exports the loader
  components;
- `sim/`: the simulator exporters, see [Simulator exporters](sim.md);
- `backends/`: the stores. `memory.py` (rdflib), `kgraphpy.py`, `graphdb.py`,
  `oxigraph.py` (embedded) and `oxigraph_server.py` (over HTTP), with
  `_sparql.py` (the SPARQL updates the SPARQL backends share, `apply()`
  included), `_loading.py` (loading files into the graph of each profile) and
  `_store_export.py` (describing a store of profile graphs to `export.py`).

## The separation that matters

**`F` knows nothing about SPARQL.** `F.name.contains("X")` builds a
`StringExpression` holding a path and an operator. Only `_SparqlCompiler` turns
that into `CONTAINS(STR(?v), "X")`. A different backend language would need a
different compiler and nothing else.

**`CIMQuery` knows nothing about results.** It is a frozen dataclass; every
method returns a new one. It holds a root class, a traversal path and a tuple
of scoped expressions. Nothing reaches the store until a terminal operation —
`all()`, `first()`, `count()`, `exists()`, `to_dataframe()`.

**The repository owns identity.** One Python object per resource, cached under
both URI and mRID. This is what makes `repo.from_uri(x) is repo.from_uri(x)`
true, and what makes an edit through one reference visible through every other.

## The two `L`s

A recurring source of confusion, so it is worth stating plainly:

| | What it is | Used for |
| --- | --- | --- |
| `lazycim.L` | A class *token* factory | `repo.query(L.ACLineSegments)` |
| `repo.L` | A *constructor* bound to a repository | `repo.L.Analog(name=...)` |

The bare `L` has no repository, so it has no namespace to mint URIs into and no
ontology to validate against. It cannot construct.

## Cost model

Round trips, not CPU. The instrumentation in `stats.py` puts it directly:

> Over a remote triplestore that count, not the local CPU time, is what a user
> waits for.

Local work — Pydantic validation, attribute interception, per-value coercion,
escaping — is spent freely to avoid a query. Consequences run through
everything: batched loading, a prefetch pass before DataFrame projection,
coalesced commits, and caches that expire only when a policy says so, and
then lazily and in batches.

## What it deliberately does not do

- **No transactions of its own.** `commit()` is a batched flush. A backend with
  `apply()` sends it as one SPARQL update, which the store applies as one
  transaction; any other backend gets several calls and can fail partway. See
  [The write path](write-path.md).
- **No background refresh.** Loaded fields expire only under a
  [cache policy](../guide/caching.md), and only when they are read; the schema
  caches never expire. See [Laziness and caching](laziness.md).
- **No profile awareness unless you give it a layout.** By default reads and
  writes go to one merged graph; the profile files are only reconstructed on
  export, see [Profile export](profile-export.md). With a `GraphLayout` over a
  store that keeps each profile in a named graph, reads name those graphs and
  each write goes to the graph of the profile that owns it, see
  [Named graphs](../guide/named-graphs.md). A cache policy can tell the
  profiles apart either way, see [CGMES profiles](../guide/profiles.md).
- **No schema of its own.** If the ontology is absent, it infers what it can
  from the data and loses typed fields and object creation.

## Reading order

1. [Schema discovery](schema.md) — how a class becomes a Python class. Start here.
2. [The read path](read-path.md) — query to objects.
3. [SPARQL compilation](sparql.md) — the AST and what it emits.
4. [Laziness and caching](laziness.md) — the four deferral mechanisms.
5. [Batching](batching.md) — why cost is flat in model size.
6. [The write path](write-path.md) — tracking and commit.
7. [Writing a backend](backend-protocol.md) — the contract.
8. [Profile export](profile-export.md) — writing the merged graph back as files.
9. [Simulator exporters](sim.md) — turning a graph into a simulator model.
