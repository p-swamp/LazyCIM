"""A SPARQL backend over an in-process rdflib graph.

This is the backend with no optional dependencies: rdflib is already required,
so ``pip install LazyCIM`` is enough to load CIM/XML files and start querying.
:class:`~lazycim.backends.kgraphpy.KGraphPyBackend` does the same thing through
kgraphpy, which adds UUID canonicalisation and a git-sourced dependency.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from typing import TYPE_CHECKING, ClassVar, Self

from rdflib import Graph, URIRef

from lazycim._rdf import (
    DEFAULT_PUBLIC_ID,
    parse_into,
    result_to_sparql_json,
    to_term,
)
from lazycim.config import EnvSetting, env_list, env_required, env_str

from ..backend import GraphBackendModel, SparqlJsonResult

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from cimgraph.databases import SPARQLEndpointConnection

    from ..backend import Triple, TriplePattern


class InMemoryGraphBackend(GraphBackendModel):
    """A SPARQL backend over an in-process rdflib graph.

    Requires no optional extras. Reads and writes are local, so the round-trip
    cost the rest of the library optimises for is near zero here -- which makes
    this the backend to develop and test against, and
    :class:`~lazycim.backends.graphdb.GraphDBBackend` the one to deploy against.

    Parameters
    ----------
    name : str
        Client name, also the prefix ``from_env`` reads variables under.
    files : Iterable[str | Path] | None
        RDF files to load immediately. Equivalent to calling :meth:`load`.
    format : str | None
        An rdflib parser name. ``None`` lets rdflib infer it per file.
    public_id : str
        Base URI that ``rdf:ID`` fragments resolve against. The default is
        correct for CGMES; see :func:`lazycim._rdf.parse_into`.
    graph : Graph | None
        An existing graph to wrap rather than create. Useful for sharing one
        parse between several repositories.

    Examples
    --------
    >>> backend = InMemoryGraphBackend("nordic44", files=["Nordic44-HV_EQ.xml"])
    >>> backend.load("Equipment-AP-Voc-RDFS2020.rdf")  # doctest: +SKIP
    >>> repo = CIMRepository(backend, default_namespace=CIM)  # doctest: +SKIP
    """

    env_settings: ClassVar[tuple[EnvSetting, ...]] = (
        EnvSetting(
            "FILES",
            "Comma separated list of RDF files to load, such as eq.xml,tp.xml",
            required=True,
        ),
        EnvSetting(
            "FORMAT",
            "rdflib parser name; inferred from the file suffix when unset",
            default=None,
        ),
        EnvSetting(
            "PUBLIC_ID",
            "Base URI that rdf:ID fragments resolve against",
            default=DEFAULT_PUBLIC_ID,
        ),
    )

    def __init__(
        self,
        name: str = "memory",
        files: Iterable[str | Path] | None = None,
        *,
        format: str | None = None,
        public_id: str = DEFAULT_PUBLIC_ID,
        graph: Graph | None = None,
    ) -> None:
        self.name = name
        self.public_id = public_id
        self._graph = graph if graph is not None else Graph()

        if files:
            self.load(*files, format=format)

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    @property
    def graph(self) -> Graph:
        """The underlying rdflib graph, for anything this class does not wrap."""
        return self._graph

    def load(
        self,
        *sources: str | Path,
        format: str | None = None,
        public_id: str | None = None,
    ) -> Self:
        """Parse more RDF into the graph and return self, so calls chain.

        Parameters
        ----------
        *sources : str | Path
            Files to parse.
        format : str | None
            An rdflib parser name; inferred per file when ``None``.
        public_id : str | None
            Overrides the backend's base URI for these sources only.

        Returns
        -------
        Self
            This backend, so instance data and ontology can be loaded in one
            expression.

        Notes
        -----
        This is how the ontology gets in. LazyCIM resolves schema, validates
        writes and binds predicates from RDFS held in the *same* graph as the
        instance data, so a model that should support typed writes is loaded as
        ``backend.load(*instances).load(*profiles)``.
        """
        parse_into(
            self._graph,
            sources,
            format=format,
            public_id=self.public_id if public_id is None else public_id,
        )
        return self

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def execute(self, query: str) -> SparqlJsonResult:
        """Run a SPARQL query and return its results in SPARQL-JSON form."""
        return result_to_sparql_json(self._graph.query(query))

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def namespaces(self) -> dict[str, str]:
        """The prefixes bound in the graph, as ``{prefix: namespace IRI}``.

        Includes rdflib's own defaults (``xsd``, ``owl``, ...); the repository
        keeps only the ones the model uses.
        """
        manager = self._graph.namespace_manager
        return {prefix: str(uri) for prefix, uri in manager.namespaces()}

    def add_triple(self, subject: str, predicate: str, obj: object) -> None:
        """Add a single triple to the graph."""
        self._graph.add((URIRef(subject), URIRef(predicate), to_term(obj)))

    def remove_triple(
        self,
        subject: str | None,
        predicate: str | None = None,
        obj: object | None = None,
    ) -> None:
        """Remove triples matching the given pattern (``None`` is a wildcard)."""
        self._graph.remove(
            (
                URIRef(subject) if subject is not None else None,
                URIRef(predicate) if predicate is not None else None,
                None if obj is None else to_term(obj),
            )
        )

    def add_triples(self, triples: Iterable[Triple]) -> None:
        """Add many triples in one pass.

        Overridden rather than inherited so the repository's batch-capability
        probe takes this path, exercising the same code a networked backend
        would use.
        """
        for subject, predicate, obj in triples:
            self._graph.add((URIRef(subject), URIRef(predicate), to_term(obj)))

    def remove_triples(self, patterns: Iterable[TriplePattern]) -> None:
        """Remove every triple matching any of the given patterns."""
        for subject, predicate, obj in patterns:
            self.remove_triple(subject, predicate, obj)

    # ------------------------------------------------------------------
    # Export
    # ------------------------------------------------------------------

    def serialize(
        self,
        destination: str | Path | None = None,
        *,
        format: str = "pretty-xml",
    ) -> str | None:
        """Write the whole graph out, or return it as text.

        Parameters
        ----------
        destination : str | Path | None
            Where to write. Returns the serialisation as a string when ``None``.
        format : str
            Any rdflib serialiser name, such as ``pretty-xml`` or ``turtle``.

        Returns
        -------
        str | None
            The serialised graph when ``destination`` is ``None``.

        Warnings
        --------
        This dumps *one merged graph*, including any ontology loaded into it. It
        is not a CGMES profile export: CGMES requires an object's attributes to
        be split across EQ/SSH/TP/SV/OP files by the profile each attribute
        belongs to, and this method does no such splitting. Use it to inspect or
        round-trip a graph, not to produce a conformant CGMES file set.
        """
        if destination is None:
            return self._graph.serialize(format=format)

        self._graph.serialize(destination=str(destination), format=format)
        return None

    # ------------------------------------------------------------------
    # Configuration
    # ------------------------------------------------------------------

    @classmethod
    def from_env(cls, name: str = "memory", **overrides: object) -> Self:
        """Build a backend from ``{NAME}_`` environment variables.

        Reads ``{NAME}_FILES`` (required, comma separated), ``{NAME}_FORMAT``
        and ``{NAME}_PUBLIC_ID``.

        Parameters
        ----------
        name : str
            Client name, also the variable prefix.
        **overrides : object
            Constructor arguments taking precedence over the environment.

        Returns
        -------
        Self
            The configured backend.

        Raises
        ------
        MissingSettingError
            When a required setting is absent or blank.
        """
        # env_key upper-cases every key, so the case of these names is
        # invisible: no test can tell a mutated case apart.
        env_required(name, "FILES")  # pragma: no mutate
        files = env_list(name, "FILES")  # pragma: no mutate
        file_format = env_str(name, "FORMAT")  # pragma: no mutate
        public_id = env_str(name, "PUBLIC_ID", DEFAULT_PUBLIC_ID)  # pragma: no mutate

        return cls(
            name,
            files=overrides.get("files") or files,
            format=overrides.get("format") or file_format,
            public_id=overrides.get("public_id") or public_id,
        )

    def to_CIMGraph_backend(self) -> SPARQLEndpointConnection:
        """Wrap the graph as a CIMGraph connection.

        Raises
        ------
        ImportError
            When the optional ``cimgraph`` package is not installed.
        """
        try:
            from cimgraph.databases.rdflib import RDFlibConnection
        except ImportError as error:
            raise ImportError(
                "to_CIMGraph_backend() requires the 'cimgraph' package. "
                "Install it with: pip install cim-graph"
            ) from error

        connection = RDFlibConnection()
        connection.connection_obj = self._graph
        return connection

    # ------------------------------------------------------------------
    # Introspection
    # ------------------------------------------------------------------

    def __len__(self) -> int:
        """The number of triples in the graph."""
        return len(self._graph)

    def __repr__(self) -> str:
        return f"<InMemoryGraphBackend {self.name!r} triples={len(self._graph)}>"
