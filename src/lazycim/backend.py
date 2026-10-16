from __future__ import annotations

from abc import abstractmethod
from collections.abc import Iterable
from typing import TYPE_CHECKING, ClassVar, Literal, NotRequired, Protocol, TypedDict

from lazycim.config import (
    EnvSetting,
    format_settings,
)
from lazycim.utils import not_implemented

if TYPE_CHECKING:
    from cimgraph.databases import SPARQLEndpointConnection


#: One bound term in a SPARQL-JSON result. A literal may carry its ``datatype``
#: and, when language-tagged, ``xml:lang``; neither is present on a plain one.
#: Functional syntax, because ``xml:lang`` is not an identifier.
SparqlValue = TypedDict(
    "SparqlValue",
    {
        "type": Literal["uri", "literal", "bnode"],
        "value": str,
        "datatype": NotRequired[str],
        "xml:lang": NotRequired[str],
    },
)


Binding = dict[str, SparqlValue]

#: A concrete triple to write.
Triple = tuple[str, str, object]

#: A triple pattern to match for removal; ``None`` is a wildcard.
TriplePattern = tuple[str | None, str | None, object | None]


class Head(TypedDict):
    vars: list[str]


class Results(TypedDict):
    bindings: list[Binding]


class SparqlJsonResult(TypedDict):
    head: Head
    results: Results


class GraphBackendModel(Protocol):
    """What a store must offer for a :class:`~lazycim.repository.CIMRepository`.

    A backend answers SPARQL ``SELECT`` and ``ASK`` queries as SPARQL-JSON
    (:meth:`execute`). Everything else is optional: a backend that cannot write
    leaves out the write methods, and a repository probes for the rest --
    ``add_triples``/``remove_triples``, ``apply``, ``namespaces`` -- and uses
    what it finds. The internals page "Writing a backend" lists them.
    """

    @abstractmethod
    def execute(self, query: str) -> SparqlJsonResult:
        """Run a SPARQL query and return its answer as SPARQL-JSON."""
        not_implemented()

    @classmethod
    @abstractmethod
    def from_env(cls, name: str = "<name>") -> GraphBackendModel:
        """Build the backend from the environment variables :meth:`show_config` lists."""
        not_implemented()

    @abstractmethod
    def to_CIMGraph_backend(self) -> SPARQLEndpointConnection:
        """The same store as a ``cimgraph`` connection, for tools that speak it."""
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

    def add_triples(self, triples: Iterable[Triple]) -> None:
        """Add many triples at once.

        The default loops the single-triple method, so a backend that predates
        this API keeps working unchanged. Backends whose writes cross a network
        should override it: one request for a commit rather than one per triple
        is the difference between a second and a minute.
        """
        for subject, predicate, obj in triples:
            self.add_triple(subject, predicate, obj)

    def remove_triples(self, patterns: Iterable[TriplePattern]) -> None:
        """Remove every triple matching any of the given patterns.

        Note ``any``: the patterns are alternatives, not a conjunction. A
        backend that folds them into a single basic graph pattern would match
        nothing.
        """
        for subject, predicate, obj in patterns:
            self.remove_triple(subject, predicate, obj)

    def namespaces(self) -> dict[str, str]:
        """The prefixes the store binds, as ``{prefix: namespace IRI}``.

        Optional: a repository probes for this method, so a backend that has
        no notion of prefixes may leave it out. The default knows none.
        """
        return {}

    env_settings: ClassVar[tuple[EnvSetting, ...]] = ()

    @classmethod
    def show_config(cls, name: str = "<name>") -> None:
        """
        Print the environment variables that configure this client.

        Parameters
        ----------
        name : str
            Client name the variables would be prefixed with, so the printed
            keys match what you would actually set.

        Examples
        --------
        >>> from lazycim import InMemoryGraphBackend
        >>> InMemoryGraphBackend.show_config("nordic44")
        InMemoryGraphBackend configuration for client 'nordic44':
        <BLANKLINE>
          NORDIC44_FILES      required          Comma separated list of RDF files to load, such as eq.xml,tp.xml
          NORDIC44_FORMAT     default: None     rdflib parser name; inferred from the file suffix when unset
          NORDIC44_PUBLIC_ID  default: urn:cim  Base URI that rdf:ID fragments resolve against
        """
        print(format_settings(cls.__name__, name, cls.env_settings))
