# LazyCIM

**Query, navigate and edit CIM/CGMES power system models as native Python objects.**

LazyCIM sits on top of an RDF knowledge graph and gives you an ontology-driven
API, so you work with a grid model without writing SPARQL and without
generating Python classes from a CIM schema. Think SQLAlchemy, for CIM.

```python
from lazycim import F, L
from lazycim.demo import load_nordic44

repo = load_nordic44()

lines = repo.query(L.ACLineSegments).where(F.name.contains("ARENDAL")).all()
for line in lines:
    print(line.name, "->", line.Terminals[0].ConnectivityNode.name)

assert len(lines) == 4
```

That example runs as written. Every Python block in this documentation is
executed by the test suite, against the same demo model you can load yourself.

---

## Start here

<div class="grid cards" markdown>

-   :material-download: **[Install](start/install.md)**

    One `pip install`, no extras needed to get going.

-   :material-rocket-launch: **[Quickstart](start/quickstart.md)**

    From nothing to your first query and DataFrame.

-   :material-compass: **[Tour of the API](start/tour.md)**

    Everything LazyCIM can do, in one scroll.

-   :material-cog: **[How it works](internals/architecture.md)**

    The laziness, the schema discovery, the query compiler.

</div>

---

## What it does

**Discovers classes from the ontology.** There is no generated code and no
hard-coded CIM class list. LazyCIM reads `rdfs:subClassOf`, `rdfs:domain` and
`rdfs:range` out of the graph and builds Pydantic models at runtime, so it
adapts to whichever CIM or CGMES profile you loaded.

**Loads as little as possible.** A relationship is a proxy until you touch it.
Counting a collection costs no query; iterating one costs a batch rather than
one query per element.

**Filters in the database.** `F` expressions compile to SPARQL, including
`EXISTS`, `UNION` and `COUNT` subqueries, so filtering happens in the store
rather than in Python.

**Projects to pandas.** Any query becomes a DataFrame, flattening relationships
to identifiers along the way.

**Tracks changes.** Edits, creations and deletions accumulate until you
`commit()`, which writes them in a handful of batched calls, or `rollback()`.

**Talks to several stores.** An in-memory rdflib graph for files and tests, a
GraphDB endpoint for production, an [Oxigraph](guide/backends.md#oxigraph)
store (embedded, or a client for a server), and a small Protocol if you need
another.

**Reads named graphs.** A store that keeps each CGMES profile in its own graph
is read and written through a `graphs=` layout, and the Oxigraph backend loads
and exports a CGMES exchange that way. See [Named graphs](guide/named-graphs.md).

**Handles mixed namespaces.** CIM, the European extension and the Network Codes
resolve by short name, and data stated under a different IRI than its ontology
is matched through an alias. See [Namespaces](guide/namespaces.md).

**Exports to a simulator.** `lazycim.sim` turns a model into
[TOPS](https://github.com/hallvar-h/TOPS) input and refreshes it from live data.
See [Simulation](guide/simulation.md).

---

## How it compares

LazyCIM is one tool among several. CIM-Graph, CIMpy, PyCGMES, cimsparql,
triplets, KGraphPy, pypowsybl and others each cover a different part of a CIM
workflow, and several of them cover jobs LazyCIM does not, such as writing a
conformant CGMES profile set. [Related tools](project/related-tools.md)
compares them feature by feature and shows the same task in each.

---

## Where it comes from

LazyCIM is developed for the **p-SWAMP** project, hosted by
[LF Energy](https://lfenergy.org/) and funded by
[Statnett](https://www.statnett.no/en/). It is Apache-2.0 licensed, and
contributions are welcome — see [Contributing](project/contributing.md).

!!! note "The demo data is licensed separately"

    The Nordic44 model these pages query is CC BY-NC-SA 4.0 and is downloaded
    on demand rather than shipped. See [Data licensing](project/data-licensing.md).
