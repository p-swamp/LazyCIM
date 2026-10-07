# Contributing

Contributions are welcome. Open a pull request, include tests, and make sure
the existing ones pass.

## Setting up

```bash
git clone https://github.com/LouisPauchet/LazyCIM
cd LazyCIM
uv sync --extra dev
```

`dev` pulls in the test, lint, docs, viz, kgraphpy and validation extras. Python
3.12 or newer.

## Before opening a pull request

```bash
uv run ruff check .
uv run ruff format --check .
uv run pytest
uv run pytest -m docs
```

If you touched the query compiler, the repository or a backend, run the
integration tier too — it is the only thing that exercises a real ontology:

```bash
uv run pytest -m integration
```

## How this codebase is written

A few conventions that are not obvious from the outside.

**Tests come first.** Write the failing test, watch it fail for the right
reason, then make it pass. Several real bugs in this project were found that
way rather than in review.

**Comments explain why.** The code already says what it does. A comment earns
its place by recording the reason a decision looks odd — a workaround, a
constraint, an ordering that matters. If it restates the line below it, delete
it.

**Round trips are the cost model.** Local CPU is spent freely to avoid a query.
If you add a code path that touches the store, check its query count with
`repo.measure()`, and consider pinning the slope in `tests/performance/`.

**Commit messages explain the change, not the diff.** State the problem first,
then what was done about it, then anything surprising. The existing history is
the reference.

**Docstrings are NumPy style.** mkdocstrings is configured for it and the docs
build is `--strict`, so a Google-style block will render wrong on the site.

## Documentation

Every Python example in `docs/` is executed by `pytest -m docs`, so a page
cannot drift from the code. When you add one:

- Use ` ```python ` for blocks that should run, ` ```py ` for illustrative
  ones.
- **Assert the numbers you quote in prose.** Nothing checks printed output.
- Prefer `load_toy()` over `load_nordic44()` unless the page is specifically
  about scale — it keeps the tier fast and needs no network.

To preview:

```bash
uv run mkdocs serve
```

See [Testing](testing.md) for the full conventions.

## Two pages with a pending follow-up

`docs/guide/profiles.md` and `docs/guide/exporting.md` both document the same
limitation: LazyCIM reads and writes one merged graph and does not split writes
back into conformant CGMES profile files. Both open with an HTML comment saying
so. **When profile-aware export lands, revise both.**

## Code of conduct

Contributors follow the
[LF Code of Conduct](https://lfprojects.org/policies/code-of-conduct/).
