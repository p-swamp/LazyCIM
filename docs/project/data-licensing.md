# Data licensing

LazyCIM is **Apache-2.0**. The data it can download for you is not, and the
difference matters.

## What ships in the package

Nothing but code. No CIM models, no ontologies, no test corpora.

The toy model (`lazycim.demo.load_toy`) is built from a few dozen triples
constructed in Python. It is part of the source, Apache-2.0 like the rest, and
carries no conditions.

## What is downloaded on demand

| Corpus | Source | Licence |
| --- | --- | --- |
| Nordic44 instance model | [statnett/Nordic44](https://github.com/statnett/Nordic44) | **CC BY-NC-SA 4.0** |
| MicroGrid test model (CGMES 3.0 conformity test configuration) | ENTSO-E, via its mirror in [powsybl/powsybl-core](https://github.com/powsybl/powsybl-core) | **ENTSO-E's terms**, below |
| Svedala grid and Network Code model (ReliCapGrid) | [entsoe/relicapgrid](https://github.com/entsoe/relicapgrid) | **CC BY-SA 4.0**, with ENTSO-E's terms, below |
| ENTSO-E CGMES RDFS profiles | [entsoe/application-profiles-library](https://github.com/entsoe/application-profiles-library) | Apache-2.0 |
| ENTSO-E CGMES SHACL shapes | same repository | Apache-2.0 |
| ENTSO-E Network Code RDFS profiles, SHACL shapes and DX-PROF descriptors | same repository | Apache-2.0 |

Each is pinned to a commit SHA, fetched into a cache on your machine the first
time you ask for it, and never redistributed by this project.

## Nordic44 is non-commercial

!!! warning "CC BY-NC-SA 4.0"

    - **BY** — attribute it: *Nordic44 test model, Statnett SF*.
    - **NC** — non-commercial use only.
    - **SA** — derivatives must carry the same licence.

    Full terms: <https://creativecommons.org/licenses/by-nc-sa/4.0/>

That is why it is not committed to this repository. A CC BY-NC-SA file inside
an Apache-2.0 project would make the project's own licence misleading, and
anyone vendoring the repository would inherit a restriction they never agreed
to.

If you are evaluating LazyCIM for commercial work, use `load_toy()` or your own
model. The Nordic44 demo model is for trying the library out and for testing
it.

## MicroGrid belongs to ENTSO-E

!!! note "ENTSO-E's terms, as each MicroGrid file states them"

    The test configuration is **owned by ENTSO-E** and provided by ENTSO-E
    "as it is". ENTSO-E is not liable for any damages arising from its use,
    including its modifications, and does not warrant that its use infringes no
    third party's rights. **Any use of the model shall include a reference to
    ENTSO-E**, whose web site is the only official source of information
    related to it.

LazyCIM fetches the files from PowSyBl's copy, pinned to a commit, because
ENTSO-E publishes the test configurations as archives rather than in a
repository. The mirroring repository's MPL-2.0 licence covers PowSyBl's own
work, not ENTSO-E's data: the terms above are the ones that apply.

## Svedala is share-alike, and belongs to ENTSO-E

!!! note "CC BY-SA 4.0, and ENTSO-E's terms, as the ReliCapGrid licence states them"

    - **BY** — attribute it: *Svedala grid model package of the ReliCapGrid
      test configuration, ENTSO-E*, based on Svenska kraftnät's *Svedala*
      model.
    - **SA** — derivatives must carry the same licence.
    - The intellectual property rights remain with ENTSO-E; the test
      configuration is provided "as is"; **any use shall include a reference
      to ENTSO-E**, whose web site is its only official source.

    Full terms: <https://creativecommons.org/licenses/by-sa/4.0/>

As with Nordic44, share-alike is why it is not committed here: a CC BY-SA file
inside an Apache-2.0 project would make the project's own licence misleading.

## Nothing downloads silently

The first fetch logs a warning naming the dataset, its licence, the licence URL
and where the files are being written. `describe()` prints the same on demand:

```python
from lazycim.demo import describe

text = describe()

assert "CC BY-NC-SA" in text
assert "Statnett" in text
assert "ENTSO-E" in text
```

To prevent downloads entirely, set `LAZYCIM_DOWNLOAD=0`. `load_toy()` is
unaffected — it never touches the network.

## This documentation

The pages on this site print output derived from Nordic44 — names, counts,
DataFrames — so the attribution and ShareAlike terms apply to those excerpts.
They are reproduced here for documentation purposes, with attribution to
Statnett SF. Excerpts derived from MicroGrid — names and counts on
[The demo models](../start/demo-data.md) — reference ENTSO-E, its owner.

## The example notebook

`examples/Svedala Grid.ipynb` is committed with its outputs, so it can be read
without running it. Its **code cells** are Apache-2.0, like the rest of the
repository. Its **outputs** — counts, names and the first rows of a few tables
— are excerpts of the Svedala model and are licensed **CC BY-SA 4.0**, with
the intellectual property rights at ENTSO-E. The notebook says so in its first
cell, and keeps its outputs to small excerpts rather than dumps of the model.

## In CI

The corpora are cached by `actions/cache`, keyed on the module that holds the
pins. They are downloaded from their source repositories on a cache miss and
never committed to this one. See [Testing](testing.md).
