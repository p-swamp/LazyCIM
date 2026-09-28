# Testing

Four tiers, two of which are deselected by default.

```bash
uv sync --extra tests --extra kgraphpy --extra validation --extra docs
```

| Tier | Command | What it covers |
| --- | --- | --- |
| unit | `uv run pytest` | Everything, against in-memory fixtures. The default. |
| performance | included above | Query-count slopes. |
| integration | `uv run pytest -m integration` | Real Nordic44 and CGMES corpora, plus SHACL. |
| docs | `uv run pytest -m docs` | Every example in `docs/` and `README.md`. |

The default run is `-m 'not integration and not docs'`, so it stays hermetic
and fast. The other two need corpora and a network on a cold cache.

## The unit tier

Every test drives the repository through `RecordingRDFStore`, which subclasses
the shipped `InMemoryGraphBackend` and adds counters. That makes the whole
suite a conformance test for the backend users actually get, rather than for a
lookalike.

Counting in the test double rather than in the library keeps the performance
assertions independent of the library's own instrumentation.

## The performance tier

Asserts the **slope** — extra queries per additional object — rather than
absolute counts. A fixture gaining a triple should not move a threshold; a
regression that adds a query per object must fail.

```bash
uv run pytest tests/performance -q
```

## The integration tier

Runs against the real corpora, downloaded on demand and pinned by commit SHA:

```bash
uv run pytest -m integration
uv run pytest -m "integration and not slow"
LAZYCIM_DOWNLOAD=0 uv run pytest -m integration
```

The second skips the pySHACL tiers; the third refuses to download and uses only
what is cached.

The SHACL tier validates Nordic44 through KGVerifyPy before and after LazyCIM
has read, modified, created and committed to it: **a model that arrives valid
must still be valid afterwards.** It takes a few minutes and needs the
`validation` extra.

Tests skip rather than fail when a corpus cannot be obtained, so the tier
degrades gracefully offline.

## The docs tier

Executes every Python block in `docs/` and `README.md`, each page in its own
namespace, in order.

```bash
uv run pytest -m docs
```

Conventions:

- ` ```python ` is **executed and must pass**, with or without Material's
  attributes such as `title=`.
- ` ```py ` is illustrative and not executed. Material highlights both
  identically. Use it for snippets that cannot run — ones needing a live
  endpoint, or with global side effects such as reconfiguring the logger.
- `<!-- skip -->` on the line before a fence exempts that one block.
- **Assert the numbers you claim.** Nothing checks printed output, so
  `assert repo.query(...).count() == 68` is what actually pins a page.
- Pages that write call `load_toy()` or `load_nordic44()` themselves; each call
  gives a fresh model, so no page can corrupt another.

The extractor lives in `tests/docs/extract.py` and has its own unit tests. It
was written rather than taken off the shelf because the usual libraries compare
a fence's whole info string to `python`, so adding a title silently drops the
block — producing a page that looks tested and is not.

## Coverage

```bash
uv run pytest --cov
uv run coverage report --fail-under=95
```

The 95% gate is applied once, to the **combined** report from every tier, so a
partial run must not fail on coverage alone. That is why CI passes
`--cov-fail-under=0` in each job and enforces the gate in a final step.

## Linting

```bash
uv run ruff check .
uv run ruff format --check .
```

Ruff is pinned, so CI and local runs cannot disagree about what a lint error
is.

## CI

`.github/workflows/ci.yml` runs lint, unit on Python 3.12/3.13/3.14,
integration, the docs examples, then the combined coverage gate.
`.github/workflows/docs.yml` builds and publishes the site — see
[Deploying the docs](deploying-docs.md).

The corpora are cached by `actions/cache`, keyed on the module holding the
pins, so the key changes exactly when the pinned revisions do.
