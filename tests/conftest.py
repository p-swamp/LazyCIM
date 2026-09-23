"""Shared fixtures for the LazyCIM test suite.

Every test drives the repository through :class:`RecordingRDFStore`, a single
rdflib-backed double that speaks the SPARQL-JSON contract and records how much
work the repository asked of it. Counting queries here rather than in the
library keeps the performance assertions independent of any instrumentation the
library itself grows.
"""

from __future__ import annotations

from typing import Any

import pytest
from rdflib import BNode, Graph, URIRef

from lazycim import CIMRepository

from .fixtures.graphs import (
    CIM,
    add_sample_ontology,
    add_write_instances,
    sample_cim_graph,
    synthetic_cim_graph,
    to_term,
    topology_graph,
    write_ontology_graph,
)


class RecordingRDFStore:
    """An rdflib-backed SPARQL store that records the work asked of it.

    Implements both the single-triple write methods and the batch ones, so the
    repository's capability probing is exercised in both directions.
    """

    def __init__(self, graph: Graph | None = None) -> None:
        self.graph = graph if graph is not None else Graph()
        self.query_count = 0
        self.queries: list[str] = []
        self.write_calls = 0
        self.triples_written = 0
        self.triples_removed = 0

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def execute(self, query: str) -> dict[str, Any]:
        self.query_count += 1
        self.queries.append(query)

        result = self.graph.query(query)
        variables = [str(variable) for variable in result.vars or []]

        bindings = []
        for row in result:
            binding = {}
            for variable, value in zip(variables, row, strict=True):
                if value is not None:
                    binding[variable] = self._convert_term(value)
            bindings.append(binding)

        return {"head": {"vars": variables}, "results": {"bindings": bindings}}

    @staticmethod
    def _convert_term(term: Any) -> dict[str, str]:
        if isinstance(term, URIRef):
            return {"type": "uri", "value": str(term)}
        if isinstance(term, BNode):
            return {"type": "bnode", "value": str(term)}
        return {"type": "literal", "value": str(term)}

    # ------------------------------------------------------------------
    # Writes
    # ------------------------------------------------------------------

    def add_triple(self, subject: str, predicate: str, obj: Any) -> None:
        self.write_calls += 1
        self.triples_written += 1
        self.graph.add((URIRef(subject), URIRef(predicate), to_term(obj)))

    def remove_triple(
        self,
        subject: str | None,
        predicate: str | None = None,
        obj: Any = None,
    ) -> None:
        self.write_calls += 1
        self.triples_removed += 1
        self.graph.remove(
            (
                URIRef(subject) if subject is not None else None,
                URIRef(predicate) if predicate is not None else None,
                None if obj is None else to_term(obj),
            )
        )

    def add_triples(self, triples) -> None:
        """Batch insert. Counts as one write call regardless of triple count."""
        self.write_calls += 1
        for subject, predicate, obj in triples:
            self.triples_written += 1
            self.graph.add((URIRef(subject), URIRef(predicate), to_term(obj)))

    def remove_triples(self, patterns) -> None:
        """Batch removal. Counts as one write call regardless of pattern count."""
        self.write_calls += 1
        for subject, predicate, obj in patterns:
            self.triples_removed += 1
            self.graph.remove(
                (
                    URIRef(subject) if subject is not None else None,
                    URIRef(predicate) if predicate is not None else None,
                    None if obj is None else to_term(obj),
                )
            )

    # ------------------------------------------------------------------
    # Test helpers
    # ------------------------------------------------------------------

    def reset_counts(self) -> None:
        """Zero every counter, so a test can measure one operation in isolation."""
        self.query_count = 0
        self.queries.clear()
        self.write_calls = 0
        self.triples_written = 0
        self.triples_removed = 0


# ======================================================
# Store fixtures
# ======================================================


@pytest.fixture
def make_store():
    """Factory building a :class:`RecordingRDFStore` over an arbitrary graph."""

    def _make(graph: Graph | None = None) -> RecordingRDFStore:
        return RecordingRDFStore(graph)

    return _make


@pytest.fixture
def sample_repository() -> tuple[CIMRepository, RecordingRDFStore]:
    """Repository over the sample line/terminal/location model, no ontology."""
    store = RecordingRDFStore(sample_cim_graph())
    return CIMRepository(store), store


@pytest.fixture
def sample_repository_with_ontology() -> tuple[CIMRepository, RecordingRDFStore]:
    """Repository over the sample model with its RDFS ontology declared."""
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    store = RecordingRDFStore(graph)
    return CIMRepository(store), store


@pytest.fixture
def topology_repository() -> tuple[CIMRepository, RecordingRDFStore]:
    """Repository containing a topology with three connectivity nodes."""
    store = RecordingRDFStore(topology_graph())
    return CIMRepository(store), store


@pytest.fixture
def write_repository() -> tuple[CIMRepository, RecordingRDFStore]:
    """Repository with a declared ontology and a default namespace, ready to write."""
    graph = write_ontology_graph()
    add_write_instances(graph)
    store = RecordingRDFStore(graph)
    return CIMRepository(store, default_namespace=CIM), store


@pytest.fixture
def synthetic_repository():
    """Factory for a repository over a synthetic model of a chosen size.

    Used by the performance tier, which asserts the same operation costs the
    same number of queries at two very different graph sizes.
    """

    def _make(
        n_lines: int, *, with_ontology: bool = True, **repo_kwargs: Any
    ) -> tuple[CIMRepository, RecordingRDFStore]:
        store = RecordingRDFStore(
            synthetic_cim_graph(n_lines, with_ontology=with_ontology)
        )
        repo = CIMRepository(store, **repo_kwargs)
        return repo, store

    return _make
