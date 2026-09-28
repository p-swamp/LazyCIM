# The demo models

`lazycim.demo` exists so you can try LazyCIM, and so every example in this
documentation can be executed by the test suite. It offers three models.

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

Both are pinned to a commit SHA, so these counts do not drift.

### What it is made of

| Part | Source | Licence |
| --- | --- | --- |
| Instance data, 5 CIM/XML profiles (EQ, GL, TP, SSH, SV) | [statnett/Nordic44](https://github.com/statnett/Nordic44) | **CC BY-NC-SA 4.0** |
| Ontology, 7 CGMES RDFS profiles | [entsoe/application-profiles-library](https://github.com/entsoe/application-profiles-library) | Apache-2.0 |

`describe()` prints the full provenance, including the pinned revisions and
where the files went:

```python
from lazycim.demo import describe

text = describe()

assert "CC BY-NC-SA" in text
assert "Statnett" in text
```

### One profile more than the tests use

The demo loads the **Operation** profile in addition to the six the test suite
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

That downloads every corpus — Nordic44, MicroGrid and the CGMES profiles —
and prints the provenance. Afterwards, or on a machine with
`LAZYCIM_DOWNLOAD=0`, `load_nordic44()` and `load_microgrid()` work from the
cache and raise `CorpusUnavailable` if something is missing:

```python
from lazycim.demo import CorpusUnavailable

assert issubclass(CorpusUnavailable, RuntimeError)
```

`load_toy()` never needs any of this.

## Reading without copying

Every `load_nordic44()` and `load_microgrid()` hands back its own copy of the
graph, so one example cannot disturb another. The parse itself happens once per process. If you are
only reading and want to skip even the copy:

```python
fast = load_nordic44(fresh=False)

assert fast.query(L.Substations).count() == 44
```

Only do that when you will not write — the graph is shared with every other
`fresh=False` caller.
