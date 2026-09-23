from __future__ import annotations

from typing import ClassVar, Self

from kgraphpy.graph import CIMGraph
from kgraphpy.utilities import load_graphs_from_cimxml
from rdflib import BNode, Literal, URIRef

from lazycim.config import (
    EnvSetting,
    env_list,
    env_required,
)

from ..backend import GraphBackendModel, SparqlJsonResult


class RdflibGraphBackend(GraphBackendModel):
    env_settings: ClassVar[tuple[EnvSetting]] = (
        EnvSetting(
            "CIM_FILES",
            "Comma separated list of CIM files to load, such as file1.rdf,file2.rdf",
            required=True,
        ),
        # EnvSetting(
        #     "CIM_FORMAT",
        #     "Format of the CIM files, such as xml or turtle",
        #     required=False,
        #     default="xml",
        # ),
        # EnvSetting(
        #     "CIM_PUBLIC_ID",
        #     "Public ID to use for CIM instances",
        #     required=False,
        #     default="urn:cim",
        # ),
    )

    def __init__(self, name: str = "CIM", files=None):  # format=None, public_id=None):
        """
        Initialise an RDFLib-backed CIM graph.

        Creates an empty RDFLib graph, loads the specified RDF files, and
        normalises CIM instance URIs to use a consistent public identifier.

        Args:
            name: Name of the backend instance.
            files: Iterable of RDF files to load into the graph.
            # format: RDF serialization format understood by RDFLib (for example
            #     ``xml`` or ``turtle``). If ``None``, RDFLib attempts to infer it.
            # public_id: Base URI used when parsing files and normalising instance
            #     identifiers.
        """
        self.name = name
        self.graph = CIMGraph()
        # self.public_id = public_id.rstrip("#")|

        if files is None:
            files = []

        processors = load_graphs_from_cimxml(files)

        for processor in processors:
            # Merge namespaces
            for prefix, uri in processor.graph.namespace_manager.namespaces():
                self.graph.namespace_manager.bind(prefix, uri)

            # Add all triples from each graph
            self.graph += processor.graph

        # self._normalise_instance_uris()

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
        raw_result = self.graph.query(query)

        vars_ = [str(v) for v in raw_result.vars]

        bindings = []
        for row in raw_result:
            binding = {}

            for var, value in zip(vars_, row, strict=True):
                if value is not None:
                    binding[var] = self._convert_term(value)

            bindings.append(binding)

        return {"head": {"vars": vars_}, "results": {"bindings": bindings}}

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
        self.graph.add((URIRef(subject), URIRef(predicate), self._to_rdflib_term(obj)))

    def remove_triple(
        self,
        subject: str | None,
        predicate: str | None = None,
        obj: object | None = None,
    ) -> None:
        """Remove triples matching the given pattern (``None`` acts as a wildcard)."""
        s = URIRef(subject) if subject is not None else None
        p = URIRef(predicate) if predicate is not None else None
        o = None if obj is None else self._to_rdflib_term(obj)
        self.graph.remove((s, p, o))

    @staticmethod
    def _to_rdflib_term(value: object):
        """Convert a Python value into an rdflib term for writing."""
        if isinstance(value, (URIRef, Literal, BNode)):
            return value
        if isinstance(value, str) and value.startswith(("http://", "https://", "urn:")):
            return URIRef(value)
        return Literal(value)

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
            The configured client.

        Raises:
            MissingSettingError: When a required setting is absent or malformed.
        """
        env_required(name, "CIM_FILES")

        return cls(
            name,
            files=overrides.get("files") or env_list(name, "CIM_FILES"),
        )

    # def _normalise_instance_uris(self):
    #     """
    #     Normalise CIM instance URIs throughout the graph.

    #     Rewrites subjects and objects representing CIM instances so that blank
    #     instance fragments are consistently referenced using the configured
    #     public identifier.
    #     """
    #     replacements = []
    #     for subject, predicate, obj in self.graph:
    #         new_subject = self._canonical_instance_uri(subject)
    #         new_obj = self._canonical_instance_uri(obj)

    #         if (new_subject, new_obj) != (subject, obj):
    #             replacements.append(
    #                 (
    #                     (subject, predicate, obj),
    #                     (new_subject, predicate, new_obj),
    #                 )
    #             )

    #     for old_triple, new_triple in replacements:
    #         self.graph.remove(old_triple)
    #         self.graph.add(new_triple)

    # def _canonical_instance_uri(self, term):
    #     """
    #     Convert a URI reference to its canonical CIM instance URI.

    #     URI fragments beginning with ``_`` are rewritten to use the configured
    #     public identifier. Non-URI terms are returned unchanged.

    #     Args:
    #         term: RDF term to normalise.

    #     Returns:
    #         The canonicalised RDF term.
    #     """
    #     if not isinstance(term, URIRef):
    #         return term

    #     value = str(term)
    #     fragment = None
    #     if value.startswith("#"):
    #         fragment = value[1:]
    #     elif "#" in value:
    #         fragment = value.rsplit("#", 1)[-1]

    #     if fragment and fragment.startswith("_"):
    #         return URIRef(f"{self.public_id}#{fragment}")

    #     return term

    def _convert_term(self, term):
        """
        Convert an RDFLib term into a SPARQL JSON binding representation.

        Supports URI references, literals, and blank nodes.

        Args:
            term: RDFLib term to convert.

        Returns:
            A dictionary containing the SPARQL JSON term type and value.
        """
        if isinstance(term, URIRef):
            return {"type": "uri", "value": str(term)}
        elif isinstance(term, Literal):
            return {"type": "literal", "value": str(term)}
        elif isinstance(term, BNode):
            return {"type": "bnode", "value": str(term)}
