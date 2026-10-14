# Namespace and named-graph work: baseline (phase 0)

Measured 2026-10-12, before any change to `src/`. The trees compared:

| Name | Ref | Commit |
|---|---|---|
| main | `LFE/main` (local ref; fetch was not possible) | db18e26 |
| fix | `fix/rdf-terms-and-literals` (not yet rebased) | 8b7eb95 |
| tip | `feature/polymorphic-queries-and-docs` (not yet rebased) | 6d07ed4 |

Each tree's `src/` was exported with `git archive` and imported through `PYTHONPATH`.
Times are min and median of 5 runs, each on a fresh repository. This laptop varies
2–4x between runs, so read min first. Query counts come from `repo.measure()`.

## Setup

- **Server:** the official Oxigraph image, tag `0.5.11`, linux/amd64 digest
  `sha256:858bd397956078d99e4c8ab045004007cc9fbb30f79c952044b8df9dfb4cf4e5`. That digest is the amd64
  entry of the index ghcr.io serves for the tag (`sha256:7532c1f9…`). The image was built 40 minutes after
  the v0.5.11 GitHub release was published. It runs under podman.
- **Stores:** built with `benchmarks/spikes/build_oxigraph_nquads.py` and loaded with `oxigraph load`.
  - Nordic44 sits in one named graph per profile (`cgmes:model:EQ|TP|SSH|SV|GL`), repeated N times under
    fresh instance IRIs.
  - The CGMES 3.0 RDFS sits in `cgmes:schema:EQ|EQBD|GL|SSH|SV|TP` (11,102 quads).
  - Scale 1 (`store1`) has 29,707 quads. Scale 20 (`store20`) has 444,705 quads.
  - rdflib drops duplicate triples within each graph, which is why scale 20 is a little under the audit's
    474k.
- **Network:**
  - Under podman on Windows, the localhost port relay adds a ~43 ms delayed-ACK stall to most POSTs. A GET
    takes 0.7 ms but is refused above about 8 kB.
  - The server is therefore published on the podman VM address (`-p 172.25.41.77:7878:7878`) and reached
    there (`OXIGRAPH_URL`). The POST round trip there is 2.0–2.9 ms flat, from 100 B to 128 kB.
- **Client:** `GraphDBBackend` pointed at `/query` and `/update`
  (`benchmarks/spikes/compare_over_oxigraph.py`).

## Oxigraph, union default graph on (`--union-default-graph`)

Scale 20 (444.7k quads):

| Operation | main | fix | tip | tip, aliases off | tip, explicit |
|---|---|---|---|---|---|
| First query (count lines) | 3.8 / 15.0 ms, 1 q | 11.9 / 14.7 ms, 1 q | **9,400 / 9,715 ms, 4 q** | 31.5 / 42.2 ms, 3 q | 16.7 / 26.3 ms, 2 q |
| Second query | 1.9 ms, 1 q | 2.0 ms, 1 q | 2.0 ms, 1 q | 2.1 ms, 1 q | 2.0 ms, 1 q |
| `ACLineSegments.all()` | 421 / 488 ms, 22 q | 416 / 568 ms, 22 q | **1,873 / 2,054 ms, 22 q** | 652 / 829 ms, 22 q | 601 / 686 ms, 22 q |
| Breakers `.all()` + `.open` | 142 / 153 ms, 11 q | 150 / 212 ms, 11 q | 563 / 615 ms, 11 q | 254 / 275 ms, 11 q | 231 / 237 ms, 11 q |
| Walk 20 lines → terminals → node | 191 / 237 ms, 126 q | 201 / 224 ms, 126 q | 298 / 377 ms, 126 q | 253 / 328 ms, 126 q | 264 / 273 ms, 126 q |
| Flip one breaker + commit | 5.2 ms, 2 updates | 5.1 ms, 2 updates | 6.0 ms, 2 updates | 6.5 ms, 2 updates | 5.7 ms, 2 updates |

Scale 1 (29.7k quads):

| Operation | main | fix | tip | tip, aliases off | tip, explicit |
|---|---|---|---|---|---|
| First query | 13.1 ms, 1 q | 14.0 ms, 1 q | **192.5 ms, 4 q** | 30.0 ms, 3 q | 23.0 ms, 2 q |
| `ACLineSegments.all()` | 30.3 ms, 10 q | 31.8 ms, 10 q | 30.9 ms, 10 q | 31.9 ms, 10 q | 31.6 ms, 10 q |
| Breakers `.all()` + `.open` | 16.7 ms, 7 q | 16.3 ms, 7 q | 16.0 ms, 7 q | 15.9 ms, 7 q | 17.1 ms, 7 q |
| Walk 20 lines | 109 ms, 86 q | 116 ms, 86 q | 116 ms, 86 q | 138 ms, 86 q | 119 ms, 86 q |
| Flip + commit | 2 updates | 2 updates | 2 updates | 2 updates | 2 updates |

**Where the flipped breaker ends up** (the same at both scales). The SSH graph held `false` (plain literal)
before the flip.

| Tree | Updates sent | SSH graph after | GRAPH-less (union) view after |
|---|---|---|---|
| main | `DELETE DATA { … "false"^^xsd:boolean … }` (misses the stored plain `"false"`) + `INSERT DATA { … "true"^^xsd:boolean }` | `false` | `false`, `true`^^boolean: **two values** |
| fix, tip | `DELETE DATA { … "false" }` + `INSERT DATA { … "true" }`, both default graph | `false` | `false`, `true`: **two values** |

The exact-term fix gets the spelling right; every tree still writes to the default graph.

## Oxigraph, union default graph off

Every tree sees an empty store (0 lines, 0 breakers) at both scales, because no query names a graph. The tip
still pays its 4 discovery queries on the first query: 10.8 ms at scale 1 and 8.9 ms at scale 20, over an
empty default graph.

## In memory (`compare_branches.py`, Nordic44 in an rdflib graph)

| Operation | main | fix | tip |
|---|---|---|---|
| `load_nordic44` | 305 ms | 327 ms | 287 ms |
| First query | 2.8 ms, 1 q | 2.8 ms, 1 q | **3,769 ms, 4 q** |
| `ACLineSegments.all()` | 92 ms, 10 q | 68 ms, 10 q | 67 ms, 10 q |
| Breakers `.all()` + `.open` | 67 ms, 11 q | 42 ms, 11 q | 43 ms, 11 q |
| Walk 20 lines | 355 ms, 109 q | 386 ms, 109 q | 339 ms, 105 q |
| Flip all breakers + commit | 38 ms, 11 q | 41 ms, 11 q | 47 ms, 11 q |
| Count ConductingEquipments | 2.2 ms, 1 q | 2.7 ms, 1 q | 7.5 ms, 1 q |

## What this baseline shows

1. **The tip's first query grows with the store.** It takes 193 ms at scale 1 and 9.4 s at scale 20
   (×49 for ×15 data); main is flat at about 4–13 ms. `namespace_aliases="off"` brings it to 3 queries and
   32 ms, `explicit` to 2 queries and 17 ms; neither reaches main's 1 query.
2. **The tip also makes each value fetch heavier.** At scale 20, `.all()` sends the same 22 queries as main
   but takes 1.9 s, against 0.42 s on main. With aliases off it is still 0.65 s. At scale 1 the trees are
   level, so the extra cost grows with the store. To be explained in phases 4 and 5.
3. **Query counts:** main and fix are equal everywhere; the tip only adds the first-query discovery. The
   count targets for later phases are main's.
4. **Writes ignore named graphs.** The edit lands in the default graph, and the union view holds two values.
   The single-value commit takes 2 update requests in every tree.
5. **Without the union default graph, LazyCIM reads nothing.**

## Tests

- **main (db18e26):**
  - Default and integration tiers: 1840 passed, 26 xfailed (`-m "not docs"`, 9 min 54 s).
  - Docs tier: 51 passed, 17 skipped.
- **tip (6d07ed4, all tiers):** 2181 passed, 16 skipped, 1 xfailed (24 min 16 s).
- **No test fails on either ref in this environment** (`%USERPROFILE%\.venvs\LazyCIM`, kgraphpy installed).
  The 8 kgraphpy failures expected from earlier runs do not occur here, so the baseline to keep is
  "nothing fails".
