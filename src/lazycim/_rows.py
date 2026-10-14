"""Turning one resource's SPARQL rows into field values, with no I/O.

The repository fetches the rows and wraps the references it is handed in
lazy proxies; every decision about literal coercion, reference detection and
reverse-collection naming is made here, where it can be tested on plain rows.
"""

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import Any

from lazycim._names import local_name, pluralize, property_name
from lazycim._rdf import Term, coerce_literal, decode  # noqa: F401
from lazycim.constants import RDF_TYPE

# Matches any RFC 3986 URI scheme (e.g. http://, file://, ftp://) so backends
# such as RDFStore that emit file:// resource URIs are still treated as references.
_URI_SCHEME_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")


def looks_like_uri(value: Any) -> bool:
    """Check if a value looks like a URI or URN reference (any scheme, not just http/https)."""
    if not isinstance(value, str):
        return False
    return value.startswith("urn:") or bool(_URI_SCHEME_PATTERN.match(value))


@dataclass(frozen=True)
class ForwardFields:
    """What a resource's own `?s ?p ?o` triples say about it."""

    #: Field name -> coerced literal value.
    literals: dict[str, Any]
    #: Field name -> the URIs it points at, in row order.
    references: dict[str, list[str]]
    #: Every rdf:type the resource declares.
    rdf_types: list[str]
    #: Field name -> the predicates it was read from, for cache expiry rules.
    predicates: dict[str, set[str]] = field(default_factory=dict)
    #: Predicate IRI -> the terms the store holds for it, as they were stated.
    terms: dict[str, tuple[Term, ...]] = field(default_factory=dict)
    #: Predicate IRI -> its literal value, the last one stated.
    literals_by_predicate: dict[str, Any] = field(default_factory=dict)
    #: Predicate IRI -> the URIs it points at, in row order.
    references_by_predicate: dict[str, list[str]] = field(default_factory=dict)


def forward_fields(rows: list[dict[str, Any]]) -> ForwardFields:
    """Split a resource's forward rows into literals, references and types.

    An object is a :class:`~lazycim._rdf.Term` when the backend said what kind
    of term it is, and that decides whether it is a reference: a literal that
    merely looks like a URL stays text. A bare string carries no kind, so only
    then does its look decide, as it always did for duck-typed backends.
    """
    literals: dict[str, Any] = {}
    references: dict[str, list[str]] = {}
    rdf_types: list[str] = []
    predicates: dict[str, set[str]] = {}
    terms: dict[str, list[Term]] = {}
    literals_by_predicate: dict[str, Any] = {}
    references_by_predicate: dict[str, list[str]] = {}

    for row in rows:
        predicate, obj = row["p"], row["o"]
        term = obj if isinstance(obj, Term) else Term(obj)
        if predicate == RDF_TYPE:
            rdf_types.append(term.value)
            continue

        name = property_name(predicate)
        predicates.setdefault(name, set()).add(predicate)
        terms.setdefault(predicate, []).append(term)
        reference = (
            looks_like_uri(term.value) if term.kind is None else term.kind == "uri"
        )
        if reference:
            # One graph states a triple once; two graphs (EQ and TP) may both
            # state it, which is still one reference.
            for found in (
                references.setdefault(name, []),
                references_by_predicate.setdefault(predicate, []),
            ):
                if term.value not in found:
                    found.append(term.value)
        else:
            literals[name] = decode(term)
            literals_by_predicate[predicate] = literals[name]

    return ForwardFields(
        literals,
        references,
        rdf_types,
        predicates=predicates,
        terms={predicate: tuple(found) for predicate, found in terms.items()},
        literals_by_predicate=literals_by_predicate,
        references_by_predicate=references_by_predicate,
    )


def reverse_collections(rows: list[dict[str, str]]) -> dict[str, list[str]]:
    """Group the resources linking to one resource into named collections.

    Each subject is listed once per collection, however many predicates link
    it. rdf:type rows are skipped: they point at a class resource, but are not
    a relationship of it.
    """
    collections: dict[str, list[str]] = {}
    for row in rows:
        if row["p"] == RDF_TYPE:
            continue
        name = reverse_collection_name(row["p"], row.get("type"))
        subjects = collections.setdefault(name, [])
        if row["s"] not in subjects:
            subjects.append(row["s"])
    return collections


def reverse_collection_predicates(rows: list[dict[str, str]]) -> dict[str, set[str]]:
    """The predicates behind each collection `reverse_collections` names."""
    predicates: dict[str, set[str]] = {}
    for row in rows:
        if row["p"] == RDF_TYPE:
            continue
        name = reverse_collection_name(row["p"], row.get("type"))
        predicates.setdefault(name, set()).add(row["p"])
    return predicates


def reverse_collection_name(predicate: str, subject_type: str | None) -> str:
    """Name a reverse link after the class it comes from, pluralized.

    ``Terminal.ConductingEquipment`` names it ``Terminals``. A predicate with no
    ``Owner.field`` shape falls back to the subject's type, and failing that to
    the predicate's own name.
    """
    owner, dot, _ = local_name(predicate).partition(".")
    if not dot and subject_type:
        owner = local_name(subject_type)
    return pluralize(owner)
