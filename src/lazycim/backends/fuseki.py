"""A backend for an Apache Jena Fuseki dataset, spoken to over the SPARQL protocol.

A whole commit is one SPARQL update, which Fuseki runs as one transaction on a
TDB2 dataset.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from typing import Any, ClassVar, Self

from lazycim.config import EnvSetting, env_required

from ._sparql import SparqlProtocolBackend


class FusekiBackend(SparqlProtocolBackend):
    """One Apache Jena Fuseki dataset, over HTTP.

    Needs the ``fuseki`` extra (``requests``).

    Parameters
    ----------
    dataset_url : str
        The dataset, such as ``http://localhost:3030/cim``. Queries go to
        ``<dataset_url>/query`` and updates to ``<dataset_url>/update``.
    name : str
        Client name, also the prefix ``from_env`` reads variables under.
    username, password : str | None
        HTTP basic authentication; used only when both are given.
    timeout : int
        Seconds to wait for each request.
    """

    env_settings: ClassVar[tuple[EnvSetting]] = (
        EnvSetting(
            "FUSEKI_URL",
            "Fuseki dataset URL, e.g. http://localhost:3030/cim",
            required=True,
        ),
    )

    def __init__(
        self,
        dataset_url: str,
        name: str = "Fuseki",
        username: str | None = None,
        password: str | None = None,
        timeout: int = 60,
    ) -> None:
        dataset_url = dataset_url.rstrip("/")
        super().__init__(
            query_url=f"{dataset_url}/query",
            update_url=f"{dataset_url}/update",
            name=name,
            username=username,
            password=password,
            timeout=timeout,
        )
        self.dataset_url = dataset_url

    def namespaces(self) -> dict[str, str]:
        """No prefixes: Fuseki binds none that LazyCIM reads."""
        return {}

    @classmethod
    def from_env(cls, name: str = "Fuseki", **overrides: Any) -> Self:
        # env_key upper-cases every key, so the case of this name is
        # invisible: no test can tell a mutated case apart.
        dataset_url = env_required(name, "FUSEKI_URL")  # pragma: no mutate

        return cls(
            dataset_url=dataset_url,
            username=overrides.get("username"),
            password=overrides.get("password"),
            timeout=overrides.get("timeout", 60),
            name=name,
        )
