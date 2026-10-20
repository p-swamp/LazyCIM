# Drawing feature: development log

What was built on `feature/drawing_features`, in order, and the decisions taken
along the way. Newest entries last. Plan: `~/.claude/plans/i-would-like-you-parsed-reef.md`.

## Phase 0 and 1 (done before this log started)

- Pinned `Nordic44-HV_DL.xml` and the DiagramLayout RDFS; added the `viz` extra
  (networkx, matplotlib, plotly) to `tests`, `dev` and `docs`.
- `lazycim.viz`: GridGraph, extraction with bulk projections, selections, layouts
  (stress / radial / layered, JSON sidecar), styles and presets, overlays, scene,
  label placement, matplotlib renderer, `draw_topology`, `CIMQuery.draw`.
- Docs: guide `docs/guide/drawing.md` with figures rendered at build time, API pages.

Decisions: stress layout implemented in numpy (networkx Kamada-Kawai needs scipy);
equipment classes discovered from terminals; open switches hidden above
connectivity-node level; attachments hidden above 10 nodes per inch; topological
islands added as containers.

## Autonomous session (user away)

Rules kept: TDD, small conventional commits with sign-off, no push, no Claude
attribution. Open questions go to three Opus 5.5 agents; their decision is
recorded here.

### Phase 2 (geography, diagrams, results, more outputs)

Done, each as its own commit with tests:

- `layout/geo.py`: GL positions, equirectangular or Mercator projection; nodes in
  one substation spread on a small circle; a line's inner points become waypoints.
  `draw_topology(layout_method="geographic")`.
- `layout/dl.py`: DiagramLayout positions (`list_diagrams`, `dl_layout`);
  y-down diagrams are turned over; busbar-like nodes sit at their middle.
  `draw_topology(layout_method="diagram", diagram=...)`.
- `layout/stations.py`: shared "spread nodes around one point" helper, used by both.
- `results.py`: `sv.voltage`, `sv.angle`, `loading`, `flow_arrows` by name, read
  with bulk projections.
- `render/tikz.py`: plain TikZ, `.tex` (standalone) and `.tikz`. Checked by compiling
  it in a TeX Live container (Podman).
- `render/plotly.py`: interactive figure, hover with mRID, name, voltage, values; `.html`.
- `overlay.outline()`: hull of the nodes, no map data.

Decisions:

- TikZ is raw TikZ, not circuitikz: symbols are drawn from the same shapes as the
  PDF, so the outputs agree, and there is no extra package. circuitikz names from
  the plan were dropped.
- A geographic or diagram layout cannot be combined with `layout=`; nodes without a
  position are placed among those with one; a model with none falls back to an
  automatic layout with a warning.
- Bus-level graphs take the position of their substation in a diagram, because
  diagrams draw substations. A diagram that draws a node itself is preferred.
- Plotly ids and hover come from the Scene (`meta["values"]`) and the graph.

Found and fixed along the way: midpoint of bent lines (`_along`) was wrong for
unequal segments; docs build exposed that bus-level graphs got no diagram positions.

Caveats: loading is read at the first terminal with a result and the voltage of the
first node, so a transformer's loading may be on the wrong side; 1.6 p.u. appears
on some Nordic44 branches. Not checked against a reference power flow.

## Phase 3 design (decided by three Opus 5.5 reviewers, majority)

Question put to three independent agents: how to build the single-line diagram
(IEEE 39-bus / Kundur two-area look). Unanimous or 2-of-3 decisions:

1. **Bus level.** One topological node is one bar. Node-breaker detail (bays,
   breakers, disconnectors) is Phase 4. An SLD at connectivity-node level is refused
   with a clear error (3/3).
2. **Bars.** `Layout.bars = {node_id: (orientation, length)}`, optional, round-tripped
   through the sidecar and filled from CIM diagram busbar extents. Without it,
   `length = max(min, (ports + 1) * pitch)` with evenly spaced ports. Port order:
   by the far end's coordinate along the bar axis, ties by id; links above/below by
   where the far end is; attachments on the side with fewer links (3/3).
3. **Routing.** Deterministic channel routing, no grid A*: port, stub, one horizontal
   jog (Z), vertical into the other port; left-edge track assignment in a channel;
   same-row links as a U over the row; layout waypoints win, with one elbow inserted
   between non-axis-aligned points (3/3).
4. **Automatic layout.** Stress layout snapped to a grid, not voltage rows (2/3: IEEE 39
   is almost all 345 kV so rows give one huge row). Layered stays an option. The
   automatic result is "readable, not pretty"; the real workflow is auto -> save
   sidecar -> hand-edit -> reload (2/3 stressed this).
5. **Equipment.** Attachments on perpendicular stubs at their own ports; inline
   two-winding transformer / series compensator at the middle of the longest
   segment of the routed link, rotated to it; three-winding at the junction; no
   switches at bus level (3/3).
6. **Callouts and area braces.** Reviewers split (build, defer, put in sidecar).
   Decision: build the core first, then add them as overlays that reference
   element ids (`overlay.callout`, `overlay.brace`), because the user's examples
   need them.
7. **Testing.** Assert on Scene primitives (orthogonal segments, ends on ports, unique
   ports, symbols on their link, no overlapping tracks); one or two golden dumps.

Noted for Phase 4: topology processing regenerates TopologicalNode mRIDs when switch
states change, so a sidecar keyed by them can silently stop matching. Key bars by
BusbarSection or ConnectivityNode there.

### Phase 3 (single-line diagram), built as decided above

- `Layout.bars` (orientation + length per node) with sidecar round trip; `dl_layout`
  fills it from diagram objects drawn as lines.
- `sld/ports.py`, `sld/router.py`: pure geometry, no style or renderer. Ports by far-end
  order; Z / U / loop / L routes; tracks per channel; waypoints with elbows.
- `sld/builder.py`: subclass of the topology builder (hooks added there: `_middle`,
  `_attachment_symbol`, `_halo_node`, `_extra_inset`, `_node_extent`), bars as thick
  polylines of kind `bar`, links stay kind `branch` so every overlay keeps working.
- `layout_method="grid"`: stress layout, spread 1.6x, snapped to whole cells.
- `draw_sld`, `CIMQuery.draw("sld")`; `generator_ac` symbol (circle with a sine).
- Overlays: `callout(text, near, to=None, arrow=True, side=None)` and `brace(*ids,
  label, side)`; `side` confines a callout box to one direction.
- Plotly hover on bars; TikZ and matplotlib needed nothing new.
- Goldens: `tests/unit/viz/golden/*.jsonl`, regenerated with `LAZYCIM_UPDATE_GOLDEN=1`.

Decisions beyond the reviewers' answers:

- **End ports.** A link to a bar directly in line (next bar in the row, or directly
  above/below a vertical bar) leaves from the nearest end of the bar and runs
  straight. Found by drawing the user's two-area example and seeing the jogs.
- **Vertical bars:** attachments take the lower ports, so loads hang below the line.
- **Links keep kind `branch`**, bars are `bar`: reusing all overlay code beat the
  reviewers' suggested `link` kind.
- Same-direction nested Z links must cross once; a single jog cannot avoid it (tested
  and documented, not hidden).
- The automatic SLD of Nordic44 is crowded (many circuits between few substations).
  Left honest in the docs; the sidecar round trip is the intended way to a good figure.

Known limits: callouts are placed by the label placer, so exact placement needs `side`;
attachments on a vertical bar share the bar's side with its links; no crossing
minimisation; bar overlaps are reported (`scene.meta["bar_overlaps"]`), not repaired.

## Mutation testing

mutmut 3.8 ran in a container over the whole `lazycim.viz` package (Phase 1 first,
then Phase 2/3 modules). Survivors were triaged by diffing each mutated function.

- Logic survivors (selection, labels, overlays, graph, extraction, layout geometry,
  style, topology geometry helpers) got targeted tests: `test_mutation_gaps.py`,
  `test_extract_structure.py` and the goldens in `tests/unit/viz/golden/`.
- Most remaining survivors are cosmetic: message text, sizes, offsets, colours,
  numerical internals of the stress solver, Plotly trace styling. They are left alone
  on purpose; pinning them would freeze taste, not behaviour.
- The Phase 2/3 run (sld, results, geo, dl, stations, tikz, plotly) finished with
  the survivors still to be triaged, mainly in `render.plotly`, `sld.builder`,
  `sld.router`, `render.tikz` and `layout.dl`. Not yet triaged: next step if
  desired.

## Rework (2026-10-20): rebase, slim, API, docs

Plan: `~/.claude/plans/i-would-like-you-indexed-tulip.md`, on branch
`experiment/drawing_api_rework`. `experimentation/drawing_features` is left as it
was. Only `lazycim.viz` changes; core LazyCIM stays as on main. Each phase ends
with a local tag `drawing-rework/phaseX`.

Baseline before the rework: `src/lazycim/viz` 7,854 lines, viz tests 8,552 lines.

### Phase A: rebase on main

The 62 commits replayed onto main (`eb0b3da`, 0.2.2). Every conflict was
resolved by keeping both sides:

- `query.py`: `draw()` sits before main's `to_dataframe(..., *, fresh=False)`.
- `mkdocs.yml`, `docs/start/install.md`, `README.md` and
  `docs/project/contributing.md`: main's entries plus the drawing ones.
- `docs/guide/profiles.md`: main's wording and keyword check, with DL added
  (eight profiles).

On main a class query also returns instances of its subclasses. That broke two
assumptions in viz, each fixed test-first:

- `extract._project` and level detection now read the exact `rdf:type`. A
  parent class read after its subclass would otherwise relabel the subclass's
  objects; for example, every ConformLoad became an EnergyConsumer.
- The DL reader asks for `DiagramObject` without `TextDiagramObject`, so a text
  label can no longer replace an element's position.

Also fixed:

- A `DiagramObjectPoint` without a `sequenceNumber` (optional in CIM) crashed
  the diagram layout on NaN.
- A switch with only `normalOpen` was drawn with an unknown state. It now
  follows `lazycim.sim.topology.switch_states`: `open` wins, then `normalOpen`.

Decisions taken overnight:

- `switch_states` itself is not reused. It costs eight queries per drawing,
  keys switches by mRID where viz uses URIs, and loses viz's reading of
  `"true"` strings in CIM/XML without RDFS. viz applies the same rule inside the
  projection it already makes.
- `GroundDisconnector` stays in the switch table. With one terminal it never
  forms a branch, so nothing is drawn differently from `sim.topology`.

The DL file the branch adds to the demo corpus left stale counts in tests and
pages that came from main: the export and Oxigraph integration tests, and the
backends and named-graphs guides. Each now lists DL, folded into the commits
that pinned and counted the DL file, so every commit stays green. DL
round-trips byte for byte, like the other five files.

Checkpoint (`drawing-rework/phaseA`):

| Layer | Result |
| --- | --- |
| Unit (`tests/unit`) | 3,449 passed, plus the 7 new viz tests |
| Integration (`-m integration`) | 141 passed, 3 skipped, 1 xfailed, once the DL counts were fixed |
| Performance and default integration | 31 passed |
| Docs (`-m docs`) | 57 passed, 25 skipped, once the DL counts were fixed |
| `mkdocs build --strict` | built |

### Phase B: slim the internals

Each step was one or two commits, and the scene goldens stayed byte-identical
throughout:

- `viz/geometry.py`: `unit`, `along`, `centroid`, `hull`, padded hulls, boxes
  and symbol placement, which the builders and renderers each had copies of.
  The geometry tests moved out of `test_mutation_gaps.py`.
- `viz/render/_common.py`: symbol placement, glyph size, halo, box and region
  styling, shared by matplotlib, Plotly and TikZ. One gray ramp and one
  colormap lookup in `style`. matplotlib's three render-and-save functions
  became `write_scene`, and only `Figure.save` checks extensions.
- `viz/builder/`: the scene builder as a package. `base` is the builder,
  `overlays` and `legend` are layers mixed into it, and `ink` holds colours,
  sizes and z-order. `prepare()` does the entry checks both kinds repeated.
  `_symbol` replaces nine eleven-argument `SymbolRef` calls, the topology and
  SLD kinds share how an attachment hangs, and `_tint` picks a value overlay's
  colour in one place. `topology.py` is the topology entry point only.
- `viz/_read.py`: `table`, `scalar`, `number` and `ordered_points`. Every viz
  table, the solved-case ones included, is now read by its exact class.
- The symbol-set plug-in point is gone (one `SYMBOLS` table), and so is a dead
  argument of the stress solver.

Fixed along the way, test-first: the GL reader crashed on a `PositionPoint`
without a `sequenceNumber`, as the DL reader had.

Outputs: every renderer's output is byte-identical except two. The inline SVG
colour bar now uses the style's dpi, like a saved SVG, and the notebook PNG
carries the Creator tag a saved PNG always had.

Decisions taken overnight:

- The package is `viz/builder`, not `viz/build`. `.gitignore` ignores `build/`
  and ruff skips directories of that name.
- The kind hooks (`_middle`, `_request`, `_node_extent`, `_halo_node`,
  `_extra_inset`, `_attachment_symbol`) stay. Each is a place where the SLD kind
  differs from the topology kind, and the plan's registered kinds build on them.
- `meta["scale"]` stays. Bar lengths in a sidecar are in layout units, and it is
  the only way to relate them to page points. Phase C documents it.
- Deferred to Phase C, because each changes a format Phase C changes anyway:
  `Region.dashed` (a golden field), `Layout.coordinate_system` (sidecar), the
  unused level and kind literals (C3), and making constants private (C5, with
  `__all__`).

Line counts: `src/lazycim/viz` went from 7,854 to 7,913 lines. The duplication
is gone, but the shared modules that replace it came with module docstrings
and headers, so the line count did not drop. Viz tests went from 8,552 to
8,671 lines (new geometry and reader tests).

Checkpoint (`drawing-rework/phaseB`): unit and performance 3,503 passed; Nordic44
viz integration 18 passed; drawing docs pages passed; `mkdocs build --strict`
built.
