"""An embedded Oxigraph store, in this process.

Oxigraph parses and queries several times faster than rdflib, so it is the
backend to reach for with a large model or a model split into named graphs. It
runs in memory, or on disk when given a path, and needs the ``oxigraph`` extra.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import json
import uuid
from collections.abc import Iterable, Mapping
from pathlib import Path
from typing import ClassVar, Self

import pyoxigraph as ox

from lazycim._rdf import DEFAULT_PUBLIC_ID
from lazycim.config import EnvSetting, env_str
from lazycim.constants import DCAT_KEYWORD, DCTERMS_CONFORMS_TO, MD_PROFILE
from lazycim.graphs import MODEL_PREFIX, SCHEMA_PREFIX
from lazycim.sparql import has_dataset_clause

from ..backend import SparqlJsonResult
from ._loading import NamedGraphLoader
from ._sparql import SparqlUpdateBackend


class OxigraphBackend(SparqlUpdateBackend, NamedGraphLoader):
    """A SPARQL backend over an embedded ``pyoxigraph`` store.

    A commit is one SPARQL update, which Oxigraph applies as one transaction.

    Parameters
    ----------
    name : str
        Client name, also the prefix ``from_env`` reads variables under.
    path : str | Path | None
        A directory to keep the store in; in memory when ``None``. An existing
        store is opened, not emptied.
    union : bool
        Whether a query that names no graph sees every named graph, as an
        Oxigraph server started with ``--union-default-graph`` does. A query
        that names its graphs (``GRAPH``, ``FROM``) is unaffected.
    files : Iterable[str | Path] | None
        RDF files to load into the default graph straight away.

    Examples
    --------
    >>> backend = OxigraphBackend()  # doctest: +SKIP
    >>> backend.load_profiles({"EQ": "eq.xml", "SSH": "ssh.xml"})  # doctest: +SKIP
    >>> repo = CIMRepository(backend, graphs="discover")  # doctest: +SKIP
    """

    env_settings: ClassVar[tuple[EnvSetting]] = (
        EnvSetting(
            "OXIGRAPH_PATH",
            "Directory holding the store; the store is in memory when unset",
            default=None,
        ),
    )

    def __init__(
        self,
        name: str = "Oxigraph",
        path: str | Path | None = None,
        *,
        union: bool = True,
        files: Iterable[str | Path] | None = None,
    ):
        self.name = name
        self.union = union
        self.store = ox.Store(None if path is None else str(path))

        for file in files or ():
            self.load_file(file)

    # ------------------------------------------------------------------
    # Queries and updates
    # ------------------------------------------------------------------

    def execute(self, query: str) -> SparqlJsonResult:
        """Run a SPARQL query and return its answer as SPARQL-JSON.

        In union mode a query that names its graphs with ``FROM`` reads only
        those: pyoxigraph's union flag would otherwise override the clause.
        """
        union = self.union and not has_dataset_clause(query)
        result = self.store.query(query, use_default_graph_as_union=union)
        return json.loads(result.serialize(format=ox.QueryResultsFormat.JSON))

    def _update(self, sparql: str) -> None:
        self.store.update(sparql)

    def namespaces(self) -> dict[str, str]:
        """No prefixes: an Oxigraph store keeps none for a repository to read."""
        return {}

    # ------------------------------------------------------------------
    # Graphs and loading
    # ------------------------------------------------------------------

    def graph_names(self) -> list[str]:
        """The named graphs the store holds, sorted."""
        return sorted(graph.value for graph in self.store.named_graphs())

    def load_file(self, path: str | Path, graph: str | None = None) -> None:
        path = Path(path)
        self.store.bulk_load(
            path=str(path),
            format=self._format_of(path),
            base_iri=DEFAULT_PUBLIC_ID,
            to_graph=None if graph is None else ox.NamedNode(graph),
        )
        self._record(path, graph)

    def _load_by_header(self, path: Path, keywords: Mapping[str, str]) -> str:
        """Load into a scratch graph, read the header there, and move the file on.

        The header is read from the store itself, so the file is parsed once, by
        Oxigraph, and never by rdflib.
        """
        scratch = ox.NamedNode(f"urn:lazycim:loading:{uuid.uuid4().hex}")
        self.store.bulk_load(
            path=str(path),
            format=self._format_of(path),
            base_iri=DEFAULT_PUBLIC_ID,
            to_graph=scratch,
        )
        try:
            profiles = {
                quad.object.value
                for predicate in (MD_PROFILE, DCTERMS_CONFORMS_TO)
                for quad in self.store.quads_for_pattern(
                    None, ox.NamedNode(predicate), None, scratch
                )
            }
            keyword = self._choose_keyword(path, profiles, keywords)
            self.store.update(f"ADD <{scratch.value}> TO <{MODEL_PREFIX}{keyword}>")
        finally:
            self.store.remove_graph(scratch)
        self._record(path, f"{MODEL_PREFIX}{keyword}")
        return keyword

    def _load_vocabulary(self, path: str | Path) -> None:
        """Load into a scratch graph, read the keyword there, and move it on."""
        path = Path(path)
        scratch = ox.NamedNode(f"urn:lazycim:loading:{uuid.uuid4().hex}")
        self.store.bulk_load(
            path=str(path),
            format=self._format_of(path),
            base_iri=DEFAULT_PUBLIC_ID,
            to_graph=scratch,
        )
        try:
            keywords = sorted(
                quad.object.value
                for quad in self.store.quads_for_pattern(
                    None, ox.NamedNode(DCAT_KEYWORD), None, scratch
                )
            )
            graph = (
                f"{SCHEMA_PREFIX}{self._named(path, keywords[0] if keywords else None)}"
            )
            self.store.update(f"ADD <{scratch.value}> TO <{graph}>")
        finally:
            self.store.remove_graph(scratch)
        self._record(path, graph)

    @staticmethod
    def _format_of(path: Path) -> ox.RdfFormat:
        rdf_format = ox.RdfFormat.from_extension(path.suffix.lstrip(".").lower())
        if rdf_format is None:
            raise ValueError(f"Cannot tell the RDF format of {path.name}.")
        return rdf_format

    @classmethod
    def from_env(cls, name: str, **overrides) -> Self:
        path = env_str(name, "OXIGRAPH_PATH", default=None)  # pragma: no mutate

        return cls(name=name, path=path, union=overrides.get("union", True))
