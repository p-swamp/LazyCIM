# Drawing

The entry points for drawing a grid. To get going, see
[Drawing in five minutes](../guide/drawing/index.md). The other modules have their
own pages: [graph](viz-graph.md), [select](viz-select.md),
[layout](viz-layout.md), [style](viz-style.md), [overlay](viz-overlay.md) and
[scene and renderer](viz-scene.md).

Needs the `viz` extra: `pip install 'LazyCIM[viz]'`.

## Cheat sheet

`draw(source, ...)`, `draw_topology`, `draw_sld` and `query.draw(kind, ...)`
take:

| Argument | Takes | Default |
| --- | --- | --- |
| `kind` | `"topology"`, `"sld"`, or a [registered kind](../guide/drawing/kinds.md) | `"topology"` |
| `select` | a query, objects, mRIDs, or a `select.*` selection | the whole model |
| `level` | `"bus"`, `"node"`, `"substation"`, or `L.TopologicalNode`, `L.ConnectivityNode`, `L.Substation` | `"auto"` |
| `layout` | a name, `layout.geographic()` / `diagram()` / `radial()`, a `Layout`, or a sidecar path | `"auto"` |
| `style` | a preset such as `"ieee_2col"` or `"ieee_2col_gray"`, or a `Style` | `"ieee_1col"` |
| `labels` | `"stations"`, `"nodes"`, `"none"` | the kind's |
| `overlap` | `"drop"` or `"keep"` a label with no room | `"drop"` |
| `title`, `legend` | a title above; the legend on or off | none; on |
| `attachments` | draw loads, generators and shunts | unless crowded |
| `switches` | draw switches | at node level only |
| `seed` | makes automatic layouts reproducible | `0` |

A `Figure`'s methods change it in place and return it:

| Method | Adds or does |
| --- | --- |
| `values(data or "voltage" / "angle" / "loading", label=, cmap=, vmin=, vmax=, target=)` | colour per element, and a colour bar |
| `flows(data=None)` | flow arrows, from the solved case by default |
| `highlight(*targets, color=)` | a halo |
| `callout(text, near, to=, side=, arrow=, box=)` | a note |
| `region(*targets, label=, margin=)` | an outline; no targets: the whole drawing |
| `brace(*targets, label=, side=)` | a labelled brace |
| `land(source=None, sea=, fill=, edge=, colors=, by=)` | land and sea under a map |
| `mark(*targets, kind="fault")` | a fault or outage symbol |
| `draw()` | builds the drawing now |
| `save(path, dpi=, transparent=)` | writes `.pdf`, `.svg`, `.png`, `.tex`, `.tikz` or `.html` |
| `show()`, `to_svg()`, `to_tikz()`, `to_plotly()`, `to_matplotlib()` | shows it, or hands it over |

## draw

::: lazycim.viz.drawing.draw

## draw_topology and draw_sld

::: lazycim.viz.drawing.draw_topology

::: lazycim.viz.drawing.draw_sld

## Figure

::: lazycim.viz.figure.Figure

## Kinds of drawing

::: lazycim.viz.kinds
    options:
      show_root_heading: false
      members:
        - register_kind
        - unregister_kind
        - kinds
        - DrawingKind

## Query shortcut

::: lazycim.query.CIMQuery.draw
