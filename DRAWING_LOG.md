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
