# Testing

Five tiers. Two are deselected from the default pytest run; the mutation tier
runs separately.

```bash
uv sync --extra tests --extra kgraphpy --extra validation --extra oxigraph
```

| Tier | Command | What it covers |
| --- | --- | --- |
| unit | `uv run pytest` | Everything, against in-memory fixtures. The default. |
| performance | included above | Query-count slopes. |
| integration | `uv run pytest -m integration` | Real Nordic44, MicroGrid, Svedala and CGMES/NC corpora, plus SHACL. |
| docs | `uv run pytest -m docs` | Every example in `docs/` and `README.md`. |
| mutation | `uv run mutmut run` | Whether the unit tier notices when the code is wrong. |

The default run is `-m 'not integration and not docs'`, so it stays hermetic
and fast. The other two need corpora and a network on a cold cache. The docs
tier does not need the `docs` extra: it runs the examples, and does not build
the site. The embedded-Oxigraph and export tests skip themselves when
`pyoxigraph` or `kgraphpy` is not installed.

The markers are `integration`, `slow`, `docs`, `graphdb` and `fuseki`. `graphdb`
marks tests that need a live GraphDB endpoint, named by `LAZYCIM_GRAPHDB_URL`. The
Oxigraph server tests are in the integration tier and run when `OXIGRAPH_URL`
names a server, which CI starts as a container; locally,

```bash
docker run --rm -p 127.0.0.1:7878:7878 ghcr.io/oxigraph/oxigraph:0.5.11 \
    serve --bind 0.0.0.0:7878
OXIGRAPH_URL=http://127.0.0.1:7878 uv run pytest -m integration tests/integration/test_oxigraph.py
```

`fuseki` marks the integration tests that prove what LazyCIM's commit history
needs from a store: one `apply()` is one request, one update request is one
transaction, and a request guarded by the head revision applies all-or-nothing.
They run twice, on Fuseki/TDB2 and on the embedded Oxigraph store. The Fuseki
run finds a server in this order:

1. `LAZYCIM_TEST_FUSEKI_URL`, a server base URL such as `http://127.0.0.1:3030`
   (not a dataset URL), which CI starts as a container;
2. otherwise, a container of the pinned `secoresearch/fuseki` image, started
   through a local `docker`;
3. otherwise, the Fuseki cases skip.

The server must accept `admin` with the password `lazycim-test`. On either path
the tests create a throwaway TDB2 dataset named `lazycim-test-<8 hex>` through
the admin API and delete it afterwards. Every test starts with `DROP ALL`, so
they never use a dataset they did not create, and refuse a name that already
exists. Locally,

```bash
docker run --rm -p 127.0.0.1:3030:3030 -e ADMIN_PASSWORD=lazycim-test \
    -e ENABLE_UPDATE=true -e ENABLE_DATA_WRITE=true secoresearch/fuseki:6.3.0
LAZYCIM_TEST_FUSEKI_URL=http://127.0.0.1:3030 uv run pytest -m integration tests/integration/test_fuseki_transactions.py
```

## The unit tier

Every test drives the repository through `RecordingRDFStore`, which subclasses
the shipped `InMemoryGraphBackend` and adds counters. That makes the whole
suite a conformance test for the backend users actually get, rather than for a
lookalike.

Counting in the test double rather than in the library keeps the performance
assertions independent of the library's own instrumentation.

A test belongs here whenever it can build its graph in memory, even if it
reads like an end-to-end scenario: the filtering, write and loader tests do,
and live here for that reason. Only what needs a real corpus goes in the
integration tier, which the mutation tier never runs.

Assert the whole of what a function promises, not a fragment of it:

- **Messages:** match errors and warnings in full, `match=r"^...$"`.
- **Logs:** the `captured_logs` fixture records loguru output from TRACE up;
  assert the messages a function logs, as any other result.
- **Generated text:** compare SPARQL whole. `tests/unit/test_query_plans.py`
  pins every compiled plan shape, and the GraphDB tests decode each update
  body before comparing it.
- **Warnings:** check where one points with `reported_outside_lazycim`, not
  against the test's own file, which mutmut's trampoline sits in front of.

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

The MicroGrid tier is the same promise made about **export**, on a model
another tool wrote. `tests/integration/test_microgrid_export.py` loads ENTSO-E's
Belgian MicroGrid through `KGraphPyBackend`, then, through LazyCIM alone:

- changes EQ values and SSH operating state;
- deletes a load with the terminal, flow and status that point at it;
- builds a new 110 kV substation with a voltage level, busbar, line, load,
  topology and location.

It exports with bumped headers and hands the written files to KGVerifyPy, loaded
from disk as a KGVerifyPy user would, against ENTSO-E's per-profile,
cross-profile and header shapes.

Real models arrive with a few violations — MicroGrid's SSH file states no
`mRID`, as Nordic44's does not either — so conformity is judged against the
source's own validation: every shape set the source passes must still pass, and
the others may gain no new *kind* of violation. A negative control clears a
required attribute and checks KGVerifyPy catches it, so the check is known to
be able to fail.

```bash
uv run pytest -m integration -k microgrid
```

It needs the `kgraphpy` and `validation` extras, and the network on a cold
cache: the CIM JSON-LD context KGVerifyPy types literals with is fetched
online.

The Svedala tier makes the same promise about **Network Code** data.
`tests/integration/test_svedala.py` loads ReliCapGrid's Svedala — a CGMES 3.0
grid and the NC datasets pointing into it — with the NC vocabularies and the
W3C DX-PROF descriptors that tie each NC file to its vocabulary. It checks
navigation across namespaces both ways (a contingency's equipment is a grid
transformer; a remedial action's switch is a grid disconnector), then:

- edits a line and a load (EQ, SSH) and re-describes a remedial action (RA);
- creates a contingency in `nc:` and its element in `cim.ucaiug.io`, on the
  edited line;
- withdraws a contingency that names equipment outside the model.

It exports with bumped headers — `md:` ones stay `md:`, `dcat:Dataset` ones
stay DCAT — and validates against the CGMES and NC shapes. Svedala fails five
of its own shape sets, so the rule is stricter than MicroGrid's: nothing
LazyCIM did not touch may gain a violation, and what it created or edited may
only show the kinds of violation its class already shows in the source.

```bash
uv run pytest -m integration -k svedala
```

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

## The mutation tier

Coverage says which lines ran; mutation testing says whether the tests would
notice if those lines were wrong. [mutmut](https://github.com/boxed/mutmut)
makes thousands of small edits to `src/lazycim` — `<` for `<=`, `and` for `or`,
a dropped argument — and runs, for each, the unit and performance tests that
reach the edited function. A mutant the tests still pass on has *survived*,
which points at an assertion that is missing.

mutmut needs `fork()`, so it runs on Linux, macOS and WSL:

```bash
uv sync --extra tests --extra kgraphpy --extra mutation
uv run mutmut run                        # every mutant
uv run mutmut run "lazycim.query.x*"     # one module
uv run mutmut results                    # what was not killed
uv run mutmut show <mutant>              # the diff of one
uv run mutmut browse                     # all of the above, interactively
```

On Windows, `scripts/mutmut.ps1` runs the same commands in a container, with
Docker or, failing that, Podman (either must be running), taking the same
arguments:

```powershell
.\scripts\mutmut.ps1 run "lazycim.query.x*"
.\scripts\mutmut.ps1 browse
.\scripts\mutmut.ps1 export     # the stats, survivors and .meta files, to mutants\export\
.\scripts\mutmut.ps1 reset      # forget every result
```

On Linux, results are kept in `mutants/`, which is gitignored; a rerun only
retests what changed. Delete it to start over. The container copies the
repository onto its own disk and keeps the results in the named volume
`lazycim-mutants`, because every mutant writes a result file and every test run
imports through the mount, which is slow over OneDrive.

### What a run costs

A mutant that the tests catch stops at the first failing test; one they miss
runs every test that reaches the function, and some functions are reached by
nearly the whole suite. Three settings keep a full run affordable:

- `process_isolation = "forkserver"` in `[tool.mutmut]` imports pytest, the test
  modules and `lazycim` once and forks that process for each mutant, instead of
  paying for the imports every time.
- `tests/conftest.py` orders a mutant's tests so that the ones that killed other
  mutants of the same function (recorded in `killers.tsv`) run first, then the
  ones named after the mutated module, then the quickest. Naming alone did not
  find the killers of a mutant in code that most tests reach: all of the twelve
  survivors checked without the cap were killed, but only after 600 to 1,700
  tests. It also interrupts a test that runs
  for ten seconds (the slowest real one takes under two), which is how a mutant
  that loops forever, or makes every call slow, is caught. This is
  inert in a normal pytest run (`tests/_mutation_order.py`).
- `LAZYCIM_MUTATION_CAP=300` judges each mutant by at most its first 300 tests.
  It is off unless set. A mutant that only a more distant test would catch then
  *looks* like a survivor, so those are listed in `capped.txt`, and
  `.\scripts\mutmut.ps1 confirm` reruns the ones that survived without the cap.
  Read a capped survivor as "not caught by the nearest tests", not as proof of a
  missing assertion.

Three modules are not mutated, as listed under `[tool.mutmut]` in
`pyproject.toml`: `demo.py` and `_corpora.py` are exercised by the docs and
integration tiers rather than the unit tier, and `utils.py` names its caller
through the calling frame, which mutmut's instrumentation replaces.

The tier **reports; it does not gate.** Some mutants are equivalent — no test
could tell them apart from the original — so a fixed threshold would end up
tuned by hand. Kill a survivor with a test that fails on it, test first.

An equivalent mutant usually points at code that does not need to exist: a
guard nothing can reach, a default never used, a value computed twice. Remove
that first. Mark a survivor `# pragma: no mutate` only when the code is right
as written and no simpler form exists — a pragma hides the line from every
future run.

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

### Types

```bash
uv sync --extra typecheck
uv run mypy
```

mypy is pinned for the same reason. It checks `src/lazycim` with the pydantic
plugin. Modules that do not type-check yet are listed in the baseline override
in `pyproject.toml` (`ignore_errors = true`); every other module, and any new
one, is checked in full. To pay the debt down, delete a module from that list,
run `mypy` and fix what it reports.

## CI

`.github/workflows/ci.yml` runs lint, the type check, the unit tests,
integration (with Oxigraph and Fuseki servers started as containers), the docs
examples, then the combined coverage gate. It also builds the wheel and
installs it into a clean environment on Linux, Windows and macOS, builds the
docs, audits the workflows with zizmor, and on `main` opens the release pull
request and publishes: a development build to TestPyPI on every push, a release
to PyPI when release-please tags one.

The unit tests run on every Python version listed in
`.github/python-versions.json` on Linux, and on the oldest and newest
supported version on Windows and macOS; everything else is Linux-only. The
coverage gate counts the Linux runs only.

### Python versions

`.github/python-versions.json` is the one place that says which Python versions
are tested. A version is `supported` (required in CI, in the package
classifiers, and at or above `requires-python`) or `experimental` (run in CI,
allowed to fail, not advertised).

`.github/workflows/python-versions.yml` follows Python's release cycle every
Monday, using [endoflife.date](https://endoflife.date/python) and
`scripts/update_python_versions.py`. A new Python is added as experimental
about when its first beta ships, promoted to supported a month after its
release, and dropped once it is past end of life. When something changes the
script rewrites `requires-python`, the classifiers, the ruff and mypy
targets, `.python-version` and the Python floor named in these docs, and the workflow
opens a pull request. Merging it is the decision to change what is supported:
dropping a version is titled as a breaking change. The other workflows take
their Python from `.python-version`, so they follow along.

Run `uv run python scripts/update_python_versions.py update` to see what it
would change.

### Security checks

CodeQL scans the Python code and the workflows, the dependency review fails a
pull request that adds a dependency with a known vulnerability, and an audit
runs `pip-audit` on the dependencies a user would install, weekly and when
`pyproject.toml` changes. There is no lock file, on purpose: CI resolves fresh
dependencies, so it tests what a user gets. The OpenSSF Scorecard is published
weekly. All actions are pinned by commit.

CodeQL, the dependency review and the Scorecard need a public repository (or
GitHub Advanced Security), so their jobs are skipped while the repository is
private or internal and start on their own once it is public.

The unit job passes `-m "not integration"`, which replaces the default marker
expression rather than adding to it, so it collects the docs-marked tests as
well; they skip when the corpora cannot be downloaded.

`.github/workflows/docs.yml` builds and publishes the site — see
[Deploying the docs](deploying-docs.md).

`.github/workflows/mutation.yml` runs the mutation tier. On a pull request it
mutates only the modules the pull request changes, or everything when it
touches `pyproject.toml` or the workflow itself, and posts the score and the
surviving mutants as a single comment that each push updates. Release-please's
pull requests are skipped, since they only bump the version. Every Monday and
on demand it mutates everything. Either way the report is also in the job
summary and the `mutation-report` artifact, and survivors never fail the job.

The corpora are cached by `actions/cache`, keyed on the module holding the
pins, so the key changes exactly when the pinned revisions do.
