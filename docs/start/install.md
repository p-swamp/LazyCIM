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
| `kgraphpy` | `pip install 'LazyCIM[kgraphpy]'` | [`KGraphPyBackend`](../guide/backends.md#kgraphpy), an alternative file loader that also canonicalises CIM UUIDs. |
| `validation` | `pip install 'LazyCIM[validation]'` | SHACL validation through KGVerifyPy. |
| `docs` | `pip install 'LazyCIM[docs]'` | Builds this site. |

!!! warning "`kgraphpy` and `validation` resolve from GitHub"

    Both are git dependencies rather than PyPI packages, so they need a VCS-capable
    installer and network access to GitHub. This is why the default file backend,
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
