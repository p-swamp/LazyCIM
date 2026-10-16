from __future__ import annotations

from typing import ClassVar, Self

import requests

from lazycim.config import (
    EnvSetting,
    env_required,
)

from ._sparql import ACCEPT_SPARQL_JSON, SparqlProtocolBackend


class GraphDBBackend(SparqlProtocolBackend):
    """A GraphDB repository (or any RDF4J-style endpoint), over HTTP.

    A whole commit is one SPARQL update, which the store applies as one
    transaction. Needs the ``graphdb`` extra (``requests``).

    Parameters
    ----------
    repository_url : str
        The repository, such as ``http://localhost:7200/repositories/cim``.
        Updates go to ``<repository_url>/statements``.
    name : str
        Client name, also the prefix ``from_env`` reads variables under.
    username, password : str | None
        HTTP basic authentication; used only when both are given.
    timeout : int
        Seconds to wait for each request.
    """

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
        repository_url = repository_url.rstrip("/")
        super().__init__(
            query_url=repository_url,
            update_url=f"{repository_url}/statements",
            name=name,
            username=username,
            password=password,
            timeout=timeout,
        )
        self.repository_url = repository_url

    def namespaces(self) -> dict[str, str]:
        """The prefixes the repository binds, as ``{prefix: namespace IRI}``.

        Read from ``GET <repository>/namespaces``. A repository that cannot
        answer -- an error status, no connection, an unexpected body -- has no
        prefixes as far as LazyCIM is concerned: they only label namespaces
        that the ontology already names.
        """
        try:
            response = self.session.get(
                f"{self.repository_url}/namespaces",
                headers=ACCEPT_SPARQL_JSON,
                timeout=self.timeout,
            )
            response.raise_for_status()
            bindings = response.json()["results"]["bindings"]
            return {
                binding["prefix"]["value"]: binding["namespace"]["value"]
                for binding in bindings
            }
        except (requests.RequestException, ValueError, KeyError, TypeError):
            return {}

    @classmethod
    def from_env(cls, name: str, **overrides) -> Self:
        # env_key upper-cases every key, so the case of these names is
        # invisible: no test can tell a mutated case apart.
        repository_url = env_required(name, "GRAPHDB_URL")  # pragma: no mutate

        return cls(
            repository_url=repository_url,
            username=overrides.get("username"),
            password=overrides.get("password"),
            timeout=overrides.get("timeout", 60),
            name=name,
        )
