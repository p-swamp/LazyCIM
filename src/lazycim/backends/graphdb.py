from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, ClassVar, Self

import requests
from rdflib import BNode, Literal, URIRef

from lazycim.config import (
    EnvSetting,
    env_required,
    env_str,
)

from ..backend import GraphBackendModel, SparqlJsonResult, Triple, TriplePattern

if TYPE_CHECKING:
    from cimgraph.databases import SPARQLEndpointConnection

#: Triples per SPARQL update. Keeps a single request comfortably inside the
#: body-size limits endpoints and proxies impose.
_UPDATE_CHUNK = 1000


class GraphDBBackend(GraphBackendModel):
    env_settings: ClassVar[tuple[EnvSetting]] = (
        EnvSetting(
            "GRAPHDB_URL",
            "GraphDB repository URL, e.g. http://localhost:7200/repositories/cim",
            required=True,
        ),
    )

    def __init__(
        self,
        repository_url: str,
        name: str = "GraphDB",
        username: str | None = None,
        password: str | None = None,
        timeout: int = 60,
    ):
        self.name = name
        self.repository_url = repository_url.rstrip("/")
        self.update_url = f"{self.repository_url}/statements"

        self.timeout = timeout

        self.session = requests.Session()

        if username and password:
            self.session.auth = (username, password)

    # ------------------------------------------------------------------
    # Query execution
    # ------------------------------------------------------------------

    def execute(self, query: str) -> SparqlJsonResult:
        """
        Execute a SPARQL query against GraphDB.
        """
        response = self.session.post(
            self.repository_url,
            data={"query": query},
            headers={
                "Accept": "application/sparql-results+json",
            },
            timeout=self.timeout,
        )

        response.raise_for_status()

        return response.json()

    # ------------------------------------------------------------------
    # Triple operations
    # ------------------------------------------------------------------

    def add_triple(
        self,
        subject: str,
        predicate: str,
        obj: object,
    ) -> None:
        """
        Insert a single triple.
        """

        update = f"""
        INSERT DATA {{
            <{subject}> <{predicate}> {self._to_sparql_term(obj)} .
        }}
        """

        self._update(update)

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

        pattern = (
            f"{self._term_or_variable(subject, '?s')} "
            f"{self._term_or_variable(predicate, '?p')} "
            f"{self._term_or_variable(obj, '?o')} ."
        )
        self._update(f"DELETE {{ {pattern} }} WHERE {{ {pattern} }}")

    def add_triples(self, triples: Iterable[Triple]) -> None:
        """
        Insert many triples with one request per chunk.

        A commit that inserts one triple per request spends all its time in
        HTTP; this is the whole reason the batch API exists.
        """
        pending = list(triples)

        for start in range(0, len(pending), _UPDATE_CHUNK):
            statements = "\n".join(
                f"{self._to_sparql_term(subject)} {self._to_sparql_term(predicate)} "
                f"{self._to_sparql_term(obj)} ."
                for subject, predicate, obj in pending[start : start + _UPDATE_CHUNK]
            )
            self._update(f"INSERT DATA {{\n{statements}\n}}")

    def remove_triples(self, patterns: Iterable[TriplePattern]) -> None:
        """
        Remove every triple matching any of the given patterns.

        The patterns are alternatives, so they are partitioned by shape rather
        than concatenated: folding them into one basic graph pattern would make
        them conjunctive and delete nothing.
        """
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

        for start in range(0, len(concrete), _UPDATE_CHUNK):
            statements = "\n".join(
                f"{self._to_sparql_term(subject)} {self._to_sparql_term(predicate)} "
                f"{self._to_sparql_term(obj)} ."
                for subject, predicate, obj in concrete[start : start + _UPDATE_CHUNK]
            )
            self._update(f"DELETE DATA {{\n{statements}\n}}")

        self._delete_by_position("?s", by_subject, "?s ?p ?o")
        self._delete_by_position("?o", by_object, "?s ?p ?o")

        for subject, predicate, obj in other:
            self.remove_triple(subject, predicate, obj)

    def _delete_by_position(self, variable: str, terms: list, pattern: str) -> None:
        """Delete every triple whose `variable` is bound to one of `terms`."""
        for start in range(0, len(terms), _UPDATE_CHUNK):
            values = " ".join(
                self._to_sparql_term(term)
                for term in terms[start : start + _UPDATE_CHUNK]
            )
            self._update(
                f"""
                DELETE {{ {pattern} }}
                WHERE {{
                    VALUES {variable} {{ {values} }}
                    {pattern} .
                }}
                """
            )

    # ------------------------------------------------------------------
    # Bulk updates
    # ------------------------------------------------------------------

    def update(self, sparql_update: str) -> None:
        """
        Execute an arbitrary SPARQL UPDATE.
        """
        self._update(sparql_update)

    def _update(self, sparql: str) -> None:
        response = self.session.post(
            self.update_url,
            data={"update": sparql},
            timeout=self.timeout,
        )

        response.raise_for_status()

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
        """

        if value is None:
            return "UNDEF"

        if isinstance(value, URIRef):
            return f"<{value}>"

        if isinstance(value, BNode):
            return f"_:{value}"

        if isinstance(value, Literal):
            return value.n3()

        if isinstance(value, str):
            if value.startswith(
                (
                    "http://",
                    "https://",
                    "urn:",
                )
            ):
                return f"<{value}>"

            return Literal(value).n3()

        return Literal(value).n3()

    @classmethod
    def from_env(cls, name: str, **overrides) -> Self:
        env_required(name, "GRAPHDB_URL")

        return cls(
            repository_url=env_str(name, "GRAPHDB_URL"),
            username=overrides.get("username"),
            password=overrides.get("password"),
            timeout=overrides.get("timeout", 60),
            name=name,
        )

    def to_CIMGraph_backend(self) -> SPARQLEndpointConnection:
        raise NotImplementedError(
            "Conversion to CIMGraph backend is not implemented yet."
        )
