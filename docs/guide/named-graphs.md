# Named graphs

A store that holds a grid's state as one central graph often gives every CGMES
profile a named graph of its own: `cgmes:model:EQ`, `cgmes:model:SSH` and so on
for the data, and `cgmes:schema:EQ`… for the vocabularies. A breaker's name is
then in the EQ graph and its `open` state in the SSH graph.

By default LazyCIM reads and writes the store's default graph, as it always
has. On a store laid out like this, that has two consequences:

- **Reads** only see the data if the server unions its named graphs into the
  default graph (Oxigraph's `--union-default-graph`, Fuseki's
  `tdb2:unionDefaultGraph`, GraphDB by default).
- **Writes** go to the default graph. Flipping a breaker leaves `false` in its
  SSH graph and adds `true` in the default graph, so a reader of the union sees
  both values.

`graphs=` tells the repository about the layout. It then reads the model graphs,
whether or not the server unions them, and writes each change to the graph that
holds the value it replaces.

## Telling the repository

```py
from lazycim import CIMRepository, GraphLayout

# Read the store's graph names once and follow the convention below.
repo = CIMRepository(backend, default_namespace=CIM, graphs="discover")

# Or say it outright: no query is sent to find out.
repo = CIMRepository(
    backend,
    default_namespace=CIM,
    graphs=GraphLayout(
        model={
            "EQ": "cgmes:model:EQ",
            "SSH": "cgmes:model:SSH",
            "TP": "cgmes:model:TP",
        },
        schema={"EQ": "cgmes:schema:EQ", "SSH": "cgmes:schema:SSH"},
        unowned="cgmes:model:EXT",  # optional, see below
    ),
)
```

| `graphs=` | Means | Costs |
| --- | --- | --- |
| `None` (default) | the store has no named graphs to care about: read and write the default graph | nothing; the queries are exactly those of a repository without the setting |
| `"discover"` | read the store's graph names and follow the convention | one query, the first time something needs the layout |
| a mapping `{"EQ": "<graph IRI>", ...}` | these model graphs, no schema graphs | nothing |
| a `GraphLayout` | model graphs, schema graphs and the graph for unowned values | nothing |

`repo.graphs` returns the layout in use, or `None`.

### The convention

`"discover"` lists the store's named graphs and reads their names:
`cgmes:model:<keyword>` holds a profile's data and `cgmes:schema:<keyword>` its
vocabulary. Any other name is ignored. A store with no graph named that way has
no layout, and the repository behaves as with `graphs=None`.

A store that names its graphs differently needs a `GraphLayout`. The keyword is
the profile's (`EQ`, `SSH`, `TP`, `SV`, `GL`, `OP`…), the same one
[cache expiry](caching.md) and [profile export](profiles.md) use. A graph cannot
be both a vocabulary and a place for data: a layout whose schema graph is also a
model graph, or the `unowned` one, raises `ValueError`, because a vocabulary is
never written to.

## What a query reads

- **Finding, counting and filtering objects** read the model graphs, merged:
  each query carries `FROM <model graph>` for every one of them. A type stated in
  both the EQ and SSH graphs is still one object.
- **The vocabulary** is read from the schema graphs. With none in the layout, it
  is read from the model graphs.
- **Loading an object's values** reads every named graph with `GRAPH ?g`. Each
  value keeps the graph it came from, and values from graphs outside the layout,
  such as an older revision kept beside it, are dropped as they are read.

A layout's graphs are its whole view of the store. A graph added to the store
later is not read until a new repository discovers it.

## Where a change goes

Each change goes to a named graph, with an explicit `GRAPH <g>` and never
`WITH`:

| Change | Goes to |
| --- | --- |
| an edited value | the graph that held the old value: the old one is removed there and the new one added there |
| a new value of a field the object had no value for | the graph of the profile whose vocabulary declares the field |
| a field several profiles declare | the first of them in CGMES order (EQ, TP, SSH, SV, GL, OP) that the layout has a graph for |
| a new object's `rdf:type` | every graph that receives one of its values, as each profile's file types the object; with none, the graph of the profile that declares the class |
| a deleted object | removed from every model graph |
| anything | never a schema graph |

Flipping a breaker read from the layout above sends one request:

```sparql
DELETE DATA { GRAPH <cgmes:model:SSH> { <urn:uuid:brk-1> cim:Switch.open "false" . } } ;
INSERT DATA { GRAPH <cgmes:model:SSH> { <urn:uuid:brk-1> cim:Switch.open "true" . } }
```

Which profile declares a field is read from the vocabularies once, the first
time a commit needs it (see [CGMES profiles](profiles.md)).

### Values no profile owns

A new value has no graph to go to when no profile's vocabulary declares its
field, or when the profile that does has no model graph in the layout (an
SSH-only field, in a layout with EQ and TP graphs). Without `unowned=` in the
layout, `commit()` raises `UnownedPredicateError` before sending anything. The
error names the field and the model graphs. With `unowned=<graph IRI>`, such
values go to that graph.

### Writing without a layout

A repository with no layout that commits to a store with named graphs emits a
`NamedGraphWarning`, once, on its first commit. The warning names one of the
store's graphs and the setting that fixes it. A store without named graphs
is not bothered. The check is one query that returns at most one row.

## The backend

Named-graph writes need a backend with an `apply` method, which sends a whole
commit as one SPARQL update: `GraphDBBackend`, `FusekiBackend`,
`OxigraphServerBackend` and the embedded `OxigraphBackend` have one. A layout on a backend without it, such as
`InMemoryGraphBackend`, makes `commit()` raise `TypeError`. See
[Writing a backend](../internals/backend-protocol.md).

## From files to graphs and back

The [Oxigraph backends](backends.md#oxigraph) load a CGMES exchange into this
layout, and export it again. Each file goes to the graph of the profile its
header states, so there is nothing to name:

```python
import tempfile

from lazycim import L
from lazycim.demo import load_nordic44

repo = load_nordic44(backend="oxigraph")
assert repo.graphs is not None
assert sorted(repo.graphs.model) == ["DL", "EQ", "GL", "SSH", "SV", "TP"]

breaker = repo.query(L.Breakers).first()
breaker.open = not breaker.open
repo.commit()

# The new value replaced the old one in the graph that held it.
open_in = repo.db.execute(
    "SELECT ?g WHERE { GRAPH ?g { <%s> <http://iec.ch/TC57/CIM100#Switch.open> ?o } }"
    % breaker.uri
)["results"]["bindings"]
assert [row["g"]["value"] for row in open_in] == ["cgmes:model:SSH"]

# Export puts the change back in the file of the graph it is in, and writes the
# other four exactly as they were loaded.
with tempfile.TemporaryDirectory() as target:
    report = repo.export(target)
    assert [changed.source.name for changed in report.changed] == [
        "Nordic44-HV_SSH.xml"
    ]
```

A store the client did not fill, such as a server another process loaded, has no
files to put things back in. Export then writes one file per profile graph, with
the model header the graph holds. See [Exporting](exporting.md).

## What it costs

`graphs=None` adds nothing. A layout adds at most the query that lists the graph
names. Every other query keeps its count; only its text changes.

Measured against Oxigraph 0.5 over HTTP, on a store of 474,000 quads (twenty
copies of Nordic44, each profile and vocabulary in its own graph), with
`graphs="discover"`, the fastest of five runs, over several sessions:

| | Union default graph | Plain default graph |
| --- | --- | --- |
| First query (discovery included) | 53–78 ms, 4 queries | 101–121 ms, 4 queries |
| `.all()` on 1,360 lines | 0.8–1.0 s | 1.6–2.4 s |
| Flip one breaker and commit | 1 request, 4 ms | 1 request, 3 ms |

Without a layout, on the union server, the first query took 50–57 ms and
`.all()` 0.6–1.0 s. The full figures are in `benchmarks/results/ns-graphs-named.md`. Without the union, a query over several merged graphs costs
Oxigraph more, which shows on the query that finds the objects pointing at
those being loaded.

→ [Namespaces](namespaces.md) · [Creating and editing](writing.md) ·
[Backends](backends.md) · [The write path](../internals/write-path.md)
