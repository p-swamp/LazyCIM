from __future__ import annotations

from typing import ClassVar, Self

from kgraphpy.graph import CIMGraph
from kgraphpy.utilities import load_graphs_from_cimxml
from rdflib import URIRef

from lazycim._rdf import result_to_sparql_json, to_term
from lazycim.config import (
    EnvSetting,
    env_list,
    env_required,
)

from ..backend import GraphBackendModel, SparqlJsonResult


class KGraphPyBackend(GraphBackendModel):
    env_settings: ClassVar[tuple[EnvSetting]] = (
        EnvSetting(
            "CIM_FILES",
            "Comma separated list of CIM files to load, such as file1.xml,file2.xml",
            required=True,
        ),
        EnvSetting(
            "ONTOLOGY_FILES",
            "Comma separated list of ontology files to load, such as file1.rdf,file2.rdf",
            required=False,
            default=None,
        ),
    )

    def __init__(
        self,
        name: str = "CIM",
        files: list[str] | None = None,
        ontology: list[str] | None = None,
    ):
        """
        Initialise a KGraphPy-backed CIM graph.

        Creates an empty ``kgraphpy`` ``CIMGraph``, loads the specified RDF
        files, and normalises CIM instance URIs to use a consistent public
        identifier.

        Args:
            name: Name of the backend instance.
            files: Iterable of RDF files to load into the graph.
            ontology: Optional ontology files to load into the graph.
            # format: RDF serialization format understood by RDFLib (for example
            #     ``xml`` or ``turtle``). If ``None``, RDFLib attempts to infer it.
            # public_id: Base URI used when parsing files and normalising instance
            #     identifiers.
        """
        self.name = name
        self.graph = CIMGraph()

        if files is None:
            files = []

        if ontology is not None:
            for rdf_file in ontology:
                self.graph.parse(rdf_file, format="xml")

        processors = load_graphs_from_cimxml(files)

        for processor in processors:
            # Merge namespaces
            for prefix, uri in processor.graph.namespace_manager.namespaces():
                self.graph.namespace_manager.bind(prefix, uri)

            # Add all triples from each graph
            self.graph += processor.graph

    def execute(self, query: str) -> SparqlJsonResult:
        """
        Execute a SPARQL query against the loaded graph.

        The query result is converted into a SPARQL JSON-compatible structure
        containing variable names and bindings.

        Args:
            query: SPARQL query string to execute.

        Returns:
            Query results in SPARQL JSON format.
        """
        return result_to_sparql_json(self.graph.query(query))

    def to_CIMGraph_backend(self):
        """
        Create a CIMGraph-compatible RDFLib connection.

        Returns:
            An ``RDFlibConnection`` instance backed by the current RDFLib graph.
        """
        from cimgraph.databases.rdflib import RDFlibConnection

        db = RDFlibConnection()
        db.connection_obj = self.graph  # self.connection_obj = Graph()
        return db

    def add_triple(self, subject: str, predicate: str, obj: object) -> None:
        """Add a single triple to the in-memory graph."""
        self.graph.add((URIRef(subject), URIRef(predicate), to_term(obj)))

    def remove_triple(
        self,
        subject: str | None,
        predicate: str | None = None,
        obj: object | None = None,
    ) -> None:
        """Remove triples matching the given pattern (``None`` acts as a wildcard)."""
        s = URIRef(subject) if subject is not None else None
        p = URIRef(predicate) if predicate is not None else None
        o = None if obj is None else to_term(obj)
        self.graph.remove((s, p, o))

    @classmethod
    def from_env(cls, name: str, **overrides) -> Self:
        """
        Build a client from ``{NAME}_`` environment variables.

        Reads ``{NAME}_CIM_FILES`` (required, comma separated).

        Args:
            name: Client name, also the variable prefix.
            **overrides: Constructor arguments taking precedence over the
                environment. Currently only ``files`` is supported.

        Returns:
            The configured client, with both CIM files and ontology files loaded if provided.

        Raises:
            MissingSettingError: When a required setting is absent or malformed.
        """
        # env_key upper-cases every key, so the case of these names is
        # invisible: no test can tell a mutated case apart.
        env_required(name, "CIM_FILES")  # pragma: no mutate
        files = env_list(name, "CIM_FILES")  # pragma: no mutate
        ontology = env_list(name, "ONTOLOGY_FILES")  # pragma: no mutate

        return cls(
            name,
            files=overrides.get("files") or files,
            ontology=overrides.get("ontology") or ontology,
        )
