from __future__ import annotations

import hashlib
import re
from pathlib import Path
from typing import ClassVar, Self

from kgraphpy.graph import CIMGraph
from kgraphpy.header import create_header_attribute
from kgraphpy.utilities import load_graphs_from_cimxml
from rdflib import Graph, URIRef

from lazycim._rdf import result_to_sparql_json, to_term
from lazycim.config import (
    EnvSetting,
    env_list,
    env_required,
)
from lazycim.constants import DCAT_KEYWORD, OWL_ONTOLOGY, OWL_VERSION_IRI, RDF_TYPE
from lazycim.export import Qualifier, SourceFile

from ..backend import GraphBackendModel, SparqlJsonResult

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


def _vocabulary_source(path: Path, graph: Graph) -> SourceFile:
    """Record one RDFS vocabulary, named by its owl:Ontology node.

    A CGMES vocabulary states its short name (``dcat:keyword``) and the
    versioned IRI instance headers conform to (``owl:versionIRI``). A file
    without them is still recorded; it simply cannot claim any data.
    """
    keyword = None
    profiles: set[str] = set()
    for ontology in graph.subjects(URIRef(RDF_TYPE), URIRef(OWL_ONTOLOGY)):
        keyword = keyword or graph.value(ontology, URIRef(DCAT_KEYWORD))
        profiles.update(
            str(iri) for iri in graph.objects(ontology, URIRef(OWL_VERSION_IRI))
        )

    return SourceFile(
        path=path,
        kind="vocabulary",
        triples=graph,
        profiles=frozenset(profiles),
        keyword=None if keyword is None else str(keyword),
        sha256=hashlib.sha256(path.read_bytes()).hexdigest(),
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
                vocabulary = Graph().parse(rdf_file, format="xml")
                for prefix, uri in vocabulary.namespace_manager.namespaces():
                    self.graph.namespace_manager.bind(prefix, uri)
                self.graph += vocabulary
                self._sources.append(_vocabulary_source(Path(rdf_file), vocabulary))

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
