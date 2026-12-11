# Install

LazyCIM needs **Python 3.12 or newer**.

```bash
pip install LazyCIM
```

That is enough to load CIM/XML files, query them, and work through the whole of
this documentation. The core dependencies are `rdflib`, `pydantic`, `pandas`
and `loguru`.

With [uv](https://docs.astral.sh/uv/):

```bash
uv add LazyCIM
```

## Optional extras

Extras exist for the backends and tooling that need more than the core.

| Extra | Install | What it adds |
| --- | --- | --- |
| `graphdb` | `pip install 'LazyCIM[graphdb]'` | [`GraphDBBackend`](../guide/backends.md#graphdb), for a remote SPARQL endpoint. Pulls in `requests`. |
| `fuseki` | `pip install 'LazyCIM[fuseki]'` | [`FusekiBackend`](../guide/backends.md#fuseki), for an Apache Jena Fuseki dataset. Pulls in `requests`. |
| `kgraphpy` | `pip install 'LazyCIM[kgraphpy]'` | [`KGraphPyBackend`](../guide/backends.md#kgraphpy), an alternative file loader that also canonicalises CIM UUIDs. |
| `oxigraph` | `pip install 'LazyCIM[oxigraph]'` | [`OxigraphBackend`](../guide/backends.md#oxigraph), an embedded Oxigraph store, and `OxigraphServerBackend`, a client for an Oxigraph server. Pulls in `pyoxigraph` and `requests`. |
| `tops` | `pip install 'LazyCIM[tops]'` | The [TOPS](https://github.com/hallvar-h/TOPS) simulator, which `lazycim.sim` exports to and the TOPS notebooks run. |
| `viz` | `pip install 'LazyCIM[viz]'` | [Drawing](../guide/drawing/index.md): topology graphs, maps and single-line diagrams as PDF, SVG, PNG, TikZ or HTML. Pulls in networkx, matplotlib and plotly, all pure Python. |
| `geo` | `pip install 'LazyCIM[geo]'` | Map projections and coordinate systems beyond the built-in ones for drawings on a map, such as `"EPSG:3035"`, and positions in a projected system drawn in another. Pulls in pyproj. |
| `validation` | `pip install 'LazyCIM[validation]'` | SHACL validation through KGVerifyPy. |
| `docs` | `pip install 'LazyCIM[docs]'` | Builds this site. |

!!! warning "`kgraphpy` and `validation` need a manual install"

    KGraphPy and KGVerifyPy are not published on PyPI, and the LazyCIM package
    on PyPI cannot point at their git repositories. Installing the extra alone
    will therefore fail. Install the dependency from GitHub first, then the
    extra:

    ```bash
    pip install 'kgraphpy @ git+https://github.com/statnett/KGraphPy.git'
    pip install 'LazyCIM[kgraphpy]'

    pip install 'kgverifypy @ git+https://github.com/statnett/KGVerifyPy.git'
    pip install 'LazyCIM[validation]'
    ```

    With uv, use `uv add 'kgraphpy @ git+https://github.com/statnett/KGraphPy.git'`
    (and likewise for `kgverifypy`). This needs git and network access to
    GitHub, which is why the default file backend,
    [`InMemoryGraphBackend`](../guide/backends.md#in-memory), uses plain rdflib and
    needs no extra at all.

## Check it worked

```python
import lazycim

assert lazycim.CIMRepository is not None
assert lazycim.InMemoryGraphBackend is not None
```

Then load a model that needs no files of your own:

```python
from lazycim import L
from lazycim.demo import load_toy

repo = load_toy()

assert repo.query(L.ACLineSegments).count() == 3
```

`load_toy()` builds a small model in memory — no network, no cache, nothing
downloaded. The larger [demo models](demo-data.md) page explains the Nordic44
model used elsewhere in this documentation.

## Next

- [Quickstart](quickstart.md) — your first real query.
- [Bring your own model](your-data.md) — point LazyCIM at your own CIM/XML.
