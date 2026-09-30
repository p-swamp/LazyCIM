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
from lazycim.constants import RDF_TYPE

# Matches any RFC 3986 URI scheme (e.g. http://, file://, ftp://) so backends
# such as RDFStore that emit file:// resource URIs are still treated as references.
_URI_SCHEME_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")


def looks_like_uri(value: Any) -> bool:
    """Check if a value looks like a URI or URN reference (any scheme, not just http/https)."""
    if not isinstance(value, str):
        return False
    return value.startswith("urn:") or bool(_URI_SCHEME_PATTERN.match(value))


def coerce_literal(value: Any) -> Any:
    """Coerce RDF string literals to native Python bool, int, or float when possible."""
    if not isinstance(value, str):
        return value

    lower = value.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False

    try:
        if "." in value or "e" in lower:
            return float(value)
        return int(value)
    except ValueError:
        return value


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


def forward_fields(rows: list[dict[str, str]]) -> ForwardFields:
    """Split a resource's forward rows into literals, references and types."""
    literals: dict[str, Any] = {}
    references: dict[str, list[str]] = {}
    rdf_types: list[str] = []
    predicates: dict[str, set[str]] = {}

    for row in rows:
        predicate, obj = row["p"], row["o"]
        if predicate == RDF_TYPE:
            rdf_types.append(obj)
            continue
        name = property_name(predicate)
        predicates.setdefault(name, set()).add(predicate)
        if looks_like_uri(obj):
            references.setdefault(name, []).append(obj)
        else:
            literals[name] = coerce_literal(obj)

    return ForwardFields(literals, references, rdf_types, predicates)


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
