"""Describing a store of profile graphs as the exchange files it stands for.

Profile export works on files: it puts every statement back in the file it came
from, and writes a new statement where its profile belongs. A store that keeps
each profile in a named graph (``cgmes:model:EQ``…) has the statements but no
files, so this builds the description export wants:

* a file the backend loaded itself is remembered, and its graph is exported
  against the file as loaded, so unedited lines stay byte-identical;
* a graph with no remembered file -- one a server holds, or another process
  filled -- stands for the one file its profile would be, with the model header
  the graph holds.

The description is a :class:`~lazycim.backends.kgraphpy.KGraphPyBackend` filled
from the store: that is the shape export reads, and the writer it uses.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import re
from dataclasses import dataclass, replace
from pathlib import Path
from typing import TYPE_CHECKING

from rdflib import BNode, Graph, Literal, URIRef
from rdflib.namespace import split_uri
from rdflib.term import Node

from lazycim._rdf import DEFAULT_PUBLIC_ID
from lazycim.export import SourceFile, vocabulary_source_of
from lazycim.graphs import MODEL_PREFIX, SCHEMA_PREFIX

if TYPE_CHECKING:
    from lazycim.backends.kgraphpy import KGraphPyBackend

#: Prefixes a CGMES file declares, for a file written whole from a graph that
#: remembers none.
DEFAULT_PREFIXES = {
    "cim": "http://iec.ch/TC57/CIM100#",
    "eu": "http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#",
    "md": "http://iec.ch/TC57/61970-552/ModelDescription/1#",
    "rdf": "http://www.w3.org/1999/02/22-rdf-syntax-ns#",
    "rdfs": "http://www.w3.org/2000/01/rdf-schema#",
    "xsd": "http://www.w3.org/2001/XMLSchema#",
    "dcat": "http://www.w3.org/ns/dcat#",
    "dcterms": "http://purl.org/dc/terms/",
}

_UUID = re.compile(r"[0-9a-fA-F]{8}(?:-[0-9a-fA-F]{4}){3}-[0-9a-fA-F]{12}")
_FRAGMENT = f"{DEFAULT_PUBLIC_ID}#_"


@dataclass(frozen=True)
class LoadedFile:
    """A file a backend loaded into a graph of its store."""

    path: Path
    graph: str | None
    sha256: str


def export_view(backend) -> KGraphPyBackend:
    """The store's profile graphs, described as the files export works on.

    Parameters
    ----------
    backend
        A backend that can ``execute`` a query, and that lists the files it
        loaded as ``loaded_files`` and the prefixes it knows as ``namespaces()``.

    Raises
    ------
    TypeError
        When the store holds no ``cgmes:model:`` graph: there is no profile to
        write a file for.
    """
    from lazycim.backends.kgraphpy import (
        KGraphPyBackend,
        _instance_source,
        _parse_cimxml,
    )

    names = _graph_names(backend)
    models = sorted(name for name in names if name.startswith(MODEL_PREFIX))
    if not models:
        raise TypeError(
            f"{type(backend).__name__} holds no cgmes:model:<profile> graph, so "
            "there is no profile to export. Load the exchange with load_cgmes() "
            "or load_profiles()."
        )

    view = KGraphPyBackend(getattr(backend, "name", "CIM"))
    manager = view.graph.namespace_manager
    for prefix, namespace in {**DEFAULT_PREFIXES, **backend.namespaces()}.items():
        manager.bind(prefix, namespace, override=True)

    sources: list[SourceFile] = []
    for graph in sorted(name for name in names if name.startswith(SCHEMA_PREFIX)):
        content = _read_graph(backend, graph)
        sources.append(
            vocabulary_source_of(content, Path(f"{graph[len(SCHEMA_PREFIX) :]}.rdf"))
        )

    remembered: dict[str, list[LoadedFile]] = {}
    for loaded in backend.loaded_files:
        if loaded.graph in models:
            remembered.setdefault(loaded.graph, []).append(loaded)

    for graph in models:
        content = _read_graph(backend, graph)
        for term in view_terms(content):
            view.graph.add(term)

        files = [loaded for loaded in remembered.get(graph, ()) if loaded.path.exists()]
        if files:
            for loaded in files:
                data = loaded.path.read_bytes()
                parsed = _parse_cimxml(loaded.path, data)
                if parsed is None:
                    continue
                for prefix, namespace in parsed.namespace_manager.namespaces():
                    manager.bind(prefix, namespace)
                source = _instance_source(loaded.path, parsed, data)
                sources.append(replace(source, sha256=loaded.sha256))
            continue

        keyword = graph[len(MODEL_PREFIX) :]
        path = Path(f"{view.name}_{keyword}.xml")
        source = _instance_source(path, _kgraph_graph(content), b"")
        sources.append(replace(source, sha256="", on_disk=False))

    _bind_unbound(view.graph)
    view._sources = sources
    return view


def _bind_unbound(graph: Graph) -> None:
    """Give a prefix to every namespace the graph's predicates use without one.

    A serializer asked to write a predicate whose namespace has no prefix has to
    invent one, and does not always manage; naming them here keeps it from
    having to.
    """
    manager = graph.namespace_manager
    bound = {str(namespace) for _prefix, namespace in manager.namespaces()}
    for predicate in {p for _s, p, _o in graph}:
        namespace, _name = split_uri(predicate)
        if namespace not in bound:
            manager.bind(f"ns{len(bound)}", namespace)
            bound.add(namespace)


def view_terms(content: Graph):
    """Each statement of ``content``, its identifiers as kgraphpy parses them."""
    for subject, predicate, obj in content:
        yield _identifier(subject), predicate, _identifier(obj)


def _kgraph_graph(content: Graph) -> Graph:
    graph = Graph()
    for term in view_terms(content):
        graph.add(term)
    return graph


def _identifier(term: Node) -> Node:
    """``urn:cim#_x`` as kgraphpy parses ``rdf:ID="_x"``: a UUID becomes a URN.

    One that is not a UUID stays under kgraphpy's own parse base, which is where
    its parser leaves it.
    """
    if isinstance(term, URIRef) and str(term).startswith(_FRAGMENT):
        local = str(term)[len(_FRAGMENT) :]
        if _UUID.fullmatch(local):
            return URIRef(f"urn:uuid:{local}")
        return URIRef(f"http://lazycim.invalid/cimxml#_{local}")
    return term


def _graph_names(backend) -> list[str]:
    result = backend.execute("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")
    return [row["g"]["value"] for row in result["results"]["bindings"]]


def _read_graph(backend, graph: str) -> Graph:
    """Every statement of one named graph, as rdflib terms."""
    result = backend.execute(
        f"SELECT ?s ?p ?o WHERE {{ GRAPH <{graph}> {{ ?s ?p ?o }} }}"
    )
    content = Graph()
    for row in result["results"]["bindings"]:
        content.add((_node(row["s"]), _node(row["p"]), _node(row["o"])))
    return content


def _node(binding: dict) -> Node:
    """An rdflib term from one bound value of a SPARQL-JSON result."""
    value = binding["value"]
    match binding["type"]:
        case "uri":
            return URIRef(value)
        case "bnode":
            return BNode(value)
        case _:
            return Literal(
                value, lang=binding.get("xml:lang"), datatype=binding.get("datatype")
            )
