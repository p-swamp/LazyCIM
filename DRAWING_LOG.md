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
