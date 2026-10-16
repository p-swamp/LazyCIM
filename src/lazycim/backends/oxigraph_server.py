"""A backend for an Oxigraph server, spoken to over the SPARQL protocol.

Oxigraph keeps each CGMES profile in a named graph of its own when it serves as
a central graph. Reads need no special care -- a repository with a graph layout
names the graphs it reads -- and a whole commit is one SPARQL update, which
Oxigraph applies as one transaction.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections.abc import Mapping
from pathlib import Path
from typing import ClassVar, Self

from rdflib import Graph

from lazycim._header import find_header
from lazycim._rdf import parse_into
from lazycim.config import EnvSetting, env_required
from lazycim.graphs import MODEL_PREFIX

from ._loading import NamedGraphLoader
from ._sparql import SparqlProtocolBackend


class OxigraphServerBackend(SparqlProtocolBackend, NamedGraphLoader):
    """An Oxigraph server: ``/query``, ``/update`` and the graph store ``/store``.

    Parameters
    ----------
    base_url : str
        Where the server listens, such as ``http://localhost:7878``.
    name : str
        Client name, also the prefix ``from_env`` reads variables under.
    username, password : str | None
        HTTP basic authentication, for a server behind a proxy that asks for it.
    timeout : int
        Seconds to wait for each request.

    Examples
    --------
    >>> backend = OxigraphServerBackend("http://localhost:7878")  # doctest: +SKIP
    >>> backend.load_profiles({"EQ": "eq.xml"})  # doctest: +SKIP
    >>> repo = CIMRepository(backend, graphs="discover")  # doctest: +SKIP
    """

    env_settings: ClassVar[tuple[EnvSetting]] = (
        EnvSetting(
            "OXIGRAPH_URL",
            "Oxigraph server URL, e.g. http://localhost:7878",
            required=True,
        ),
    )

    def __init__(
        self,
        base_url: str,
        name: str = "Oxigraph",
        username: str | None = None,
        password: str | None = None,
        timeout: int = 60,
    ):
        base_url = base_url.rstrip("/")
        super().__init__(
            query_url=f"{base_url}/query",
            update_url=f"{base_url}/update",
            name=name,
            username=username,
            password=password,
            timeout=timeout,
        )
        self.base_url = base_url
        self.store_url = f"{base_url}/store"

    def namespaces(self) -> dict[str, str]:
        """No prefixes: Oxigraph keeps none for a repository to read."""
        return {}

    # ------------------------------------------------------------------
    # Loading
    # ------------------------------------------------------------------

    def load_file(self, path: str | Path, graph: str | None = None) -> None:
        """Add the statements of one RDF file to a graph of the store.

        The file is parsed here, under the base URI every LazyCIM backend
        resolves ``rdf:ID`` fragments against, so the identifiers are the ones
        another backend would have made -- the server would otherwise resolve
        them against its own address.

        Parameters
        ----------
        path : str | Path
            A CIM/XML, Turtle or other file rdflib recognises by its suffix.
        graph : str | None
            The named graph to add to; the default graph when ``None``.
        """
        self._post(parse_into(Graph(), [path]), graph)
        self._record(Path(path), graph)

    def _load_by_header(self, path: Path, keywords: Mapping[str, str]) -> str:
        parsed = parse_into(Graph(), [path])
        header = find_header(parsed)
        keyword = self._choose_keyword(
            path, () if header is None else header.profiles, keywords
        )
        self._post(parsed, f"{MODEL_PREFIX}{keyword}")
        self._record(path, f"{MODEL_PREFIX}{keyword}")
        return keyword

    def _post(self, parsed: Graph, graph: str | None) -> None:
        """Add a parsed file's statements to a graph through the graph store."""
        response = self.session.post(
            self.store_url,
            params={"graph": graph} if graph else {"default": ""},
            data=parsed.serialize(format="nt").encode("utf-8"),
            headers={"Content-Type": "application/n-triples"},
            timeout=self.timeout,
        )
        response.raise_for_status()

    @classmethod
    def from_env(cls, name: str, **overrides) -> Self:
        base_url = env_required(name, "OXIGRAPH_URL")  # pragma: no mutate

        return cls(
            base_url=base_url,
            username=overrides.get("username"),
            password=overrides.get("password"),
            timeout=overrides.get("timeout", 60),
            name=name,
        )
