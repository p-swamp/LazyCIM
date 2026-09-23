# LazyCIM

**LazyCIM is a Python library for querying, navigating, and editing CIM/CGMES models as native Python objects.**

Built on top of RDF knowledge graphs, LazyCIM provides a modern, ontology-driven API that lets users work with power system models without writing SPARQL or generating Python classes from CIM schemas.

Inspired by SQLAlchemy, LazyCIM combines expressive queries, lazy object navigation, and DataFrame integration to make CIM data easier to explore, analyse, and modify.

## Features

- 🔍 Expressive query API
- 🧠 Dynamic CIM classes discovered from the ontology in Pydantic Models
- ⚡ Lazy loading of objects and relationships
- 📊 Direct export to pandas DataFrames
- ✏️ Creation and modification of CIM objects
- 🔄 Change tracking and commits
- 🌐 Multiple backends with SPARQL support (RDFLib, GraphDB, ...)

## Example

Query CIM objects using Python expressions:

```python
lines = (
    repo_test.query(L.ACLineSegment)
    .where(F.name.contains("ARENDAL") & (F.normallyInService == True))
    .all()
)
```

Navigate the model naturally:

```python
line = repo.query(L.ACLineSegment).first()

for terminal in line.Terminals:
    print(terminal.ConnectivityNode.name)
```

Export results directly to pandas:

```python
df = repo_test.query(L.ACLineSegment).to_dataframe(
    line_name=F.name,
    line_length=F.length,
    line_terminal1=F.Terminals[0],
    line_terminal2=F.Terminals[1],
    line_terminal_nb=F.Terminals,
)
df["line_terminal_nb"] = df["line_terminal_nb"].apply(len)
```

Create and edit CIM objects:

```python
analog = L.Analog()
analog.name = "PMU_ARENDAL_CurrentMagnitude"

voltage_level = repo.query(L.VoltageLevel).where(F.name.contains("ARENDAL")).first()
voltage_level.add(analog)

repo.status()
repo.commit()
```

## Philosophy

LazyCIM is designed around a simple idea:

> Work with CIM models as objects, not RDF triples.

The library uses the CIM ontology to discover classes and relationships dynamically, allowing it to adapt to different CIM and CGMES profiles without code generation.

## Vision

LazyCIM aims to be the most intuitive way to work with CIM/CGMES data in Python, from network analysis and data science workflows to model validation and editing.

## Development

This library was developed within the **p-SWAMP** project under the **Linux Foundation Energy** umbrella and is funded by **Statnett** and supported by the community.

Contributions are welcome from the community. To contribute, please:

- Open a Pull Request (PR)
- Include appropriate tests for any new feature or bug fix
- Ensure that existing tests pass

All contributors are expected to follow the Linux Foundation Code of Conduct:

- https://lfprojects.org/policies/code-of-conduct/

<p align="center">
<img
src="https://lfenergy.org/wp-content/uploads/sites/5/2025/12/pswamp-horizontal-color.png"
alt="PSWAMP"
width="500"
/>
</p>

**Think SQLAlchemy for CIM knowledge graphs.**
