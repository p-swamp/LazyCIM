# API reference

Generated from the docstrings in the source. For narrative explanations, start
with the [Guide](../guide/querying.md).

## The names you import

```python
import lazycim

for name in (
    "CIMRepository",
    "CIMQuery",
    "F",
    "L",
    "InMemoryGraphBackend",
    "OxigraphBackend",
    "GraphLayout",
    "NamespaceView",
):
    assert name in lazycim.__all__
```

| Name | What it is | Page |
| --- | --- | --- |
| `CIMRepository` | The repository: queries, caches, changes | [Repository](repository.md) |
| `CIMQuery` | An immutable query | [Query](query.md) |
| `F` | The filter builder | [Filters](expressions.md) |
| `L` | Class tokens for `repo.query()` | [Objects and collections](lazy.md) |
| `LazyObject`, `LazyList`, `CIMClass`, `LazyGraphClasses` | Deferred references and class tokens | [Objects and collections](lazy.md) |
| `CollectionContext` | What an extension on a collection can reach | [Collection methods](extensions.md) |
| `CachePolicy`, `CIMField` | How long loaded fields stay cached | [Cache expiry](cache.md) |
| `ObjectDeletedError` | Reading an object the store deleted | [Cache expiry](cache.md) |
| `ProfileIndex` | Which CGMES profile declares a predicate | [Export](export.md) |
| `DynamicCIMObject` | The base of every generated class | [Models](models.md) |
| `DynamicModelFactory` | Builds those classes | [Models](models.md) |
| `InMemoryGraphBackend` | File and in-memory store | [Backends](backends.md) |
| `GraphDBBackend` | Remote SPARQL endpoint | [Backends](backends.md) |
| `FusekiBackend` | Apache Jena Fuseki dataset over HTTP | [Backends](backends.md#fuseki) |
| `OxigraphBackend` | Embedded Oxigraph store (pyoxigraph) | [Backends](backends.md#oxigraph-embedded) |
| `OxigraphServerBackend` | Oxigraph server over HTTP | [Backends](backends.md#oxigraph-server) |
| `KGraphPyBackend` | kgraphpy file loader | [Backends](backends.md) |
| `GraphBackendModel`, `SparqlJsonResult` | The backend Protocol and its query result | [Backends](backends.md) |
| `GraphLayout`, `NamedGraphWarning`, `UnownedPredicateError` | Which named graph holds which profile | [Named graphs](named-graphs.md) |
| `NamespaceInfo`, `NamespaceView`, `NamespaceAlias`, `NamespaceWarning`, `NamespaceAliasWarning`, `AmbiguousNameError` | The namespace registry and what it warns about | [Namespaces](namespaces.md) |
| `ChangeStatus` | A snapshot of pending changes | [Changes and stats](changes.md) |
| `ChangeToken` | A fingerprint of the store, to detect changes | [Changes and stats](changes.md) |
| `lazycim.history` | What a commit changed: `Revision`, `ObjectChange`, `ChangeSet` | [Commit revisions](history.md) |
| `lazycim.export` | Writing a model back as its CGMES files | [Export](export.md) |
| `lazycim.sim` | Turning a model into a simulator's input | [Simulator models](sim.md) |
| `lazycim.frame` | A query result that can be brought up to date | [Live frames](frames.md) |
| `debug_object` | Inspect an object's fields | [Repository](repository.md) |
| `lazycim.demo` | Ready-made models | [Demo data](demo.md) |
| `lazycim.viz` | Drawing grids (needs the `viz` extra) | [Drawing](viz.md) |

## Constants

::: lazycim.constants
    options:
      show_root_heading: false
      members: true
