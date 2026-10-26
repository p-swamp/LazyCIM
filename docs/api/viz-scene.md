# Scene and renderer

A drawing is a list of primitives in page coordinates, so it can be checked
without looking at pixels, and any renderer only has to place each one.

## Scene

::: lazycim.viz.scene
    options:
      show_root_heading: false

## Building a scene

::: lazycim.viz.topology
    options:
      show_root_heading: false

## Label placement

::: lazycim.viz.declutter
    options:
      show_root_heading: false

## Symbols

::: lazycim.viz.symbols
    options:
      show_root_heading: false

## TikZ writer

::: lazycim.viz.render.tikz
    options:
      show_root_heading: false

## Plotly renderer

::: lazycim.viz.render.plotly
    options:
      show_root_heading: false

## matplotlib renderer

::: lazycim.viz.render.mpl
    options:
      show_root_heading: false

## Single-line diagrams

The scene builder, and the pure geometry under it: where links leave a bar, and
how they are routed. Both work on plain tuples in page coordinates and know
nothing about styles or renderers.

::: lazycim.viz.sld.builder
    options:
      show_root_heading: false

::: lazycim.viz.sld.ports
    options:
      show_root_heading: false

::: lazycim.viz.sld.router
    options:
      show_root_heading: false
