"""What the SPARQL backends have in common: rendering writes as SPARQL updates.

:class:`SparqlUpdateBackend` turns triples, patterns and whole change sets into
SPARQL update text and hands that text to ``_update``, which a subclass
implements: over HTTP for :class:`SparqlProtocolBackend` (GraphDB, an Oxigraph
server), against an embedded store for the in-process Oxigraph backend. The
rendering is the part that is easy to get subtly wrong, so it exists once.
"""

from __future__ import annotations

from abc import abstractmethod
from collections.abc import Iterable
from typing import TYPE_CHECKING

import requests

from lazycim._rdf import to_sparql

from ..backend import GraphBackendModel, SparqlJsonResult, Triple, TriplePattern

if TYPE_CHECKING:
    from cimgraph.databases import SPARQLEndpointConnection

#: HTTP header names are case-insensitive, so the spelling is invisible.
ACCEPT_SPARQL_JSON = {"Accept": "application/sparql-results+json"}  # pragma: no mutate

#: Triples per SPARQL update. Keeps a single request comfortably inside the
#: body-size limits endpoints and proxies impose.
_UPDATE_CHUNK = 1000


class SparqlUpdateBackend(GraphBackendModel):
    """A backend that writes by rendering SPARQL updates.

    A subclass implements ``execute`` and ``_update``; everything that decides
    *what* to send -- chunking, partitioning removals by shape, grouping quads
    by graph, joining a commit into one update -- lives here.
    """

    @abstractmethod
    def _update(self, sparql: str) -> None:
        """Run one SPARQL update, which may hold several operations."""

    def update(self, sparql_update: str) -> None:
        """
        Execute an arbitrary SPARQL UPDATE.
        """
        self._update(sparql_update)

    # ------------------------------------------------------------------
    # Triple operations
    # ------------------------------------------------------------------

    def add_triple(
        self,
        subject: str,
        predicate: str,
        obj: object,
    ) -> None:
        """Insert a single triple."""
        self.add_triples([(subject, predicate, obj)])

    def remove_triple(
        self,
        subject: str | None,
        predicate: str | None = None,
        obj: object | None = None,
    ) -> None:
        """
        Remove matching triples.
        None acts as wildcard.
        """

        self._update(self._pattern_delete(subject, predicate, obj))

    def add_triples(self, triples: Iterable[Triple]) -> None:
        """
        Insert many triples with one request per chunk.

        A commit that inserts one triple per request spends all its time in
        HTTP; this is the whole reason the batch API exists.
        """
        for operation in self._data_operations("INSERT DATA", list(triples)):
            self._update(operation)

    def remove_triples(self, patterns: Iterable[TriplePattern]) -> None:
        """
        Remove every triple matching any of the given patterns.

        The patterns are alternatives, so they are partitioned by shape rather
        than concatenated: folding them into one basic graph pattern would make
        them conjunctive and delete nothing.
        """
        for operation in self._removal_operations(patterns):
            self._update(operation)

    def apply(self, runs: Iterable[tuple[str, list[TriplePattern]]]) -> None:
        """
        Make a whole change set in one request: runs of additions and removals.

        Each run is ``("add", triples)`` or ``("remove", patterns)``, applied in
        order. The operations go in one SPARQL update, joined by ``;``, which a
        store applies as one transaction: a reader never sees half a commit,
        and a commit costs one round trip.

        An item may name its graph as a fourth element: a graph IRI, written
        as an explicit ``GRAPH <g> { ... }`` (never ``WITH``, which a store
        that unions its graphs refuses), or, for a removal with wildcards, the
        tuple of graphs to remove the matches from.
        """
        operations: list[str] = []
        for kind, items in runs:
            items = list(items)
            triples = [item for item in items if len(item) == 3]
            quads = [item for item in items if len(item) == 4]
            if kind == "add":
                operations += self._data_operations("INSERT DATA", triples)
                operations += self._quad_data("INSERT DATA", quads)
            else:
                operations += self._removal_operations(triples)
                concrete = [q for q in quads if isinstance(q[3], str)]
                operations += self._quad_data("DELETE DATA", concrete)
                operations += [
                    self._graph_pattern_delete(*q)
                    for q in quads
                    if not isinstance(q[3], str)
                ]
        if operations:
            self._update(" ;\n".join(operations))

    def _quad_data(self, operation: str, quads: list[tuple]) -> list[str]:
        """One `INSERT DATA` or `DELETE DATA` with a ``GRAPH`` block per graph."""
        if not quads:
            return []
        by_graph: dict[str, list[str]] = {}
        for subject, predicate, obj, graph in quads:
            statement = " ".join(
                self._to_sparql_term(term) for term in (subject, predicate, obj)
            )
            by_graph.setdefault(graph, []).append(f"{statement} .")
        blocks = "\n".join(
            f"GRAPH <{graph}> {{\n" + "\n".join(statements) + "\n}"
            for graph, statements in sorted(by_graph.items())
        )
        return [f"{operation} {{\n{blocks}\n}}"]

    @classmethod
    def _graph_pattern_delete(
        cls, subject: object, predicate: object, obj: object, graphs: Iterable[str]
    ) -> str:
        """The operation deleting a pattern's matches from each of `graphs`."""
        pattern = (
            f"{cls._term_or_variable(subject, '?s')} "
            f"{cls._term_or_variable(predicate, '?p')} "
            f"{cls._term_or_variable(obj, '?o')} ."
        )
        values = " ".join(f"<{graph}>" for graph in graphs)
        return (
            f"DELETE {{ GRAPH ?g {{ {pattern} }} }} "
            f"WHERE {{ VALUES ?g {{ {values} }} GRAPH ?g {{ {pattern} }} }}"
        )

    def _removal_operations(self, patterns: Iterable[TriplePattern]) -> list[str]:
        """The update operations that remove every triple matching `patterns`."""
        concrete: list[TriplePattern] = []
        by_subject: list[str] = []
        by_object: list[object] = []
        other: list[TriplePattern] = []

        for subject, predicate, obj in patterns:
            if subject is not None and predicate is not None and obj is not None:
                concrete.append((subject, predicate, obj))
            elif subject is not None and predicate is None and obj is None:
                by_subject.append(subject)
            elif subject is None and predicate is None and obj is not None:
                by_object.append(obj)
            else:
                other.append((subject, predicate, obj))

        return [
            *self._data_operations("DELETE DATA", concrete),
            *self._position_deletes("?s", by_subject),
            *self._position_deletes("?o", by_object),
            *(self._pattern_delete(*pattern) for pattern in other),
        ]

    def _data_operations(self, operation: str, triples: list[Triple]) -> list[str]:
        """`INSERT DATA` or `DELETE DATA` for `triples`, one operation per chunk."""
        operations = []
        for start in range(0, len(triples), _UPDATE_CHUNK):
            statements = "\n".join(
                " ".join(self._to_sparql_term(term) for term in triple) + " ."
                for triple in triples[start : start + _UPDATE_CHUNK]
            )
            operations.append(f"{operation} {{\n{statements}\n}}")
        return operations

    def _position_deletes(self, variable: str, terms: list) -> list[str]:
        """Operations deleting every triple whose `variable` is one of `terms`."""
        operations = []
        for start in range(0, len(terms), _UPDATE_CHUNK):
            values = " ".join(
                self._to_sparql_term(term)
                for term in terms[start : start + _UPDATE_CHUNK]
            )
            operations.append(
                f"DELETE {{ ?s ?p ?o }} "
                f"WHERE {{ VALUES {variable} {{ {values} }} ?s ?p ?o . }}"
            )
        return operations

    @classmethod
    def _pattern_delete(cls, subject: object, predicate: object, obj: object) -> str:
        """The operation deleting every triple matching one pattern."""
        pattern = (
            f"{cls._term_or_variable(subject, '?s')} "
            f"{cls._term_or_variable(predicate, '?p')} "
            f"{cls._term_or_variable(obj, '?o')} ."
        )
        return f"DELETE {{ {pattern} }} WHERE {{ {pattern} }}"

    # ------------------------------------------------------------------
    # Helpers
    # ------------------------------------------------------------------

    @classmethod
    def _term_or_variable(cls, value: object, variable: str) -> str:
        """Render `value`, or `variable` when it is None -- the only wildcard."""
        return variable if value is None else cls._to_sparql_term(value)

    @staticmethod
    def _to_sparql_term(value: object) -> str:
        """
        Convert a Python value into SPARQL syntax.

        The rules are shared with every other backend; see
        :func:`lazycim._rdf.to_sparql`.
        """
        return to_sparql(value)

    def to_CIMGraph_backend(self) -> SPARQLEndpointConnection:
        raise NotImplementedError(
            "Conversion to CIMGraph backend is not implemented yet."
        )


class SparqlProtocolBackend(SparqlUpdateBackend):
    """A SPARQL endpoint spoken to over HTTP.

    Parameters
    ----------
    query_url : str
        Where queries are POSTed.
    update_url : str
        Where updates are POSTed.
    name : str
        Client name, also the prefix ``from_env`` reads variables under.
    username, password : str | None
        HTTP basic authentication; used only when both are given.
    timeout : int
        Seconds to wait for each request.
    """

    def __init__(
        self,
        query_url: str,
        update_url: str,
        name: str,
        username: str | None = None,
        password: str | None = None,
        timeout: int = 60,
    ):
        self.name = name
        self.query_url = query_url
        self.update_url = update_url

        self.timeout = timeout

        self.session = requests.Session()

        if username and password:
            self.session.auth = (username, password)

    def execute(self, query: str) -> SparqlJsonResult:
        """
        Execute a SPARQL query against the endpoint.
        """
        response = self.session.post(
            self.query_url,
            data={"query": query},
            headers=ACCEPT_SPARQL_JSON,
            timeout=self.timeout,
        )

        response.raise_for_status()

        return response.json()

    def _update(self, sparql: str) -> None:
        response = self.session.post(
            self.update_url,
            data={"update": sparql},
            timeout=self.timeout,
        )

        response.raise_for_status()
