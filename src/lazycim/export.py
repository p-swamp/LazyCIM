"""Write a merged CIM graph back out as the CGMES files it was loaded from.

A CGMES exchange is several files -- EQ, SSH, TP, SV, ... -- that describe the
same objects, and a repository merges them into one graph. Writing back means
undoing that merge: every statement has to land in the file it came from, and a
statement that is new has to be sent to the file whose profile declares it.

The module is pure rdflib. Which file a statement came from is recorded by the
backend at load time as a :class:`SourceFile`; everything here works on those
records and on graphs, so it can be tested without any file format involved.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal

from rdflib import Graph

if TYPE_CHECKING:
    from pathlib import Path

    from rdflib import URIRef

__all__ = ["Qualifier", "SourceFile"]

#: How a CIM/XML file writes identifiers: ``_x``/``#_x``, or ``urn:uuid:x``.
type Qualifier = Literal["underscore", "urn"]


@dataclass(frozen=True, eq=False)
class SourceFile:
    """One file a backend loaded, as it was when loaded.

    Compared by identity, so a source can key a dict even though it holds
    graphs: two loads of the same path are two different sources.

    Parameters
    ----------
    path : Path
        Where the file was read from.
    kind : {"instance", "vocabulary"}
        Model data, which export writes back, or an RDFS vocabulary, which only
        says which profile declares what.
    triples : Graph
        The file's own statements, without its model header.
    header_subject : URIRef | None
        The model's identity -- the ``md:FullModel`` subject -- if it has one.
    header : Graph
        The model header statements, kept apart because the header describes
        the file rather than the grid.
    profiles : frozenset[str]
        The profile IRIs the file conforms to: its ``md:Model.profile`` values
        for an instance file, its ``owl:versionIRI`` for a vocabulary. This is
        what ties data to the vocabulary that declares it.
    keyword : str | None
        A vocabulary's short profile name (``dcat:keyword``), such as ``"EQ"``.
    qualifier : {"underscore", "urn"}
        How the file wrote identifiers: ``_x``/``#_x`` or ``urn:uuid:x``. The
        parser normalises both to ``urn:uuid:x``, so this is the only record of
        which form to write back.
    sha256 : str
        Hex digest of the bytes read, so an export can tell whether the file on
        disk is still the one the graph was loaded from.
    """

    path: Path
    kind: Literal["instance", "vocabulary"]
    triples: Graph
    header_subject: URIRef | None = None
    header: Graph = field(default_factory=Graph)
    profiles: frozenset[str] = frozenset()
    keyword: str | None = None
    qualifier: Qualifier = "underscore"
    sha256: str = ""
