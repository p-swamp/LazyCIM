from __future__ import annotations

from abc import abstractmethod
from typing import TYPE_CHECKING, ClassVar, Literal, Protocol, TypedDict

from p_swamp.core.datagateway.config import (
    EnvSetting,
    format_settings,
)
from p_swamp.utils.no_implemented import not_implemented

if TYPE_CHECKING:
    from cimgraph.databases import SPARQLEndpointConnection


class SparqlValue(TypedDict):
    type: Literal["uri", "literal", "bnode"]
    value: str


Binding = dict[str, SparqlValue]


class Head(TypedDict):
    vars: list[str]


class Results(TypedDict):
    bindings: list[Binding]


class SparqlJsonResult(TypedDict):
    head: Head
    results: Results


class GraphBackendModel(Protocol):
    @abstractmethod
    def execute(self, query: str) -> SparqlJsonResult:
        not_implemented()

    @classmethod
    @abstractmethod
    def from_env(cls, name: str = "<name>") -> GraphBackendModel:
        not_implemented()

    @abstractmethod
    def to_CIMGraph_backend(self) -> SPARQLEndpointConnection:
        not_implemented()

    def add_triple(self, subject: str, predicate: str, obj: object) -> None:
        """Add a single triple. Optional: backends without write support raise."""
        not_implemented()

    def remove_triple(
        self,
        subject: str | None,
        predicate: str | None = None,
        obj: object | None = None,
    ) -> None:
        """Remove triples matching the given pattern (``None`` acts as a wildcard)."""
        not_implemented()

    env_settings: ClassVar[tuple[EnvSetting, ...]] = ()

    @classmethod
    def show_config(cls, name: str = "<name>") -> None:
        """
        Print the environment variables that configure this client.

        Args:
            name: Client name the variables would be prefixed with, so the
                printed keys match what you would actually set.

        Examples:
            >>> CsvClient.show_config("archive")
            CsvClient configuration for client 'archive':
            <BLANKLINE>
              ARCHIVE_DIRECTORY  required  Folder holding one CSV file per model
              ...
        """
        print(format_settings(cls.__name__, name, cls.env_settings))
