# Backends

See [Backends](../guide/backends.md) for choosing one, and
[Writing a backend](../internals/backend-protocol.md) for the contract.

## The Protocol

::: lazycim.backend.GraphBackendModel

## In-memory

::: lazycim.backends.memory.InMemoryGraphBackend

## GraphDB

::: lazycim.backends.graphdb.GraphDBBackend

## Fuseki

::: lazycim.backends.fuseki.FusekiBackend

## Oxigraph (embedded)

::: lazycim.backends.oxigraph.OxigraphBackend
    options:
      inherited_members: true

## Oxigraph (server)

::: lazycim.backends.oxigraph_server.OxigraphServerBackend
    options:
      inherited_members: true

## kgraphpy

::: lazycim.backends.kgraphpy.KGraphPyBackend

## Configuration helpers

::: lazycim.config
    options:
      show_root_heading: false
      members: true
