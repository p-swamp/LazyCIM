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

from dataclasses import dataclass
from typing import TYPE_CHECKING, Literal

if TYPE_CHECKING:
    from pathlib import Path

    from rdflib import Graph

__all__ = ["SourceFile"]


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
    """

    path: Path
    kind: Literal["instance", "vocabulary"]
    triples: Graph
