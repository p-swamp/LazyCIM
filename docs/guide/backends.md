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

Queries go to the repository URL; updates go to `{url}/statements`. A commit is
one SPARQL update, joined from every change, which GraphDB applies as one
transaction: a reader never sees half a commit, and the commit costs one round
trip however many objects it touches. (`add_triples` and `remove_triples`, used
when you call them directly, chunk at 1000 triples per request, and partition
removals by pattern shape.)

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
| Writes | yes; a commit is one request |
| Named graphs | yes, with a [graph layout](named-graphs.md) |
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

## Oxigraph { #oxigraph }

[Oxigraph](https://github.com/oxigraph/oxigraph) is a SPARQL store written in
Rust that keeps named graphs well, which is how a central CGMES graph keeps its
profiles: `cgmes:model:EQ` for the equipment data, `cgmes:model:SSH` for its
state, and `cgmes:schema:EQ` for the vocabulary that describes them. LazyCIM has
two backends for it, which share everything but where the store lives.

```bash
pip install 'LazyCIM[oxigraph]'
```

### Embedded { #oxigraph-embedded }

`OxigraphBackend` runs the store inside your process, in memory or on disk, through
`pyoxigraph`. It parses and queries several times faster than rdflib. On Nordic44,
on one laptop (median of five runs):

| | rdflib backend | `OxigraphBackend` |
| --- | --- | --- |
| Load the model and its profiles | 1.2 s | 0.35 s |
| First query (`count()` of the 68 lines) | 740 ms | 37 ms |
| `.all()` of the 68 lines | 170 ms | 44 ms |
| A DataFrame across a relationship | 345 ms | 95 ms |

The rdflib figure is a copy of the model the demo has already parsed; parsing it
cold takes longer still.

`load_cgmes` puts each file in the graph of the profile its header states, so
the files can come in any order and need no keyword:

```python
from lazycim import CIMRepository, L, OxigraphBackend
from lazycim.demo import CIM100, cgmes_profile_files, nordic44_files

backend = OxigraphBackend("nordic44")
placed = backend.load_cgmes(nordic44_files(), cgmes_profile_files())

assert sorted(placed) == ["DL", "EQ", "GL", "SSH", "SV", "TP"]
assert "cgmes:model:SSH" in backend.graph_names()
assert "cgmes:schema:EQ" in backend.graph_names()

repo = CIMRepository(backend, default_namespace=CIM100, graphs="discover")
assert repo.query(L.ACLineSegments).count() == 68
```

`load_nordic44(backend="oxigraph")` does exactly that. `graphs="discover"` reads
the layout from the graph names; see [Named graphs](named-graphs.md). The notebook
[Nordic44 in an embedded Oxigraph store](https://github.com/p-swamp/LazyCIM/blob/main/examples/Nordic44%20in%20Oxigraph.ipynb)
loads the model, edits a breaker and a line, exports the files and loads them
again.

Pass `path=` for a store on disk that survives the process, and `union=False` for
a store whose queries that name no graph should see only the default graph, as a
central graph's usually do (a repository with a layout names its graphs, so it
works either way).

| | |
| --- | --- |
| Extra needed | `oxigraph` (`pyoxigraph`) |
| Reads | yes |
| Writes | yes; a commit is one update, applied as one transaction |
| Named graphs | yes, with a [graph layout](named-graphs.md) |
| Export | yes, the loaded files patched in place; see [Exporting](exporting.md#export-from-an-oxigraph-store) |
| Persistence | in memory, or the directory given as `path=` |

### Server { #oxigraph-server }

`OxigraphServerBackend` talks to an Oxigraph server over the SPARQL protocol.

```py
from lazycim import CIMRepository, OxigraphServerBackend

backend = OxigraphServerBackend("http://localhost:7878")
repo = CIMRepository(backend, graphs="discover")
```

Queries go to `/query` and updates to `/update`; a commit is one update request.
To load a model into a server, use the same `load_cgmes`, `load_profiles` and
`load_vocabularies` as the embedded store: each file is parsed here, so its
identifiers come out the way every other backend writes them, and sent to the
server's graph store.

You can start a server for a test in a container, in memory:

```bash
docker run --rm -p 127.0.0.1:7878:7878 ghcr.io/oxigraph/oxigraph:0.5.11 \
    serve --bind 0.0.0.0:7878
```

A server started without `--location` forgets everything when it stops.

| | |
| --- | --- |
| Extra needed | `oxigraph` (`requests`) |
| Reads | yes |
| Writes | yes; a commit is one request |
| Named graphs | yes, with a [graph layout](named-graphs.md) |
| Export | yes, one file per profile graph unless this client loaded the files |
| Persistence | the server's |

## Fuseki { #fuseki }

```bash
pip install 'LazyCIM[fuseki]'
```

```py
from lazycim import CIMRepository, FusekiBackend

backend = FusekiBackend("http://localhost:3030/cim")
```

`FusekiBackend` talks to one Apache Jena Fuseki dataset: queries go to
`{url}/query` and updates to `{url}/update`. A commit is one SPARQL update,
which Fuseki runs as one transaction on a TDB2 dataset. Keep each profile in a
named graph and use a [graph layout](named-graphs.md).

!!! warning "`unionDefaultGraph`"
    A TDB2 dataset configured with `tdb2:unionDefaultGraph true` answers a
    query without `FROM`/`GRAPH` with the union of its named graphs, and the
    graph it *stores* as default is no longer part of what such a query reads.
    So on such a dataset, a repository with `graphs=None` writes to a graph its
    own reads never see: always pass a layout (or `graphs="discover"`). Other
    tools that query without `FROM` also see every named graph, including
    LazyCIM's history graphs (`urn:lazycim:history:…`) once history is on.
    Readers should use LazyCIM or name their graphs with `FROM`.

| | |
| --- | --- |
| Extra needed | `fuseki` (`requests`) |
| Reads | yes |
| Writes | yes; a commit is one request |
| Named graphs | yes, with a [graph layout](named-graphs.md) |
| Persistence | the server's |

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
    file each statement came from and so works through `KGraphPyBackend` and
    the [Oxigraph backends](#oxigraph).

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
| `FusekiBackend` | `{NAME}_FUSEKI_URL` |
| `OxigraphServerBackend` | `{NAME}_OXIGRAPH_URL` |
| `OxigraphBackend` | `{NAME}_OXIGRAPH_PATH` (optional; in memory when unset) |
| `KGraphPyBackend` | `{NAME}_CIM_FILES`, `{NAME}_ONTOLOGY_FILES` (optional) |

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
present. Two more optional methods matter: `apply(runs)`, which commits a whole
change set in one request (and which a store with
[named graphs](named-graphs.md) needs), and `namespaces()`, which lists the
prefixes the store binds. If your store speaks SPARQL Update, subclass
`SparqlProtocolBackend` (HTTP) or `SparqlUpdateBackend` (anything else) and
implement only how a query and an update reach it: the rendering of writes comes
with them.

→ [Writing a backend](../internals/backend-protocol.md) for the full contract.

## Backends are imported lazily

`import lazycim` pulls in none of `requests`, `kgraphpy` or `pyoxigraph`. A backend is
resolved on first use, and a missing extra says which one to install:

```python
import lazycim

assert "GraphDBBackend" in lazycim.__all__
assert "InMemoryGraphBackend" in lazycim.__all__
```
