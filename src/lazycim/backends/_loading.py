"""Loading CGMES files into the named graphs of a store, one graph per profile.

A store that serves as a central graph keeps ``cgmes:model:<keyword>`` for each
profile's data and ``cgmes:schema:<keyword>`` for each vocabulary; a
:class:`~lazycim.graphs.GraphLayout` names them. The backends that can load
files share the naming here and supply only ``load_file``.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from pathlib import Path

from lazycim.export import vocabulary_source
from lazycim.graphs import MODEL_PREFIX, SCHEMA_PREFIX

type Paths = str | Path | Iterable[str | Path]


def _as_list(paths: Paths) -> list[str | Path]:
    return [paths] if isinstance(paths, str | Path) else list(paths)


class NamedGraphLoader(ABC):
    """A backend that loads RDF files into the named graph of their profile."""

    @abstractmethod
    def load_file(self, path: str | Path, graph: str | None = None) -> None:
        """Add the statements of one RDF file to a graph of the store.

        Fragments (``rdf:ID="_x"``) resolve against ``urn:cim``, as every
        LazyCIM backend resolves them, so one model split across profile files
        keeps its links.

        Parameters
        ----------
        path : str | Path
            A CIM/XML, Turtle or other RDF file, recognised by its suffix.
        graph : str | None
            The named graph to add to; the default graph when ``None``.
        """

    def load_profiles(self, files: Mapping[str, Paths]) -> None:
        """Add each profile's files to the graph that holds that profile.

        Parameters
        ----------
        files : Mapping[str, str | Path | Iterable[str | Path]]
            Profile keyword (``"EQ"``, ``"SSH"``…) to its file, or files. The
            graph is ``cgmes:model:<keyword>``, the name a graph layout
            recognises.
        """
        for keyword, paths in files.items():
            for path in _as_list(paths):
                self.load_file(path, graph=f"{MODEL_PREFIX}{keyword}")

    def load_vocabularies(self, paths: Paths) -> None:
        """Add each RDFS vocabulary to the graph named for its profile.

        Parameters
        ----------
        paths : str | Path | Iterable[str | Path]
            CGMES vocabularies, such as ``*-AP-Voc-RDFS2020.rdf``. The graph is
            ``cgmes:schema:<keyword>``, the keyword being the one the
            vocabulary states (``dcat:keyword``).

        Raises
        ------
        ValueError
            For a vocabulary that states no keyword, which would have no name.
        """
        for path in _as_list(paths):
            keyword = self._vocabulary_keyword(path)
            if not keyword:
                raise ValueError(
                    f"{path} states no dcat:keyword, so there is no profile "
                    "name to give its graph."
                )
            self.load_file(path, graph=f"{SCHEMA_PREFIX}{keyword}")

    def _vocabulary_keyword(self, path: str | Path) -> str | None:
        """The profile keyword a vocabulary file states."""
        return vocabulary_source(path).keyword
