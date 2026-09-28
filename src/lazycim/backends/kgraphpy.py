from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import TYPE_CHECKING, ClassVar, Self

from kgraphpy.graph import CIMGraph
from kgraphpy.header import CIMMetadataHeader, create_header_attribute
from kgraphpy.rdf_id_selection import find_rdf_id_or_about
from kgraphpy.utilities import load_graphs_from_cimxml
from rdflib import Graph, URIRef

from lazycim._rdf import result_to_sparql_json, to_term
from lazycim.config import (
    EnvSetting,
    env_list,
    env_required,
)
from lazycim.constants import MD_FULL_MODEL, MD_NS, RDF_TYPE
from lazycim.export import Qualifier, SourceFile, vocabulary_source

from ..backend import GraphBackendModel, SparqlJsonResult
from ._kgraphpy_render import LineRenderer

if TYPE_CHECKING:
    from collections.abc import Mapping

    from rdflib.term import Node

RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"

#: The identifier on a subject element: ``rdf:ID="_x"`` or ``rdf:about="..."``.
_SUBJECT_ID = re.compile(r'rdf:(?:ID|about)\s*=\s*"([^"]*)"')


def _qualifier(text: str, header_subject: object) -> Qualifier:
    """Tell from a file's text which identifier form its subjects use.

    The model header is always ``urn:uuid`` and says nothing about the body, so
    it is left out. Mixed files follow the majority; a file with no subjects
    gets the CGMES default.
    """
    header = str(header_subject)
    urn = underscore = 0
    for identifier in _SUBJECT_ID.findall(text):
        if identifier == header:
            continue
        if identifier.startswith("urn:uuid:"):
            urn += 1
        elif identifier.startswith(("_", "#_")):
            underscore += 1
    return "urn" if urn > underscore else "underscore"


def _instance_source(path: Path, graph: Graph) -> SourceFile:
    """Record one parsed CIM/XML file, with its model header set apart."""
    header = create_header_attribute(graph)
    data = path.read_bytes()

    triples = Graph()
    for triple in graph:
        # The header subject and any blank nodes hanging off it.
        if triple[0] not in header.reachable_nodes:
            triples.add(triple)

    return SourceFile(
        path=path,
        kind="instance",
        triples=triples,
        header_subject=header.subject,
        header=header.graph,
        profiles=frozenset(header.profiles or ()),
        qualifier=_qualifier(data.decode("utf-8", errors="replace"), header.subject),
        sha256=hashlib.sha256(data).hexdigest(),
    )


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

        self._sources: list[SourceFile] = []

        if files is None:
            files = []

        if ontology is not None:
            for rdf_file in ontology:
                # Parsed on its own first, so the file's own statements can be
                # recorded before merging blurs which vocabulary said what.
                vocabulary = vocabulary_source(rdf_file)
                for prefix, uri in vocabulary.triples.namespace_manager.namespaces():
                    self.graph.namespace_manager.bind(prefix, uri)
                self.graph += vocabulary.triples
                self._sources.append(vocabulary)

        # One file at a time: kgraphpy skips a file it cannot parse, so loading
        # them together would lose track of which graph came from which path.
        for path in files:
            for processor in load_graphs_from_cimxml([path]):
                # Merge namespaces
                for prefix, uri in processor.graph.namespace_manager.namespaces():
                    self.graph.namespace_manager.bind(prefix, uri)

                # Add all triples from each graph
                self.graph += processor.graph
                self._sources.append(_instance_source(Path(path), processor.graph))

    @property
    def sources(self) -> tuple[SourceFile, ...]:
        """Every file loaded, in load order, as it was when loaded.

        The merged :attr:`graph` is what queries and writes see; these are what
        profile export compares it against to put each statement back in its
        own file.
        """
        return tuple(self._sources)

    def write_cimxml(
        self,
        path: str | Path,
        triples: Graph,
        header: Graph,
        qualifier: Qualifier = "underscore",
    ) -> None:
        """Write one file's statements, header first, as CIM/XML.

        This is kgraphpy's own serializer, so the file is laid out the way
        kgraphpy lays files out -- subjects grouped by type, properties sorted
        -- whatever the original looked like.

        Parameters
        ----------
        path : str | Path
            Where to write.
        triples : Graph
            The file's statements, without its header.
        header : Graph
            The model header statements, written first.
        qualifier : {"underscore", "urn"}
            Identifier form: ``_x``/``#_x`` or ``urn:uuid:x``.
        """
        document = CIMGraph()
        for prefix, namespace in self.graph.namespace_manager.namespaces():
            document.namespace_manager.bind(prefix, namespace)
        document += triples

        header_graph = Graph(bind_namespaces="none")
        header_graph.namespace_manager.bind("md", MD_NS)
        header_graph.namespace_manager.bind("rdf", RDF_NS)
        header_graph += header
        subject = next(header_graph.subjects(URIRef(RDF_TYPE), URIRef(MD_FULL_MODEL)))
        document.metadata_header = CIMMetadataHeader(
            subject=subject, graph=header_graph
        )

        document.serialize(destination=str(path), format="cimxml", qualifier=qualifier)

    @staticmethod
    def line_renderer(
        namespaces: Mapping[str, str], qualifier: Qualifier
    ) -> LineRenderer:
        """Render single lines of a file with these prefixes and identifier style.

        What profile export patches a file with, so each edited line reads
        exactly as kgraphpy would write it.
        """
        return LineRenderer(namespaces, qualifier)

    @staticmethod
    def rdf_id_attr(rdf_type: Node, profiles: list[str]) -> str:
        """``"ID"`` or ``"about"`` for a new subject, by kgraphpy's profile rules."""
        return find_rdf_id_or_about(profiles, str(rdf_type))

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
