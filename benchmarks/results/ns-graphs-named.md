# Named graphs over Oxigraph (phase 6)

Measured 2026-10-13 on `feature/named-graphs` (502c64c, on top of
`feature/polymorphic-queries-and-docs` 0db344a). The setup is that of
[ns-graphs-baseline.md](ns-graphs-baseline.md):
- Oxigraph 0.5.11 under podman, reached on the VM address.
- Stores `store1` (29.7k quads) and `store20` (444.7k quads), with one named graph per profile and per
  vocabulary.
- Times are min / median of 5 runs, each on a fresh repository. Query counts come from `repo.measure()`.
- This laptop varies 2–4x between runs: read min first, and take ranges over single figures.

    PYTHONPATH=src python benchmarks/spikes/compare_over_oxigraph.py --runs 5 graphs=discover

## Scale 20 (444.7k quads)

| Operation | union server, `graphs="discover"` | union server, no layout | plain server, `graphs="discover"` |
|---|---|---|---|
| First query (count lines) | 53–78 / 82–91 ms, 4 q | 50–57 / 57–82 ms, 3 q | 101–121 / 123–213 ms, 4 q |
| Second query | 2.2–2.8 ms, 1 q | 2.3–3.4 ms, 1 q | 1.9–2.4 ms, 1 q |
| `ACLineSegments.all()` | 0.83–1.04 / 1.16–1.38 s, 15 q | 0.58–0.97 / 0.82–1.27 s, 15 q | 1.6–2.4 / 1.8–2.5 s, 15 q |
| Breakers `.all()` + `.open` | 315–422 / 430–501 ms, 7 q | 213–399 / 255–475 ms, 7 q | 632–841 / 654–977 ms, 7 q |
| Walk 20 lines → terminals → node | 357–473 / 489–548 ms, 121 q | 245–460 / 280–482 ms, 121 q | 316–508 / 357–521 ms, 121 q |
| Flip one breaker + commit | 3.8–3.9 ms, 1 request | 5.6–6.3 ms, 1 request | 3.1–3.4 ms, 1 request |

Ranges cover the runs of the day, each of 5 repetitions. Without a layout, the plain server shows an
empty store (0 lines), as in the baseline.

Against the baseline's main at scale 20 (union server):
- first query 4–15 ms, 1 query;
- `.all()` 0.42 s in 22 queries;
- walk 0.19 s in 126 queries;
- commit 2 requests.

## Scale 1 (29.7k quads)

| Operation | union server, `graphs="discover"` | union server, no layout | plain server, `graphs="discover"` |
|---|---|---|---|
| First query | 52.7 / 56.5 ms, 4 q | 41.1 / 69.1 ms, 3 q | 61.4 / 85.7 ms, 4 q |
| `ACLineSegments.all()` | 31.9 / 35.7 ms, 3 q | 32.1 / 42.0 ms, 3 q | 30.2 / 35.8 ms, 3 q |
| Breakers `.all()` + `.open` | 16.0 / 18.3 ms, 3 q | 15.7 / 20.8 ms, 3 q | 17.5 / 17.9 ms, 3 q |
| Walk 20 lines | 151 / 173 ms, 81 q | 161 / 182 ms, 81 q | 160 / 198 ms, 81 q |
| Flip + commit | 2.9 ms, 1 request | 5.4 ms, 1 request | 3.2 ms, 1 request |

## Where the flipped breaker ends up

The result is the same at both scales.

| Repository | Update sent | SSH graph after | GRAPH-less query after |
|---|---|---|---|
| `graphs="discover"`, union server | `DELETE DATA { GRAPH <cgmes:model:SSH> { … "false" } } ; INSERT DATA { GRAPH <cgmes:model:SSH> { … "true" } }`, 1 request | `true` | `true` |
| `graphs="discover"`, plain server | the same | `true` | nothing (default graph untouched) |
| no layout, union server | `DELETE DATA { … "false" } ; INSERT DATA { … "true" }` in the default graph, 1 request, `NamedGraphWarning` | `false` | `false`, `true`: **two values** |

## What changed against the baseline

1. **Without the union default graph, LazyCIM now reads the store.** It finds 1,360 lines and 580
   breakers at scale 20, where the baseline read nothing.
2. **A write lands in the graph that held the value.** It is one request, never uses `WITH`, and
   leaves the schema graphs untouched.
3. **With a layout, the first query costs 4 queries.**
   - The four are: the graph listing (3 ms warm), the namespaces, the schema in one read, and the
     plan.
   - On the union server it stays within 100 ms.
   - On the plain server it takes 101–121 ms min. The two vocabulary reads merge six schema graphs,
     about 45 ms together, and the first request of a process also pays about 20 ms to connect.
   - A faster form reads each schema graph on its own: 14 ms instead of 40 ms for the schema read.
     It cannot join a property's domain in one graph with its range in another, so it was not taken.
4. **The value fetch names no dataset.**
   - With `FROM NAMED` over the model graphs, Oxigraph took 2–3x longer on it: `.all()` took 1.8–3.2 s
     against 0.6–1.0 s without a layout.
   - `VALUES ?g` was worse still: 3.8 s for one batch.
   - The fetch now reads `GRAPH ?g` over every named graph, and drops the rows of graphs outside the
     layout as it reads them.
5. **Still slower without union: the reverse fetch.**
   - That is `?s ?p ?target` plus the source's type, over the model graphs merged with `FROM`.
   - It takes 37 ms a batch, against 27 ms with union.
   - No form of it was faster; with `GRAPH ?g` on both patterns it took 41 ms.
   - Phase 7 merges it with the forward fetch.
6. **With a layout, `.all()` on the union server takes about 1.2–1.5x the time without one**, in
   the same 15 queries. Measured alone, the value fetch with `GRAPH ?g` takes 33 ms a batch against
   30 ms without it. The rest of the gap is within this laptop's run-to-run noise.

## Tests

On `feature/named-graphs` (502c64c; the same tree as before the rebase onto the signed PR 4):

| Tier | Result | Time |
|---|---|---|
| Default (`-m "not integration and not docs"`) | 2461 passed | 4 min 35 s |
| Integration | 118 passed, 1 xfailed | 33 min 25 s |
| Docs | 52 passed, 18 skipped | 10 min 55 s |
| Coverage, three tiers combined | 98 % (`fail_under` 95) | |
