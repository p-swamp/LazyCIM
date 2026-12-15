"""A CGMES store with one named graph per profile, the layout a central graph uses.

Each instance file of the mini exchange sits in ``cgmes:model:<keyword>`` and
each vocabulary in ``cgmes:schema:<keyword>``. ``union`` chooses whether a
query without GRAPH sees every graph (Oxigraph's ``--union-default-graph``,
GraphDB) or only the empty default graph (Oxigraph's default).

:class:`DatasetSparqlBackend` speaks SPARQL text to that dataset through the
GraphDB backend's own query and update code, so a test sees exactly what a
server would receive.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import TYPE_CHECKING

from rdflib import Dataset, Graph, URIRef

from lazycim._rdf import parse_into, result_to_sparql_json
from lazycim.backends.graphdb import GraphDBBackend
from lazycim.export import vocabulary_source

from .cgmes_mini import EQ_FILE, SSH_FILE, TP_FILE, VOCABULARY_FILES

if TYPE_CHECKING:
    from lazycim.backends.oxigraph import OxigraphBackend

MODEL_FILES = {"EQ": EQ_FILE, "SSH": SSH_FILE, "TP": TP_FILE}


def model_graph(keyword: str) -> str:
    return f"cgmes:model:{keyword}"


def schema_graph(keyword: str) -> str:
    return f"cgmes:schema:{keyword}"


def cgmes_dataset(
    *,
    union: bool,
    model_files: Mapping[str, Path] = MODEL_FILES,
    vocabulary_files: Iterable[Path] = VOCABULARY_FILES,
) -> Dataset:
    """One named graph per profile and per vocabulary; the mini exchange by default.

    ``model_files`` maps each profile keyword to its instance file.
    """
    dataset = Dataset(default_union=union)
    for keyword, path in model_files.items():
        target = dataset.graph(URIRef(model_graph(keyword)))
        for triple in parse_into(Graph(), [path], format="xml"):
            target.add(triple)
    for path in vocabulary_files:
        source = vocabulary_source(path)
        target = dataset.graph(URIRef(schema_graph(source.keyword or path.stem)))
        for triple in source.triples:
            target.add(triple)
    return dataset


def exact_view(dataset: Dataset) -> Dataset:
    """The same store, with the default graph being only itself, never a union."""
    return Dataset(store=dataset.store, default_union=False)


def graph_triples(dataset: Dataset, graph: str | None) -> set:
    """Every triple of one named graph, or of the real default graph for ``None``."""
    view = exact_view(dataset)
    target = view.default_graph if graph is None else view.graph(URIRef(graph))
    return set(target)


class DatasetSparqlBackend(GraphDBBackend):
    """The GraphDB backend, answered by a local dataset instead of HTTP.

    Updates go through a view whose default graph is only itself: an update
    without GRAPH then writes the real default graph, as Oxigraph does even in
    union mode.
    """

    def __init__(self, dataset: Dataset):
        super().__init__("http://dataset.invalid/repository", name="dataset")
        self.dataset = dataset
        self._writer = exact_view(dataset)
        self.queries: list[str] = []
        self.updates: list[str] = []

    def execute(self, query: str):
        self.queries.append(query)
        return result_to_sparql_json(self.dataset.query(query))

    def namespaces(self) -> dict[str, str]:
        return {}

    def _update(self, sparql: str) -> None:
        self.updates.append(sparql)
        # rdflib's Dataset cannot run INSERT DATA without GRAPH; such an
        # update is all about the default graph, so it runs there directly.
        target = self._writer if "GRAPH" in sparql else self._writer.default_graph
        target.update(sparql)


def oxigraph_copy(dataset: Dataset) -> OxigraphBackend:
    """An in-memory Oxigraph store holding every quad of ``dataset``, without union."""
    import pyoxigraph as ox

    from lazycim.backends.oxigraph import OxigraphBackend

    backend = OxigraphBackend(union=False)
    backend.store.load(
        exact_view(dataset).serialize(format="nquads").encode(),
        format=ox.RdfFormat.N_QUADS,
    )
    return backend
