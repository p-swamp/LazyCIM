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
| ENTSO-E CGMES RDFS profiles | [entsoe/application-profiles-library](https://github.com/entsoe/application-profiles-library) | Apache-2.0 |
| ENTSO-E CGMES SHACL shapes | same repository | Apache-2.0 |

Both are pinned to a commit SHA, fetched into a cache on your machine the first
time you ask for them, and never redistributed by this project.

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

## Nothing downloads silently

The first fetch logs a warning naming the dataset, its licence, the licence URL
and where the files are being written. `describe()` prints the same on demand:

```python
from lazycim.demo import describe

text = describe()

assert "CC BY-NC-SA" in text
assert "Statnett" in text
```

To prevent downloads entirely, set `LAZYCIM_DOWNLOAD=0`. `load_toy()` is
unaffected — it never touches the network.

## This documentation

The pages on this site print output derived from Nordic44 — names, counts,
DataFrames — so the attribution and ShareAlike terms apply to those excerpts.
They are reproduced here for documentation purposes, with attribution to
Statnett SF.

## In CI

The corpora are cached by `actions/cache`, keyed on the module that holds the
pins. They are downloaded from their source repositories on a cache miss and
never committed to this one. See [Testing](testing.md).
