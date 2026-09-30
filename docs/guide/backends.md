# Backends

A backend is what LazyCIM talks to. Everything above it — queries, laziness,
change tracking — is identical whichever one you use.

## In-memory { #in-memory }

`InMemoryGraphBackend` holds an rdflib graph in your process. It needs no
optional dependencies, because rdflib is already required.

```python
from lazycim import CIMRepository, InMemoryGraphBackend
from lazycim.demo import cgmes_profile_files, nordic44_files

CIM = "http://iec.ch/TC57/CIM100#"

backend = InMemoryGraphBackend("nordic44")
backend.load(*nordic44_files(), format="xml")
backend.load(*cgmes_profile_files(), format="xml")

repo = CIMRepository(backend, default_namespace=CIM)

assert len(backend) > 20_000
```

That is exactly what `load_nordic44()` does.

Use it for files, for tests, and for anything that fits in memory. Reads are
local, so the round trips LazyCIM works to avoid are nearly free here — which
also means a query count that looks fine locally may still be slow against a
remote store. Measure against the real thing.

| | |
| --- | --- |
| Extra needed | none |
| Reads | yes |
| Writes | yes |
| Persistence | none — serialize it yourself |

`load()` returns the backend, so calls chain. Parsing format is inferred from
the file suffix unless you pass `format=`.

## GraphDB { #graphdb }

```bash
pip install 'LazyCIM[graphdb]'
```

```py
from lazycim import CIMRepository, GraphDBBackend

backend = GraphDBBackend("http://localhost:7200/repositories/cim")
repo = CIMRepository(backend, default_namespace="http://iec.ch/TC57/CIM100#")
```

Queries go to the repository URL; updates go to `{url}/statements`. Writes are
chunked at 1000 triples per request, and removals are partitioned by pattern
shape, so deleting 500 objects is two requests rather than a thousand.

With authentication and a timeout:

```py
backend = GraphDBBackend(
    "http://graphdb.example.org/repositories/cim",
    username="reader",
    password="...",
    timeout=120,
)
```

Basic auth is used only when both a username and a password are given.

| | |
| --- | --- |
| Extra needed | `graphdb` (`requests`) |
| Reads | yes |
| Writes | yes, batched |
| Persistence | the store's |

### Vocabularies for cache expiry { #vocabularies-for-cache-expiry }

A GraphDB repository is usually a live store, which is what
[cache expiry](caching.md) is for. Rules such as `{"SV": 1}` need to know which
profile declares each predicate, and a store only knows that if **each CGMES
vocabulary sits in a named graph of its own**. Merged into the default graph,
nothing records which file declared what.

Load each RDFS file into its own graph, for example with SPARQL Update:

```sparql
LOAD <file:///data/61970-600-2_StateVariables-AP-Voc-RDFS2020.rdf>
    INTO GRAPH <urn:vocabulary:SV>
```

The graph names do not matter; each graph's `owl:Ontology` node names its
profile. Instance data can stay in the default graph. GraphDB answers queries
over all graphs, so schema discovery still sees the vocabularies.

If the vocabularies are already merged, give the policy an index built from the
files instead:

```py
from lazycim import CachePolicy, ProfileIndex

policy = CachePolicy.cgmes_realtime(
    profile_index=ProfileIndex.from_files(*rdfs_files),
)
repo = CIMRepository(backend, default_namespace=CIM, cache_policy=policy)
```

## kgraphpy { #kgraphpy }

`KGraphPyBackend` also loads CIM/XML files, through
[KGraphPy](https://github.com/statnett/KGraphPy). Its extra value over the
in-memory backend is UUID canonicalisation — it rewrites resource URIs into
`urn:uuid:` form.

```bash
pip install 'kgraphpy @ git+https://github.com/statnett/KGraphPy.git'
pip install 'LazyCIM[kgraphpy]'
```

!!! warning "KGraphPy is not on PyPI"
    `pip install 'LazyCIM[kgraphpy]'` on its own fails, because the extra
    cannot point at a git repository from PyPI. Install `kgraphpy` from GitHub
    first, as above. Prefer `InMemoryGraphBackend` unless you need the
    canonicalisation or [profile export](exporting.md), which needs to know which
    file each statement came from and so works only through `KGraphPyBackend`.

KGraphPy does more than loading: it also handles model headers, profile
bundles and DifferenceSets. See
[Related tools](../project/related-tools.md#dataops) for how it complements
LazyCIM.

Each file is parsed with kgraphpy's own CIM/XML parser, but under a fixed base
URI rather than the file's path. kgraphpy keeps the *first* UUID it finds
anywhere in a resolved identifier, so a path-relative `rdf:ID` resolved against
a path that itself contains a UUID — a temporary directory named by one, say —
would turn every object in the file into one. See
[Troubleshooting](troubleshooting.md#every-object-in-a-file-became-one-object).

!!! warning "`RdflibGraphBackend` is deprecated"
    The class used to be named `RdflibGraphBackend`, even though it always
    loaded through KGraphPy rather than plain rdflib. The old name still works
    as an alias but raises a `DeprecationWarning` and will be removed in a
    future release — import `KGraphPyBackend` from `lazycim` instead.

## Configuring from the environment

Every backend declares the variables it understands, prefixed by a client name
so several can coexist:

```python
from lazycim import InMemoryGraphBackend

InMemoryGraphBackend.show_config("nordic44")
```

```text
InMemoryGraphBackend configuration for client 'nordic44':

  NORDIC44_FILES      required          Comma separated list of RDF files to load, such as eq.xml,tp.xml
  NORDIC44_FORMAT     default: None     rdflib parser name; inferred from the file suffix when unset
  NORDIC44_PUBLIC_ID  default: urn:cim  Base URI that rdf:ID fragments resolve against
```

Then build from it:

```py
backend = InMemoryGraphBackend.from_env("nordic44")
```

Explicit arguments override the environment:

```py
backend = InMemoryGraphBackend.from_env("nordic44", files=["other.xml"])
```

| Backend | Variables |
| --- | --- |
| `InMemoryGraphBackend` | `{NAME}_FILES`, `{NAME}_FORMAT`, `{NAME}_PUBLIC_ID` |
| `GraphDBBackend` | `{NAME}_GRAPHDB_URL` |
| `KGraphPyBackend` | `{NAME}_CIM_FILES` |

A missing required variable raises `MissingSettingError` naming the variable,
rather than failing later with an empty model.

## Writing your own

Any object with an `execute(sparql) -> dict` method works. Backends are
duck-typed, not required to inherit anything:

```python
from lazycim import CIMRepository
from lazycim._rdf import result_to_sparql_json
from rdflib import Graph


class TinyBackend:
    def __init__(self, graph):
        self.graph = graph

    def execute(self, query):
        return result_to_sparql_json(self.graph.query(query))


repo = CIMRepository(TinyBackend(Graph()))

assert repo is not None
```

That is enough to read. For writing, add `add_triple` and `remove_triple`, and
optionally the batch forms — LazyCIM probes for them and uses them when
present.

→ [Writing a backend](../internals/backend-protocol.md) for the full contract.

## Backends are imported lazily

`import lazycim` pulls in neither `requests` nor `kgraphpy`. A backend is
resolved on first use, and a missing extra says which one to install:

```python
import lazycim

assert "GraphDBBackend" in lazycim.__all__
assert "InMemoryGraphBackend" in lazycim.__all__
```
