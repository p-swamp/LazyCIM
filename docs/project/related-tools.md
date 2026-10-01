<!--
  REVISE WITH PROFILE-AWARE EXPORT.
  The "CGMES export" and "Per-profile CGMES export" rows state that LazyCIM
  cannot write a profile set, as do guide/exporting.md and guide/profiles.md.
  When `serialize_profiles()` lands, update all three together.
-->

# Related tools

Working with CIM and CGMES involves several separate jobs. You navigate and
edit the model, exchange files, manage headers and DifferenceSets, pull out
tables, validate against SHACL, and hand the network to a simulator. No single
tool does all of these, and most of the tools below are best used together.

This page places LazyCIM among them and is explicit about what LazyCIM does
**not** do.

!!! note "Snapshot of 2026-10-01"
    Every fact here was checked against the project's source repository and
    PyPI page on that date. The code examples were checked against each
    tool's current source, and all but CIM-Graph's and CIMpy's were run on
    CGMES test data. Projects move, so confirm a specific row with the
    project before you depend on it. The links are under [Sources](#sources).

**Legend:** :material-check:{ .cmp-yes title="Yes" } yes ·
:material-circle-half-full:{ .cmp-part title="Partial" } partial or
indirect · :material-close:{ .cmp-no title="No" } no

---

## At a glance { #at-a-glance }

Which jobs each tool covers:

<div class="cmp-table" markdown>

| Tool | Object API | On a store / DB | Tables | CGMES export | Headers & DifferenceSets | SHACL | Simulation |
| --- | :---: | :---: | :---: | :---: | :---: | :---: | :---: |
| **LazyCIM** | :material-check:{ .cmp-yes } | :material-check:{ .cmp-yes } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } |
| CIM-Graph | :material-check:{ .cmp-yes } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-circle-half-full:{ .cmp-part } | :material-circle-half-full:{ .cmp-part } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } |
| CIMpy | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } |
| PyCGMES | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-circle-half-full:{ .cmp-part } | :material-close:{ .cmp-no } |
| cimpyorm | :material-check:{ .cmp-yes } | :material-circle-half-full:{ .cmp-part } | :material-close:{ .cmp-no } | :material-circle-half-full:{ .cmp-part } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } |
| PyCIM | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } |
| KGraphPy | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-check:{ .cmp-yes } | :material-circle-half-full:{ .cmp-part } | :material-close:{ .cmp-no } |
| KGVerifyPy | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } |
| cimsparql | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } |
| triplets | :material-close:{ .cmp-no } | :material-circle-half-full:{ .cmp-part } | :material-check:{ .cmp-yes } | :material-check:{ .cmp-yes } | :material-circle-half-full:{ .cmp-part } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } |
| pypowsybl | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-check:{ .cmp-yes } | :material-circle-half-full:{ .cmp-part } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } |
| pandapower `cim2pp` | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } |
| cgmes2pgm_converter | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } |

</div>

What the partial marks mean:

- **CIM-Graph:** it writes XML and JSON-LD and handles DifferenceSets, but a
  per-profile CGMES export is not confirmed.
- **PyCGMES:** it ships SHACL shapes but runs no validator.
- **cimpyorm:** it works on a relational database, not a triplestore, and its
  profile export supports only a limited header.
- **KGraphPy:** it validates by handing off to KGVerifyPy.
- **triplets:** it can query through DuckDB or Oxigraph, and it diffs models
  but does not write DifferenceSet files.
- **pypowsybl:** it writes headers on export and applies SSH/SV updates
  incrementally, but has no DifferenceSets.

## The projects { #landscape }

<div class="cmp-table" markdown>

| Tool | Maintainer | Latest release | Licence | Activity | Install |
| --- | --- | --- | --- | --- | --- |
| **LazyCIM** | p-SWAMP / LF Energy | 0.1.0 (alpha) | Apache-2.0 | Active | `LazyCIM` |
| [CIM-Graph](https://github.com/PNNL-CIM-Tools/CIM-Graph) | PNNL | 0.5.0a12 (2026-08) | BSD-3 | Active | `cim-graph` |
| [CIMpy](https://github.com/sogno-platform/cimpy) | SOGNO / RWTH ACS | 1.1.0 on PyPI (2024-06), v1.2.0 on GitHub | Apache-2.0 | Slow | `cimpy` |
| [PyCGMES](https://github.com/alliander-opensource/pycgmes) | Alliander | 2.0.6 (2025-09) | Apache-2.0 | Low | `pycgmes` |
| [cimpyorm](https://github.com/RWTH-IAEW/cimpyorm) | RWTH IAEW | 0.10.1 (2023-10) | BSD-3 | Dormant | `cimpyorm` |
| [PyCIM](https://github.com/rwl/PyCIM) | R. Lincoln | 15.15.0 (2017) | MIT | Deprecated | `PyCIM` |
| [KGraphPy](https://github.com/statnett/KGraphPy) | Statnett | none yet (0.2.3 in source) | Apache-2.0 | Active, early | from GitHub |
| [KGVerifyPy](https://github.com/statnett/KGVerifyPy) | Statnett | none yet | Apache-2.0 | Active, early | from GitHub |
| [cimsparql](https://github.com/statnett/cimsparql) | Statnett | 9.16.0 (2026-08) | MIT | Active, mature | `cimsparql` |
| [triplets](https://github.com/Haigutus/triplets) | K. Vilgo | 0.2.0 (2026-08) | MIT | Active | `triplets` |
| [pypowsybl](https://github.com/powsybl/pypowsybl) | LF Energy PowSyBl | 1.16.1 (2026-07) | MPL-2.0 | Active, mature | `pypowsybl` |
| [pandapower](https://github.com/e2nIEE/pandapower) `cim2pp` | e2n / Fraunhofer IEE | 3.5.5 (2026-09) | BSD-3 | Active, mature | `pandapower[converter]` |
| [cgmes2pgm_converter](https://github.com/SOPTIM/cgmes2pgm_converter) | SOPTIM | 0.4.3 (2025-11) | Apache-2.0 | Active | `cgmes2pgm-converter` |

</div>

---

## The same task in each tool { #same-task }

The task is to find the AC lines whose name contains `ARENDAL` and get their
name and resistance as a DataFrame. Comparing the code shows how each tool
thinks about a model. Only the LazyCIM tab is executed by this repository's
test suite.

=== "LazyCIM"

    ```python
    from lazycim import F, L
    from lazycim.demo import load_nordic44

    repo = load_nordic44()

    df = (
        repo.query(L.ACLineSegments)
        .where(F.name.contains("ARENDAL"))
        .to_dataframe(name=F.name, r=F.r)
    )

    assert len(df) == 4
    ```

    The filter is compiled to SPARQL and runs in the store. The same code
    runs against GraphDB by swapping the backend.

=== "CIM-Graph"

    ```py
    import os
    os.environ["CIMG_CIM_PROFILE"] = "cgmes_3_0_0"   # generated profile module

    from cimgraph.databases import XMLFile
    from cimgraph.models import FeederModel

    file = XMLFile(filename=["EQ.xml", "TP.xml", "SSH.xml"])
    network = FeederModel(container=None, connection=file)
    cim = network.cim

    network.get_all_edges(cim.ACLineSegment)        # load this class's attributes
    rows = [(line.name, line.r) for line in network.list_by_class(cim.ACLineSegment)
            if "ARENDAL" in (line.name or "")]
    ```

    Filtering happens in Python, after `get_all_edges()` has loaded a class.
    With a database connection, swap `XMLFile` for `GraphDBConnection` or
    `BlazegraphConnection`.

=== "CIMpy"

    ```py
    import cimpy

    result = cimpy.cim_import(["EQ.xml", "TP.xml", "SSH.xml", "SV.xml"], "cgmes_v2_4_15")
    lines = [o for o in result["topology"].values()
             if type(o).__name__ == "ACLineSegment" and "ARENDAL" in o.name]
    rows = [(line.name, line.r) for line in lines]

    cimpy.cim_export(result, "edited", "cgmes_v2_4_15", ["EQ", "TP", "SSH", "SV"])
    ```

    The whole model is loaded into a dict keyed by mRID. CIMpy supports CGMES
    2.4.15 only. The last line writes one file per profile, which LazyCIM
    cannot do.

=== "cimsparql"

    ```py
    from cimsparql.graphdb import ServiceConfig
    from cimsparql.model import get_single_client_model

    model = get_single_client_model(
        ServiceConfig(server="127.0.0.1:7200", repo="nordic44", protocol="http")
    )
    df = model.ac_lines()                                # index = mRID
    df = df[df["name"].str.contains("ARENDAL")][["name", "r"]]
    ```

    `ac_lines()` is a curated, typed query whose columns include `r`, `x`,
    `b`, `rate` and both connectivity nodes. Its templates use the CIM16
    namespace, so the data must be CGMES 2.4.15. The query also skips lines
    that lack two connectivity nodes, a substation or a region.

=== "triplets"

    ```py
    import pandas as pd
    import triplets  # registers pd.read_RDF

    data = pd.read_RDF(["Nordic44.zip"])                 # long ID / KEY / VALUE table
    lines = data.type_tableview("ACLineSegment")         # pivot one class to columns
    df = lines[lines["IdentifiedObject.name"].str.contains("ARENDAL", na=False)]
    df = df[["IdentifiedObject.name", "ACLineSegment.r"]]
    ```

    No schema is involved, so any CIM version parses. Columns are named after
    the RDF predicates.

=== "KGraphPy"

    ```py
    from kgraphpy.utilities import load_graphs_from_cimxml

    processor = load_graphs_from_cimxml(["EQ.xml"])[0]   # one CIMProcessor per file
    rows = processor.graph.query("""
        PREFIX cim: <http://iec.ch/TC57/CIM100#>
        SELECT ?name ?r WHERE {
            ?line a cim:ACLineSegment ; cim:IdentifiedObject.name ?name ;
                  cim:ACLineSegment.r ?r .
            FILTER(CONTAINS(?name, "ARENDAL"))
        }""")

    processor.extract_header()
    processor.to_file("EQ_out.xml", format="cimxml", qualifier="urn")
    ```

    You write SPARQL yourself, over an rdflib graph. The last two lines
    re-serialise the file as CIMXML with its model header, which LazyCIM does
    not do.

=== "pypowsybl"

    ```py
    import pypowsybl as pp

    network = pp.network.load("Nordic44.zip")            # CGMES → IIDM
    lines = network.get_lines(attributes=["name", "r"])  # index = CGMES id
    df = lines[lines["name"].str.contains("ARENDAL")]
    ```

    This gives you a simulation model, not the CIM graph. Lines to the
    boundary become dangling or tie lines and are not returned by
    `get_lines()`.

=== "pandapower"

    ```py
    from pandapower.converter.cim import from_cim as cim2pp

    net = cim2pp.from_cim(file_list=["Nordic44.zip"], cgmes_version="3.0")
    lines = net.line[net.line["name"].str.contains("ARENDAL", na=False)]
    df = lines.assign(r=lines.r_ohm_per_km * lines.length_km)[["name", "r", "origin_id"]]
    ```

    The result is a pandapower network. Line impedance is stored per km, and
    `origin_id` holds the CGMES `rdf:ID`.

---

## Object and graph APIs { #object-apis }

These tools are the closest alternatives to LazyCIM: each gives you CIM
objects rather than triples or tables.

<div class="cmp-table" markdown>

| Feature | LazyCIM | CIM-Graph | CIMpy | PyCGMES | cimpyorm | PyCIM |
| --- | --- | --- | --- | --- | --- | --- |
| **Classes come from** | RDFS in the store, at runtime | Generated dataclass modules | CIMgen | CIMgen ("modernpython") | RDFS, at runtime, into SQL tables | Pre-generated |
| **Code generation** | :material-close:{ .cmp-no } none | :material-circle-half-full:{ .cmp-part } common profiles bundled | :material-circle-half-full:{ .cmp-part } 2.4.15 bundled | :material-circle-half-full:{ .cmp-part } 3.0 bundled | :material-close:{ .cmp-no } none | :material-circle-half-full:{ .cmp-part } bundled |
| **CIM versions** | Any RDFS you load | CGMES 3.0, CIM16/17/18, CIMHub | CGMES 2.4.15 | CGMES 3.0 | CGMES 2.4.15, others via RDFS | CIM14, CIM15 |
| **Custom extensions** | :material-check:{ .cmp-yes } load the RDFS | :material-circle-half-full:{ .cmp-part } generate a profile | :material-circle-half-full:{ .cmp-part } regenerate | :material-check:{ .cmp-yes } subclass | :material-check:{ .cmp-yes } load the RDFS | :material-close:{ .cmp-no } |
| **Object type** | Pydantic models | dataclasses | plain classes | Pydantic v2 dataclasses | SQLAlchemy ORM | plain classes |
| **Associations** | lazy references | references, filled per class | references | mRID strings | ORM relationships | bidirectional references |
| **Lazy loading** | :material-check:{ .cmp-yes } per attribute, batched | :material-check:{ .cmp-yes } per class | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } SQLAlchemy | :material-close:{ .cmp-no } |
| **Storage** | rdflib, GraphDB, any SPARQL endpoint via a small backend | Blazegraph, GraphDB, SPARQL, rdflib/Oxigraph, Neo4j, GridAPPS-D, files | memory | memory | SQLite, MySQL | memory |
| **Filtering** | `F` expressions → SPARQL | Python, or raw SPARQL/Cypher | Python | Python | SQLAlchemy | Python |
| **Write back** | :material-check:{ .cmp-yes } `status()`, `commit()`, `rollback()` | :material-check:{ .cmp-yes } `upload()` | :material-circle-half-full:{ .cmp-part } re-export | :material-circle-half-full:{ .cmp-part } re-export | :material-check:{ .cmp-yes } ORM session | :material-circle-half-full:{ .cmp-part } re-export |
| **DataFrames** | :material-check:{ .cmp-yes } `to_dataframe()` | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } |
| **Reads CIM RDF/XML** | :material-check:{ .cmp-yes } any rdflib format | :material-check:{ .cmp-yes } plus JSON-LD, `.cimx` | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-check:{ .cmp-yes } |
| **Per-profile CGMES export** | :material-close:{ .cmp-no } one merged graph | :material-circle-half-full:{ .cmp-part } not confirmed | :material-check:{ .cmp-yes } `md:FullModel` | :material-check:{ .cmp-yes } `md:FullModel` | :material-circle-half-full:{ .cmp-part } limited header | :material-close:{ .cmp-no } |
| **DifferenceSets** | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } |
| **Topology helpers** | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } feeder, node-breaker, bus-branch, areas | :material-circle-half-full:{ .cmp-part } node-breaker → bus-branch | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } |

</div>

### LazyCIM vs. CIM-Graph

CIM-Graph is the closest relative. Both put an object API over a graph store,
both load on demand, and both write changes back. They differ in where the
schema comes from and in what they build on top of it:

- **Schema.** LazyCIM reads `rdfs:subClassOf`, `rdfs:domain` and `rdfs:range`
  from the ontology already in the store (see
  [Schema discovery](../internals/schema.md)), so a custom extension needs
  nothing more than its RDFS. CIM-Graph uses generated dataclass modules. It
  ships many of them, and since 0.5 it can merge several at runtime.
- **Querying.** LazyCIM compiles `F` expressions, including paths across
  associations, into one SPARQL query, and it batches collection loads (see
  [Performance](../guide/performance.md)). CIM-Graph loads a whole class with
  `get_all_edges()` and leaves filtering to Python, or to raw SPARQL or
  Cypher.
- **Breadth.** CIM-Graph supports more stores, including Neo4j and
  GridAPPS-D. It also has DifferenceSets and distribution-oriented model
  containers such as feeders and switching areas. LazyCIM has neither. Note
  that CIM-Graph's MySQL connector exists in the source but is incomplete and
  not exported.
- **Tables.** LazyCIM projects queries to pandas, with columns that follow
  association paths. CIM-Graph does not depend on pandas.

### LazyCIM vs. CIMpy, PyCGMES and PyCIM

These tools give you generated classes:

- **PyCIM** is deprecated in favour of CIMpy.
- **CIMpy** and **PyCGMES** are both generated by
  [CIMgen](https://github.com/sogno-platform/cimgen). CIMpy covers CGMES
  2.4.15. PyCGMES covers CGMES 3.0 but has no RDF/XML parser yet.

Their strength is the one LazyCIM lacks today: **writing a conformant CGMES
profile set**, one file per profile, each with its own header. LazyCIM's
`serialize()` writes a single merged graph (see [Exporting](../guide/exporting.md) and
[CGMES profiles](../guide/profiles.md)). If your workflow ends by handing a valid
EQ/TP/SSH/SV set to another tool, that last step belongs to one of them, or
to KGraphPy, triplets or pypowsybl.

### LazyCIM vs. cimpyorm

cimpyorm turns a CGMES dataset into relational tables and gives you
SQLAlchemy. LazyCIM keeps the data as RDF, with URIs and the ontology in the
store, and compiles queries to SPARQL instead of SQL. cimpyorm has had no
release since 2023.

---

## RDF DataOps, validation and tables { #dataops }

These tools work on triples or tables rather than objects. Most of them are
complementary to LazyCIM, not alternatives.

<div class="cmp-table" markdown>

| Feature | KGraphPy | KGVerifyPy | cimsparql | triplets |
| --- | --- | --- | --- | --- |
| **Data as** | `CIMGraph` (an rdflib `Graph`) | rdflib graphs | typed DataFrames | long `ID / KEY / VALUE` table (pandas, Polars, DuckDB) |
| **Schema needed** | none | SHACL shapes, optional RDFS (inference with owlrl) | hand-written SPARQL templates (CIM16) | none to parse; RDF maps to export |
| **Storage** | rdflib stores, GraphDB via rdflib | memory | GraphDB, Blazegraph, RDF4J, pyoxigraph | memory, DuckDB |
| **Querying** | SPARQL 1.1 | SPARQL inside pySHACL | SPARQL SELECT/UPDATE → DataFrames | pandas, SPARQL (qlever/oxigraph/rdflib), SQL |
| **CIMXML read/write** | :material-check:{ .cmp-yes } own serializer | :material-circle-half-full:{ .cmp-part } read | :material-circle-half-full:{ .cmp-part } upload to store | :material-check:{ .cmp-yes } |
| **Headers & bundles** | :material-check:{ .cmp-yes } `md:FullModel` ↔ `dcat:Dataset`, zips | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } per instance or zipped |
| **DifferenceSets** | :material-check:{ .cmp-yes } create, parse, apply | :material-close:{ .cmp-no } | :material-close:{ .cmp-no } | :material-circle-half-full:{ .cmp-part } diffs, no DifferenceSet file |
| **SHACL** | :material-circle-half-full:{ .cmp-part } via KGVerifyPy | :material-check:{ .cmp-yes } pySHACL, CSV/Excel reports | :material-close:{ .cmp-no } | :material-check:{ .cmp-yes } pySHACL, DataFrame or SARIF |
| **Editing** | graph edits, namespace and UUID rewriting | :material-close:{ .cmp-no } | raw SPARQL Update | triplet updates, then re-export |

</div>

How they relate to LazyCIM:

- **KGraphPy** is one of LazyCIM's backends: `lazycim[kgraphpy]`, which
  canonicalises URIs to `urn:uuid:` on load (see
  [Backends](../guide/backends.md#kgraphpy)). It is also the natural tool for what
  LazyCIM leaves out, namely headers, profile bundles and DifferenceSets.
- **KGVerifyPy** runs in LazyCIM's integration tests. A model that passes
  SHACL before LazyCIM reads, edits and commits it must still pass afterwards
  (see [Testing](testing.md)). LazyCIM does no SHACL validation of
  its own.
- **cimsparql** overlaps with `to_dataframe()`. It offers curated, typed
  queries aimed at power-flow input data. LazyCIM's projections are ad hoc:
  you pick the columns, and the classes come from whatever ontology is
  loaded. Both can work against the same GraphDB repository.
- **triplets** works table first. It is fast, does not depend on the CIM
  version, and is good for diffs and bulk edits. It also exports CGMES XML
  with headers.

---

## Conversion into simulation tools { #simulators }

These tools do not keep the CIM model. They translate it into their own
network model for computation.

<div class="cmp-table" markdown>

| | pypowsybl | pandapower `cim2pp` | cgmes2pgm_converter |
| --- | --- | --- | --- |
| **Input** | CGMES 2.4.15 and 3.0: folders, zips, boundary sets, IGMs into a CGM | CGMES 2.4.15, 3.0 and LTDS: XML or zips | CGMES 2.4 and 3.0, read from a SPARQL endpoint |
| **Target model** | PowSyBl IIDM | pandapower tables | power-grid-model |
| **CGMES export** | :material-check:{ .cmp-yes } EQ, TP, SSH, SV with headers and dependencies | :material-close:{ .cmp-no } not in open source | :material-close:{ .cmp-no } |
| **Incremental SSH/SV** | :material-check:{ .cmp-yes } `network.update()` | :material-close:{ .cmp-no } | – |
| **Computation** | load flow, security and sensitivity analysis | power flow, OPF, short circuit, state estimation | state estimation, power flow |

</div>

None of these replaces LazyCIM. A common pattern is to explore or edit the
graph with LazyCIM, export it, and hand it to one of them to compute.

---

## Schema and profile tooling { #schema-tooling }

These tools produce or define the schemas that everything above consumes:

- **[CIMgen](https://github.com/sogno-platform/cimgen)** (SOGNO) generates
  Python, C++, Java and JavaScript classes from CGMES RDFS (2.4.13, 2.4.15
  and 3.0). It is the source of CIMpy, PyCGMES and the C++
  [libcimpp](https://github.com/sogno-platform/libcimpp).
- **[CIMTool](https://github.com/cimug-org/cimtool)** (CIMug) is a Java
  desktop tool and CLI. It builds profiles from the CIM UML and generates
  RDFS, SHACL, OWL, XSD, JSON Schema and LinkML.
- **[ENTSO-E Application Profiles Library](https://github.com/entsoe/application-profiles-library)**
  holds the official CGMES 3.0 RDFS and SHACL. KGVerifyPy and pycgmes-shacl
  use it, and so does LazyCIM's schema discovery.
- **[LinkML](https://linkml.io)** is a YAML schema language with generators
  for Pydantic, SHACL, SQL and more.
    - Netbeheer Nederland publishes CIM17/18 as LinkML
      ([tc57cim](https://github.com/Netbeheer-Nederland/tc57cim)).
    - Statnett's [PowerSystemPy](https://github.com/statnett/PowerSystemPy)
      experiments with a LinkML-generated SDK.
    - LinkML is *schema first*: you compile classes before use. LazyCIM is
      *graph first*: it reads the schema that is already in the store.
- **[OpenCGMES](https://github.com/SOPTIM/OpenCGMES)** and
  **[RDFArchitect](https://github.com/SOPTIM/RDFArchitect)** (SOPTIM, Java)
  provide a CIMXML parser for Jena, vocabulary checks for SPARQL and SHACL,
  and an RDFS/SHACL editor.

Also worth knowing:

- **[CIMHub](https://github.com/GRIDAPPSD/CIMHub)** (PNNL) converts
  distribution models between CIM, OpenDSS and GridLAB-D.
- **[Zepben EWB SDK](https://github.com/zepben/evolve-sdk-python)**
  (`zepben.ewb`, formerly `zepben.evolve`) is a CIM-derived network model and
  tracing SDK for Zepben's servers. It has no CGMES XML input or output.
- **power-grid-model-io** has no CGMES converter of its own. Use
  `cgmes2pgm_converter` instead.

---

## Choosing { #choosing }

| If you need to… | Use |
| --- | --- |
| Query, navigate and edit a model in a triplestore as Python objects, without code generation, with output to pandas | **LazyCIM** |
| Work with feeders or switching areas, use Neo4j or GridAPPS-D, or handle DifferenceSets in an object API | **CIM-Graph** |
| Round-trip CGMES 2.4.15 files with generated classes | **CIMpy** |
| Use typed Pydantic classes for CGMES 3.0 in your own code | **PyCGMES** |
| Manage headers, profile bundles and DifferenceSets on RDF | **KGraphPy** |
| Validate against CGMES SHACL shapes | **KGVerifyPy**, or triplets' `[validation]` extra |
| Get standard power-flow tables out of a CGMES 2.4.15 triplestore | **cimsparql** |
| Process large CGMES file sets as tables, diff them, or export them with headers | **triplets** |
| Run load flow or security analysis, or export a conformant CGMES set | **pypowsybl** |
| Run studies in pandapower | **pandapower `cim2pp`** |
| Define profiles or generate schemas | **CIMTool**, **CIMgen**, **LinkML** |

### Using them with LazyCIM { #together }

A typical pipeline puts LazyCIM between the Statnett tools:

```mermaid
flowchart LR
    F["CGMES files"] -->|"KGraphPy<br/>load · canonicalise UUIDs"| G[("RDF store<br/>rdflib / GraphDB")]
    G -->|"KGVerifyPy"| V["SHACL report"]
    G <-->|"LazyCIM<br/>query · navigate · edit · commit"| U["Python / pandas"]
    G -->|"KGraphPy<br/>headers · bundles · DifferenceSets"| O["CGMES output"]
    O -->|"pypowsybl / pandapower"| S["Simulation"]
```

LazyCIM is the interactive layer in the middle. Loading, packaging,
validation and simulation stay with the tools built for them.

---

## Sources { #sources }

??? info "Where each fact comes from (checked 2026-10-01)"

    | Tool | Repository | Package / docs |
    | --- | --- | --- |
    | CIM-Graph | [PNNL-CIM-Tools/CIM-Graph](https://github.com/PNNL-CIM-Tools/CIM-Graph) | [PyPI `cim-graph`](https://pypi.org/project/cim-graph/) |
    | CIMpy | [sogno-platform/cimpy](https://github.com/sogno-platform/cimpy) | [PyPI `cimpy`](https://pypi.org/project/cimpy/) |
    | CIMgen | [sogno-platform/cimgen](https://github.com/sogno-platform/cimgen) | – |
    | PyCGMES | [alliander-opensource/pycgmes](https://github.com/alliander-opensource/pycgmes) | [PyPI `pycgmes`](https://pypi.org/project/pycgmes/) |
    | cimpyorm | [RWTH-IAEW/cimpyorm](https://github.com/RWTH-IAEW/cimpyorm) | [cimpyorm.readthedocs.io](https://cimpyorm.readthedocs.io) |
    | PyCIM | [rwl/PyCIM](https://github.com/rwl/PyCIM) | [PyPI `PyCIM`](https://pypi.org/project/PyCIM/) |
    | KGraphPy | [statnett/KGraphPy](https://github.com/statnett/KGraphPy) | – |
    | KGVerifyPy | [statnett/KGVerifyPy](https://github.com/statnett/KGVerifyPy) | – |
    | cimsparql | [statnett/cimsparql](https://github.com/statnett/cimsparql) | [PyPI `cimsparql`](https://pypi.org/project/cimsparql/) |
    | triplets | [Haigutus/triplets](https://github.com/Haigutus/triplets) | [PyPI `triplets`](https://pypi.org/project/triplets/) |
    | pypowsybl | [powsybl/pypowsybl](https://github.com/powsybl/pypowsybl) | [CGMES import](https://powsybl.readthedocs.io/projects/powsybl-core/en/latest/grid_exchange_formats/cgmes/import.html), [export](https://powsybl.readthedocs.io/projects/powsybl-core/en/latest/grid_exchange_formats/cgmes/export.html) |
    | pandapower | [e2nIEE/pandapower](https://github.com/e2nIEE/pandapower) | [CGMES converter](https://pandapower.readthedocs.io/en/latest/converter/cgmes.html) |
    | cgmes2pgm_converter | [SOPTIM/cgmes2pgm_converter](https://github.com/SOPTIM/cgmes2pgm_converter) | – |
    | CIMTool | [cimug-org/cimtool](https://github.com/cimug-org/cimtool) | – |
    | ENTSO-E profiles | [entsoe/application-profiles-library](https://github.com/entsoe/application-profiles-library) | – |
    | LinkML / tc57cim | [Netbeheer-Nederland/tc57cim](https://github.com/Netbeheer-Nederland/tc57cim) | [linkml.io](https://linkml.io) |

    If something here is out of date, please open an issue or a pull
    request.

*[CIM]: Common Information Model (IEC 61970 / 61968)
*[CGMES]: Common Grid Model Exchange Standard
*[SHACL]: Shapes Constraint Language
*[RDFS]: RDF Schema
*[IIDM]: iTesla Internal Data Model (PowSyBl's network model)
*[IGM]: Individual Grid Model
*[CGM]: Common Grid Model
*[SSH]: Steady State Hypothesis profile
*[SV]: State Variables profile
*[EQ]: Equipment profile
*[TP]: Topology profile
