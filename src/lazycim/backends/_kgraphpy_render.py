"""Render single CIM/XML lines exactly as kgraphpy's serializer writes them.

The line patcher rewrites only the lines an edit touches. Having kgraphpy
render those lines keeps them identical in form to the lines it writes for a
whole file: the same escaping, the same identifier qualifiers, the same qnames.

kgraphpy has no public API for a single line, so this module drives its
serializer's internals (``_init_qualifier_resolver``, ``_namespace_lookup``,
``_resolve_qname``). This is the only module that does, and
``tests/unit/test_kgraphpy_render.py`` pins the output it relies on.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from typing import TYPE_CHECKING, Literal
from xml.sax.saxutils import quoteattr

from kgraphpy.cimxml_serializer import CIMXMLSerializer
from kgraphpy.qualifiers import is_uuid_qualified
from rdflib import Graph

if TYPE_CHECKING:
    from collections.abc import Iterable, Mapping

    from rdflib.term import Node

    from lazycim.export import Qualifier


class LineRenderer:
    """Renders the lines of one CIM/XML file, without indentation or newline.

    Parameters
    ----------
    namespaces : Mapping[str, str]
        The file's declared prefixes, as ``{prefix: namespace}``.
    qualifier : {"underscore", "urn"}
        The file's identifier style.
    """

    def __init__(self, namespaces: Mapping[str, str], qualifier: Qualifier) -> None:
        self._namespaces = dict(namespaces)
        self._qualifier = qualifier
        self._lines: list[str] = []

        serializer = CIMXMLSerializer(Graph())
        serializer.write = self._collect
        serializer._init_qualifier_resolver(qualifier)
        # Longest namespace first, as kgraphpy orders it, so a namespace that
        # prefixes another never captures the other's terms.
        serializer._namespace_lookup = sorted(
            ((namespace, prefix) for prefix, namespace in self._namespaces.items()),
            key=lambda item: len(item[0]),
            reverse=True,
        )
        self._serializer = serializer

    def _collect(self, text: str) -> int:
        self._lines.append(text)
        return len(text)

    def property(self, predicate: Node, obj: Node) -> str:
        """One property element: ``<p>value</p>`` or ``<p rdf:resource="..."/>``."""
        self._lines.clear()
        resolver = self._serializer.qualifier_resolver
        self._serializer.predicate(
            predicate, obj, depth=0, use_qualifier=is_uuid_qualified(resolver, obj)
        )
        return "".join(self._lines).rstrip("\n")

    def open_tag(
        self, rdf_type: Node, subject: Node, id_attr: Literal["ID", "about"]
    ) -> str:
        """The element that opens a subject's block.

        ``rdf:ID`` only exists for underscore identifiers; a ``urn`` file always
        gets ``rdf:about``.
        """
        resolver = self._serializer.qualifier_resolver
        if id_attr == "ID" and self._qualifier == "underscore":
            attribute = (
                f"rdf:ID={quoteattr(resolver.convert_to_special_qualifier(subject))}"
            )
        else:
            attribute = (
                f"rdf:about={quoteattr(resolver.convert_to_default_qualifier(subject))}"
            )
        return f"<{self._qname(rdf_type)} {attribute}>"

    def close_tag(self, rdf_type: Node) -> str:
        """The element that closes a subject's block."""
        return f"</{self._qname(rdf_type)}>"

    def missing_namespaces(self, terms: Iterable[Node]) -> set[str]:
        """The namespaces of ``terms`` the file does not declare a prefix for."""
        declared = tuple(self._namespaces.values())
        missing = set()
        for term in terms:
            text = str(term)
            if not text.startswith(declared):
                missing.add(namespace_of(text))
        return missing

    def _qname(self, term: Node) -> str:
        return self._serializer._resolve_qname(str(term))


def namespace_of(uri: str) -> str:
    """The namespace part of ``uri``: up to and including its last ``#`` or ``/``."""
    cut = max(uri.rfind("#"), uri.rfind("/"))
    return uri[: cut + 1]
