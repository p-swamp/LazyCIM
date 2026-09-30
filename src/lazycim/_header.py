"""The model header of an exchange file, read W3C first and CIM as fallback.

A CGMES 3.0 file opens with an IEC 61970-552 ``md:FullModel``; a Network Code
file with a W3C ``dcat:Dataset`` described in DCAT and Dublin Core. Both state
the same roles -- the profiles the data conforms to, when it was issued, its
version, what it supersedes and what it depends on -- under different terms.

Every role is read from its W3C term when the header states it and from its
``md:`` term otherwise, so a file is understood whichever way it was written.
A header is written back in the vocabulary it was read in.

This module is private: it is the one place that knows both vocabularies.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from dataclasses import dataclass
from typing import Literal

from rdflib import Graph, URIRef
from rdflib.term import Node

from lazycim.constants import (
    DCAT_DATASET,
    DCAT_PREVIOUS_VERSION,
    DCAT_VERSION,
    DCTERMS_CONFORMS_TO,
    DCTERMS_DESCRIPTION,
    DCTERMS_ISSUED,
    DCTERMS_REQUIRES,
    MD_CREATED,
    MD_DEPENDENT_ON,
    MD_DESCRIPTION,
    MD_FULL_MODEL,
    MD_PROFILE,
    MD_SUPERSEDES,
    MD_VERSION,
    RDF_TYPE,
)

__all__ = [
    "CIM",
    "W3C",
    "Header",
    "HeaderVocabulary",
    "find_header",
    "first_value",
    "values",
]

type Role = Literal[
    "profile", "issued", "version", "supersedes", "depends_on", "description"
]


@dataclass(frozen=True)
class HeaderVocabulary:
    """The term each header role is stated with in one vocabulary."""

    name: str
    type: URIRef
    profile: URIRef
    issued: URIRef
    version: URIRef
    supersedes: URIRef
    depends_on: URIRef
    description: URIRef

    def term(self, role: Role) -> URIRef:
        return getattr(self, role)


#: DCAT and Dublin Core, as ENTSO-E's Network Code header example uses them.
W3C = HeaderVocabulary(
    name="w3c",
    type=URIRef(DCAT_DATASET),
    profile=URIRef(DCTERMS_CONFORMS_TO),
    issued=URIRef(DCTERMS_ISSUED),
    version=URIRef(DCAT_VERSION),
    supersedes=URIRef(DCAT_PREVIOUS_VERSION),
    depends_on=URIRef(DCTERMS_REQUIRES),
    description=URIRef(DCTERMS_DESCRIPTION),
)

#: IEC 61970-552 model description, as every CGMES 3.0 file uses it.
CIM = HeaderVocabulary(
    name="cim",
    type=URIRef(MD_FULL_MODEL),
    profile=URIRef(MD_PROFILE),
    issued=URIRef(MD_CREATED),
    version=URIRef(MD_VERSION),
    supersedes=URIRef(MD_SUPERSEDES),
    depends_on=URIRef(MD_DEPENDENT_ON),
    description=URIRef(MD_DESCRIPTION),
)

#: Most preferred first.
VOCABULARIES: tuple[HeaderVocabulary, ...] = (W3C, CIM)


@dataclass(frozen=True)
class Header:
    """Where a file's header is, which vocabulary it is in, what it conforms to."""

    subject: URIRef
    vocabulary: HeaderVocabulary
    profiles: frozenset[str]


def find_header(graph: Graph) -> Header | None:
    """The header ``graph`` holds, or ``None`` when it has none.

    A subject typed both ``dcat:Dataset`` and ``md:FullModel`` is read as W3C.
    """
    rdf_type = URIRef(RDF_TYPE)
    for vocabulary in VOCABULARIES:
        subject = next(iter(sorted(graph.subjects(rdf_type, vocabulary.type))), None)
        if isinstance(subject, URIRef):
            profiles = frozenset(
                str(value) for value in values(graph, subject, "profile")
            )
            return Header(subject, vocabulary, profiles)
    return None


def values(graph: Graph, subject: Node, role: Role) -> list[Node]:
    """What the header states for ``role``: its W3C term's values, else its CIM term's."""
    for vocabulary in VOCABULARIES:
        found = sorted(graph.objects(subject, vocabulary.term(role)))
        if found:
            return found
    return []


def first_value(graph: Graph, subject: Node, role: Role) -> Node | None:
    """One value for ``role``, W3C first; ``None`` when neither term is stated."""
    found = values(graph, subject, role)
    return found[0] if found else None
