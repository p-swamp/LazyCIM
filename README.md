# LazyCIM

[![Docs](https://github.com/p-swamp/LazyCIM/actions/workflows/docs.yml/badge.svg)](https://p-swamp.github.io/LazyCIM)
[![CI](https://github.com/p-swamp/LazyCIM/actions/workflows/ci.yml/badge.svg?branch=main)](https://github.com/p-swamp/LazyCIM/actions/workflows/ci.yml)
[![PyPI version](https://img.shields.io/pypi/v/LazyCIM.svg)](https://pypi.org/project/LazyCIM/)
[![Python versions](https://img.shields.io/pypi/pyversions/LazyCIM.svg)](https://pypi.org/project/LazyCIM/)
[![License](https://img.shields.io/pypi/l/LazyCIM.svg)](https://github.com/p-swamp/LazyCIM/blob/main/LICENSE)
[![Downloads](https://img.shields.io/pypi/dm/LazyCIM.svg)](https://pypi.org/project/LazyCIM/)
[![Ruff](https://img.shields.io/endpoint?url=https://raw.githubusercontent.com/astral-sh/ruff/main/assets/badge/v2.json)](https://github.com/astral-sh/ruff)

**LazyCIM is a Python library for querying, navigating, and editing CIM/CGMES models as native Python objects. Think SQLAlchemy for CIM knowledge graphs.**

Built on top of RDF knowledge graphs, LazyCIM provides a modern, ontology-driven API that lets users work with power system models without writing SPARQL or generating Python classes from CIM schemas.

## Features

- 🔍 Expressive query API
- 🧠 Dynamic CIM classes discovered from the ontology in Pydantic Models
- ⚡ Lazy loading of objects and relationships
- ⏱️ Per-field cache expiry for live triplestores, by class or CGMES profile
- 📊 Direct export to pandas DataFrames
- ✏️ Creation and modification of CIM objects
- 🔄 Change tracking and commits
- 📤 Write back to the original CGMES profile files, changing only the edited lines
- 🌐 Multiple backends with SPARQL support (RDFLib, GraphDB, Oxigraph, ...)
- 🗄️ [Oxigraph](https://p-swamp.github.io/LazyCIM/guide/backends/#oxigraph): an embedded store that loads each CGMES profile into its own named graph and exports back, and an HTTP client for an Oxigraph server
- 🧩 [Named graphs](https://p-swamp.github.io/LazyCIM/guide/named-graphs/): read and write a store that keeps data in several graphs (`graphs=` layouts)
- 🏷️ [Namespaces and aliases](https://p-swamp.github.io/LazyCIM/guide/namespaces/): models that mix CIM and extension namespaces, and data stated under a different IRI than its ontology
- ⚙️ [Simulator export](https://p-swamp.github.io/LazyCIM/guide/simulation/): `lazycim.sim` exports a model to [TOPS](https://github.com/hallvar-h/TOPS) and refreshes it from live data
- 🗺️ [Drawing](https://p-swamp.github.io/LazyCIM/guide/drawing/): topology graphs, maps and single-line diagrams for papers, with results and notes on top (`pip install 'LazyCIM[viz]'`); see the [Nordic44](https://github.com/p-swamp/LazyCIM/blob/main/examples/Drawing%20Nordic44.ipynb) and [Svedala](https://github.com/p-swamp/LazyCIM/blob/main/examples/Drawing%20Svedala.ipynb) notebooks

## Install

```bash
pip install LazyCIM
```

## Try it

`lazycim.demo` ships four ready-made models, so there is nothing to set up.
The Nordic44 grid model, ENTSO-E's MicroGrid test model and ReliCapGrid's
Svedala — a grid with its Network Code datasets — are downloaded on first use;
`load_toy()` needs no network at all. For a guided tour of a grid and its
Network Codes, open [`examples/Svedala Grid.ipynb`](https://github.com/p-swamp/LazyCIM/blob/main/examples/Svedala%20Grid.ipynb).

```python
from lazycim import F, L
from lazycim.demo import load_nordic44

repo = load_nordic44()

assert repo.query(L.ACLineSegments).count() == 68
assert repo.query(L.Substations).count() == 44
```

The first query on Nordic44 emits a harmless `NamespaceAliasWarning`; the
[demo models page](https://p-swamp.github.io/LazyCIM/start/demo-data/#the-nordic44-model)
explains it and how to silence it.

Query CIM objects using Python expressions:

```python
lines = (
    repo.query(L.ACLineSegments)
    .where(F.name.contains("ARENDAL") & (F.normallyInService == True))
    .all()
)

assert len(lines) == 3
```

Nordic44 has four ARENDAL lines, but one carries no `normallyInService` value
at all. CGMES models are routinely partial like this, and a filter matches only
what is actually stated.

Navigate the model naturally. Relationships resolve only when you touch them:

```python
line = repo.query(L.ACLineSegments).where(F.name.contains("ARENDAL")).first()

for terminal in line.Terminals:
    print(terminal.ConnectivityNode.name)

assert len(line.Terminals) == 2
```

Export results directly to pandas:

```python
df = repo.query(L.ACLineSegments).to_dataframe(
    line_name=F.name,
    line_terminal1=F.Terminals[0].mRID,
    line_terminal2=F.Terminals[1].mRID,
    line_terminals=F.Terminals,
)
df["line_terminals"] = df["line_terminals"].apply(len)

assert len(df) == 68
assert set(df["line_terminals"]) == {2}
```

Create and edit CIM objects, then commit:

```python
analog = repo.L.Analog(name="PMU_ARENDAL_CurrentMagnitude")

substation = repo.query(L.Substations).where(F.name == "ARENDAL").first()
substation.name = "ARENDAL (renamed)"

assert repo.status().has_changes
repo.commit()

assert repo.query(L.Analogs).count() == 1
```

## Documentation

The full documentation covers a guided tour of the API, a technical account of
how the laziness, schema discovery and query compilation work, and a generated
API reference. It is available at [p-swamp.github.io/LazyCIM](https://p-swamp.github.io/LazyCIM)

## Philosophy

LazyCIM is designed around a simple idea:

> Work with CIM models as objects, not RDF triples.

The library uses the CIM ontology to discover classes and relationships dynamically, allowing it to adapt to different CIM and CGMES profiles without code generation.

## Development

This library was developed for the **p-SWAMP** project under the **Linux Foundation Energy** umbrella and is funded by **Statnett** and supported by the community.

Contributions are welcome. To contribute, please:

- Open a Pull Request (PR)
- Include appropriate tests for any new feature or bug fix
- Ensure that existing tests pass

Every example above is executed by the test suite (`uv run pytest -m docs`), so
they cannot drift from the code.

All contributors are expected to follow the Linux Foundation Code of Conduct:

- https://lfprojects.org/policies/code-of-conduct/

<p align="center">
<img
src="https://lfenergy.org/wp-content/uploads/sites/5/2025/12/pswamp-horizontal-color.png"
alt="p-SWAMP"
width="500"
/>
</p>
