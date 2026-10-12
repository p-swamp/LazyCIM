# API reference

Generated from the docstrings in the source. For narrative explanations, start
with the [Guide](../guide/querying.md).

## The names you import

```python
import lazycim

for name in ("CIMRepository", "CIMQuery", "F", "L", "InMemoryGraphBackend"):
    assert name in lazycim.__all__
```

| Name | What it is | Page |
| --- | --- | --- |
| `CIMRepository` | The repository: queries, caches, changes | [Repository](repository.md) |
| `CIMQuery` | An immutable query | [Query](query.md) |
| `F` | The filter builder | [Filters](expressions.md) |
| `L` | Class tokens for `repo.query()` | [Objects and collections](lazy.md) |
| `LazyObject`, `LazyList` | Deferred references | [Objects and collections](lazy.md) |
| `CachePolicy`, `CIMField` | How long loaded fields stay cached | [Cache expiry](cache.md) |
| `ProfileIndex` | Which CGMES profile declares a predicate | [Cache expiry](cache.md) |
| `ObjectDeletedError` | Reading an object the store deleted | [Cache expiry](cache.md) |
| `DynamicCIMObject` | The base of every generated class | [Models](models.md) |
| `DynamicModelFactory` | Builds those classes | [Models](models.md) |
| `InMemoryGraphBackend` | File and in-memory store | [Backends](backends.md) |
| `GraphDBBackend` | Remote SPARQL endpoint | [Backends](backends.md) |
| `KGraphPyBackend` | kgraphpy file loader | [Backends](backends.md) |
| `GraphBackendModel` | The backend Protocol | [Backends](backends.md) |
| `ChangeStatus` | A snapshot of pending changes | [Changes and stats](changes.md) |
| `ChangeToken` | A fingerprint of the store, to detect changes | [Changes and stats](changes.md) |
| `lazycim.export` | Writing a model back as its CGMES files | [Export](export.md) |
| `debug_object` | Inspect an object's fields | [Repository](repository.md) |
| `lazycim.demo` | Ready-made models | [Demo data](demo.md) |

## Constants

::: lazycim.constants
    options:
      show_root_heading: false
      members: true
