# Embedded Oxigraph against the rdflib backend

Measured 2026-10-15 on `feature/oxigraph-backend`, with pyoxigraph 0.5.11 and the
Nordic44 demo model with its CGMES profiles. The script is
`benchmarks/spikes/compare_rdflib_oxigraph_embedded.py`:

    uv run --no-sync python benchmarks/spikes/compare_rdflib_oxigraph_embedded.py

Median and fastest of five runs, each on a fresh repository, on one laptop that
varies by 2–4x between runs. Read the ratios, not the milliseconds.

| | rdflib backend (median / min) | `OxigraphBackend` (median / min) |
|---|---|---|
| `load_nordic44(...)` | 1228 / 931 ms | 355 / 315 ms |
| First `count()` of the 68 lines | 740 / 501 ms | 37 / 32 ms |
| `.all()` of the 68 lines | 171 / 145 ms | 44 / 39 ms |
| DataFrame: name and `Terminals.ConnectivityNode.name` | 345 / 264 ms | 95 / 87 ms |

The rdflib load is a copy of a graph the demo module has already parsed in this
process (the first of the five runs also parses it, about 1.9 s); the Oxigraph
load parses five instance files and seven vocabularies from disk every time, each
into its own named graph. Reading a vocabulary's keyword through rdflib instead
of the store made the Oxigraph load 1.8 s; see the commit that moved it.

On Oxigraph with `graphs="discover"`, the `count()` and the `.all()` together
sent 7 queries. The query counts come from the repository, not the store.
