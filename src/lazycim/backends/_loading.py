"""Loading CGMES files into the named graphs of a store, one graph per profile.

A store that serves as a central graph keeps ``cgmes:model:<keyword>`` for each
profile's data and ``cgmes:schema:<keyword>`` for each vocabulary; a
:class:`~lazycim.graphs.GraphLayout` names them. The backends that can load
files share the naming here and supply only how a file gets into a graph.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import hashlib
from abc import ABC, abstractmethod
from collections.abc import Iterable, Mapping
from pathlib import Path

from lazycim.constants import DCAT_KEYWORD, OWL_ONTOLOGY, OWL_VERSION_IRI, RDF_TYPE
from lazycim.export import DEFAULT_PRECEDENCE, vocabulary_source
from lazycim.graphs import MODEL_PREFIX, SCHEMA_PREFIX

from ._store_export import LoadedFile, export_view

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

    @property
    def loaded_files(self) -> tuple[LoadedFile, ...]:
        """The files this backend loaded, in order, as they were when loaded.

        Export patches these rather than rewriting what they held, so the lines
        an edit does not touch stay as they were.
        """
        return tuple(self.__dict__.setdefault("_loaded_files", []))

    def forget_loaded_files(self) -> None:
        """Stop remembering the files loaded, as a client of a store it did not fill.

        Export then writes one new file per profile graph instead of patching
        the files that were loaded.
        """
        self.__dict__["_loaded_files"] = []

    def _record(self, path: Path, graph: str | None) -> None:
        """Remember that ``path`` was loaded into ``graph``."""
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        self.__dict__.setdefault("_loaded_files", []).append(
            LoadedFile(path, graph, digest)
        )

    def export_view(self):
        """The store described as the exchange files export writes.

        See :func:`lazycim.export.export_files`, which asks for this when a
        backend keeps no ``sources`` of its own.
        """
        return export_view(self)

    @abstractmethod
    def _load_by_header(self, path: Path, keywords: Mapping[str, str]) -> str:
        """Load ``path`` into the graph its header's profile names; say which.

        ``keywords`` maps each vocabulary's profile IRI to its keyword. Use
        :meth:`_choose_keyword` to settle on one.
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
            self._load_vocabulary(path)

    def load_cgmes(
        self, files: Iterable[str | Path], vocabularies: Paths = ()
    ) -> dict[str, list[Path]]:
        """Load a CGMES exchange, each file into the graph of the profile it states.

        A file says what it is in its model header (``md:Model.profile``, or
        ``dcterms:conformsTo``); the vocabularies say which profile keyword
        that is. So the files can be given in any order, and need no keyword.

        Parameters
        ----------
        files : Iterable[str | Path]
            The instance files (EQ, TP, SSH, SV…).
        vocabularies : str | Path | Iterable[str | Path]
            The RDFS vocabularies, loaded first into their own graphs. Leave
            empty when the store already holds them.

        Returns
        -------
        dict[str, list[Path]]
            The files placed in each profile's graph, by profile keyword.

        Raises
        ------
        ValueError
            For a file whose header names no profile the store has a
            vocabulary for. Nothing is loaded from that file.
        """
        vocabulary_paths = _as_list(vocabularies)
        if vocabulary_paths:
            self.load_vocabularies(vocabulary_paths)
        keywords = self._schema_keywords()

        placed: dict[str, list[Path]] = {}
        for path in files:
            path = Path(path)
            keyword = self._load_by_header(path, keywords)
            placed.setdefault(keyword, []).append(path)
        return dict(sorted(placed.items()))

    @staticmethod
    def _choose_keyword(
        path: Path, profiles: Iterable[str], keywords: Mapping[str, str]
    ) -> str:
        """The keyword of the profile ``path`` conforms to.

        A file that conforms to several takes the first in CGMES order (EQ, TP,
        SSH, SV…): its statements are of that profile, and the graph is one.
        """
        profiles = set(profiles)
        found = {keywords[profile] for profile in profiles if profile in keywords}
        if not found:
            raise ValueError(
                f"{path.name} states no profile the store has a vocabulary for "
                f"(it states {', '.join(sorted(profiles)) or 'none'}), so there is "
                "no graph to put it in. Load the vocabularies first."
            )
        rank = {keyword: index for index, keyword in enumerate(DEFAULT_PRECEDENCE)}
        return min(found, key=lambda keyword: (rank.get(keyword, len(rank)), keyword))

    def _schema_keywords(self) -> dict[str, str]:
        """Each vocabulary graph's profile IRI, with the keyword it states."""
        result = self.execute(  # type: ignore[attr-defined]
            f"""
            SELECT DISTINCT ?profile ?keyword
            WHERE {{
                GRAPH ?g {{
                    ?ontology <{RDF_TYPE}> <{OWL_ONTOLOGY}> ;
                              <{DCAT_KEYWORD}> ?keyword ;
                              <{OWL_VERSION_IRI}> ?profile .
                }}
                FILTER STRSTARTS(STR(?g), "{SCHEMA_PREFIX}")
            }}
            """
        )
        return {
            row["profile"]["value"]: row["keyword"]["value"]
            for row in result["results"]["bindings"]
        }

    def _load_vocabulary(self, path: str | Path) -> None:
        """Load one vocabulary into the graph named for the keyword it states.

        This reads the keyword by parsing the file with rdflib; a backend that
        can read it more cheaply overrides this.
        """
        keyword = vocabulary_source(path).keyword
        self.load_file(path, graph=f"{SCHEMA_PREFIX}{self._named(path, keyword)}")

    @staticmethod
    def _named(path: str | Path, keyword: str | None) -> str:
        """``keyword``, or the error that a vocabulary without one has no name."""
        if not keyword:
            raise ValueError(
                f"{path} states no dcat:keyword, so there is no profile name to "
                "give its graph."
            )
        return keyword
