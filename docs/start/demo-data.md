# The demo models

`lazycim.demo` exists so you can try LazyCIM, and so every example in this
documentation can be executed by the test suite. It offers four models.

## The toy model

```python
from lazycim import L
from lazycim.demo import load_toy

repo = load_toy()

assert repo.query(L.Substations).count() == 2
assert repo.query(L.ACLineSegments).count() == 3
assert repo.query(L.Terminals).count() == 6
assert repo.query(L.ConnectivityNodes).count() == 4
```

Two substations joined by three lines through four connectivity nodes, built in
Python. No download, no cache, no licence conditions — it works offline and on
a first install.

It is deliberately not a toy in one respect: it carries a real inheritance
chain and real `rdfs:domain`/`rdfs:range` declarations, so typed fields,
reverse collections and object creation behave exactly as they do on a full
CGMES model.

```python
line = repo.query(L.ACLineSegments).first()

# `name` is declared on IdentifiedObject, six classes up, as in real CGMES.
assert type(line).__name__ == "ACLineSegment"
assert line.name == "NORTH-SOUTH-1"
```

Each call builds a fresh graph, so an example that writes cannot affect the
next one.

## The Nordic44 model

```python
from lazycim.demo import load_nordic44

grid = load_nordic44()

assert grid.query(L.ACLineSegments).count() == 68
assert grid.query(L.Substations).count() == 44
assert grid.query(L.Terminals).count() == 452
assert grid.query(L.ConnectivityNodes).count() == 89
```

The Nordic44 test system: a 44-bus model of the Nordic synchronous area,
published by Statnett, with the ENTSO-E CGMES RDFS profiles merged into the
same graph.

The instance data and the ontology are each pinned to a commit SHA, so these
counts do not drift.

!!! tip "A `NamespaceAliasWarning` on the first query is expected"

    Nordic44's files and the CGMES RDFS both call a namespace `eu`, but under
    different IRIs: `http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#` in the
    data, `http://iec.ch/TC57/CIM100-European#` in the ontology. The first query
    notices that 6 of the ontology's 32 names appear under the data's IRI,
    treats the two as one namespace, and says so with a
    `NamespaceAliasWarning`. It is harmless, and it comes once per repository,
    not at load. To state the pairing yourself and silence it:

    ```python
    EU_DATA = "http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#"
    EU_ONTOLOGY = "http://iec.ch/TC57/CIM100-European#"

    quiet = load_nordic44(namespace_aliases={EU_DATA: EU_ONTOLOGY})

    assert quiet.query(L.ACLineSegments).count() == 68
    ```

    `namespace_aliases="off"` does not look at all. See
    [Namespaces](../guide/namespaces.md). MicroGrid, Svedala and the toy model
    raise no such warning.

### Options

`load_nordic44()` takes keyword arguments only:

| Argument | Effect |
| --- | --- |
| `ontology=True` | Merge the CGMES RDFS profiles in. `False` leaves LazyCIM to infer a schema from the data, which loses typed fields and creation. |
| `fresh=True` | Give the repository its own copy of the graph; see [Reading without copying](#reading-without-copying). |
| `create_dynamic=False` | Give every synchronous machine a `SynchronousMachineTimeConstantReactance`, with the parameters of the [TOPS](https://github.com/hallvar-h/TOPS) (MIT) machine of nearest rated power. The model has no dynamics of its own. Needs `ontology` and `fresh`. |
| `backend="rdflib"` | What holds the model; `"oxigraph"` is described below. |
| `**repository_kwargs` | Passed to `CIMRepository`, for example `batch_size`. |

`create_dynamic=True` merges the Dynamics profile in as well, and calls
`add_nordic44_dynamics(repo)`, which you can also call yourself on a repository
whose ontology came from `cgmes_profile_files(dynamics=True)`; it returns how
many machines it gave dynamics to and commits them. `cgmes_profile_files()`
lists the RDFS profiles the demo uses, and `dynamics=True` adds the Dynamics
one (2.3 MB).

#### In an Oxigraph store

`backend="oxigraph"` loads the model into an embedded `OxigraphBackend` instead,
with one named graph per profile and per vocabulary, and reads through them
(`graphs="discover"`). It needs the `oxigraph` extra and `ontology=True`, and it
is always the repository's own copy, so `fresh=False` is an error:

```python
oxi = load_nordic44(backend="oxigraph")

assert oxi.query(L.ACLineSegments).count() == 68
assert "cgmes:model:SSH" in oxi.db.graph_names()
assert "cgmes:schema:EQ" in oxi.db.graph_names()
```

See [Named graphs](../guide/named-graphs.md) and
[Backends](../guide/backends.md#oxigraph).

### What it is made of

| Part | Source | Licence |
| --- | --- | --- |
| Instance data, 6 CIM/XML profiles (EQ, GL, TP, SSH, SV, DL) | [statnett/Nordic44](https://github.com/statnett/Nordic44) | **CC BY-NC-SA 4.0** |
| Ontology, 8 CGMES RDFS profiles | [entsoe/application-profiles-library](https://github.com/entsoe/application-profiles-library) | Apache-2.0 |

`describe()` prints the full provenance, including the pinned revisions and
where the files went:

```python
from lazycim.demo import describe

text = describe()

assert "CC BY-NC-SA" in text
assert "Statnett" in text
```

### One profile more than the tests use

The demo loads the **Operation** profile in addition to the seven the test suite
runs against. Measurement classes are declared there, so without it a creation
fails:

```python
analog = grid.L.Analog(name="PMU_ARENDAL_CurrentMagnitude")

assert type(analog).__name__ == "Analog"
```

Nordic44 carries no Operation *instance* data, so `Analog` has a schema but no
existing members — which is exactly what makes it a good illustration of
creating an object the model does not yet contain. See
[Creating and editing](../guide/writing.md).

## The MicroGrid model

```python
from lazycim.demo import load_microgrid

micro = load_microgrid()

assert micro.query(L.ACLineSegments).count() == 7
assert micro.query(L.Substations).count() == 2
assert micro.query(L.ConformLoads).count() == 3
assert micro.query(L.Terminals).count() == 43
```

The Belgian model of ENTSO-E's CGMES 3.0 conformity test configuration
*MicroGrid*, with the boundary set it depends on. It is small, but it is not
Nordic44 twice over: another tool wrote it, so its files are laid out
differently — one-line root tag, two-space indentation, an EQ file that also
carries ShortCircuit data — and ENTSO-E publishes SHACL shapes it is checked
against. The test suite uses it to prove an edited, exported model is still as
conformant as the one that came in; see [Testing](../project/testing.md).

| Part | Source | Terms |
| --- | --- | --- |
| Instance data: Belgian EQ, SSH, TP, SV, GL, and the EQ boundary set | ENTSO-E, via its mirror in [powsybl/powsybl-core](https://github.com/powsybl/powsybl-core) | **Owned by ENTSO-E**, provided "as is"; reference ENTSO-E |
| Ontology, 7 CGMES RDFS profiles | [entsoe/application-profiles-library](https://github.com/entsoe/application-profiles-library) | Apache-2.0 |

The model's diagram (DL) and dynamics (DY) files are left out: their
vocabularies are not among the profiles LazyCIM loads, so nothing in them
could be typed.

Like `load_nordic44()`, it loads through the in-memory backend. To edit
MicroGrid and write it back as its own files, load `microgrid_files()` through
`KGraphPyBackend` instead — see [Exporting](../guide/exporting.md):

```python
from lazycim.demo import microgrid_files

assert [path.name.split("_")[-2] for path in microgrid_files()] == [
    "EQ",
    "SSH",
    "TP",
    "SV",
    "GL",
    "BD",
]
```

## The Svedala model

```python
from lazycim.demo import CIM_NC, NC, load_svedala

svedala = load_svedala()

assert svedala.query(L.ACLineSegments).count() == 97
assert svedala.query(L.Substations).count() == 56
assert svedala.query(L.OrdinaryContingencys, namespace=NC).count() == 89
assert svedala.query(L.ContingencyEquipments, namespace=CIM_NC).count() == 95
```

*Svedala*, from ENTSO-E's ReliCapGrid test configuration, is the one demo model
with **Network Code** data: a CGMES 3.0 grid together with the datasets that
point into it — contingencies, remedial actions, assessed elements, schedules.
Grid classes are in the default namespace; Network Code classes are queried in
their own, `NC` (`https://cim4.eu/ns/nc#`) for most and `CIM_NC`
(`https://cim.ucaiug.io/ns#`) for the few shared with CIM itself.

References cross between the two like any other:

```python
from lazycim import F

element = (
    svedala.query(L.ContingencyEquipments, namespace=CIM_NC)
    .where(F.name == "T1")
    .first()
)

assert element.Equipment.name == "DALBO_G1_TRAFO"
assert element.Contingency.name == "CO1"
```

| Part | Source | Terms |
| --- | --- | --- |
| Grid: EQ, SSH, TP, SV, with the boundary and common data they depend on | [entsoe/relicapgrid](https://github.com/entsoe/relicapgrid/tree/cgmes-3.0_ncp-2.5_tc-2.0) | **CC BY-SA 4.0**, IPR with ENTSO-E; reference ENTSO-E |
| Network Codes: AE, AS, CO, ER, RA, RAS, SIS, SSI | same | same |
| Ontology: 7 CGMES and 9 Network Code RDFS profiles | [entsoe/application-profiles-library](https://github.com/entsoe/application-profiles-library) | Apache-2.0 |

Network Code files open with a W3C `dcat:Dataset` header, and conform to an
*application profile* — `https://ap.cim4.eu/Contingency/2.3` — rather than to
their vocabulary's IRI. To export Svedala as its own files, load
`svedala_files()` through `KGraphPyBackend` with `svedala_profile_files()` as
its ontology: that adds the W3C DX-PROF descriptors which tie each application
profile to its vocabulary. The example notebook
[`examples/Svedala Grid.ipynb`](https://github.com/p-swamp/LazyCIM/blob/main/examples/Svedala%20Grid.ipynb)
walks through it.

To see the demo models drawn, Network Code data included, open the notebooks
[`examples/Drawing Nordic44.ipynb`](https://github.com/p-swamp/LazyCIM/blob/main/examples/Drawing%20Nordic44.ipynb)
and
[`examples/Drawing Svedala.ipynb`](https://github.com/p-swamp/LazyCIM/blob/main/examples/Drawing%20Svedala.ipynb),
or start with [Drawing in five minutes](../guide/drawing/index.md).

## Country outlines

`natural_earth_countries()` returns Natural Earth's country outlines at
1:50 million, as GeoJSON, downloading them once into the cache. They are what
`figure.land()` draws under a map by default.

| Part | Source | Licence |
| --- | --- | --- |
| Admin-0 countries, 1:50m (release v5.1.2) | [nvkelso/natural-earth-vector](https://github.com/nvkelso/natural-earth-vector) | public domain |

## Licensing

!!! warning "Nordic44 is non-commercial"

    It is **CC BY-NC-SA 4.0**: non-commercial use only, attribution required,
    derivatives share-alike. LazyCIM is Apache-2.0 and does **not** redistribute
    it — the files are downloaded on first use into a cache on your machine.

    Attribution: *Nordic44 test model, Statnett SF*.

!!! note "MicroGrid belongs to ENTSO-E"

    The test configuration is owned by ENTSO-E and provided "as is"; any use of
    it must include a reference to ENTSO-E, whose web site is its only official
    source. LazyCIM does not redistribute it either.

!!! note "Svedala is CC BY-SA 4.0, with ENTSO-E's terms"

    Attribution and share-alike apply; the intellectual property rights remain
    with ENTSO-E, it is provided "as is", and any use must reference ENTSO-E.
    It is based on Svenska kraftnät's *Svedala* model. LazyCIM does not
    redistribute it.

The first download of each logs a warning naming its terms and where the files
landed, so this cannot happen silently. See
[Data licensing](../project/data-licensing.md).

## Where the files go

```python
from lazycim.demo import cache_dir

print(cache_dir())
```

By default a per-user cache directory — `%LOCALAPPDATA%` on Windows,
`~/Library/Caches` on macOS, `$XDG_CACHE_HOME` or `~/.cache` elsewhere. Never
inside the installed package, which is often read-only.

| Variable | Effect |
| --- | --- |
| `LAZYCIM_DATA_DIR` | Cache somewhere else. |
| `LAZYCIM_DOWNLOAD=0` | Never download; use only what is already cached. |

## Working offline

Fill the cache while you have a network:

```bash
python -m lazycim.demo
```

That downloads every corpus — Nordic44, MicroGrid, Svedala, and the CGMES and
Network Code profiles — and prints the provenance. Afterwards, or on a machine
with `LAZYCIM_DOWNLOAD=0`, `load_nordic44()`, `load_microgrid()` and
`load_svedala()` work from the cache and raise `CorpusUnavailable` if something
is missing:

```python
from lazycim.demo import CorpusUnavailable

assert issubclass(CorpusUnavailable, RuntimeError)
```

`load_toy()` never needs any of this.

## Reading without copying

Every `load_nordic44()`, `load_microgrid()` and `load_svedala()` hands back
its own copy of the graph, so one example cannot disturb another. The parse itself happens once per process. If you are
only reading and want to skip even the copy:

```python
fast = load_nordic44(fresh=False)

assert fast.query(L.Substations).count() == 44
```

Only do that when you will not write — the graph is shared with every other
`fresh=False` caller.
