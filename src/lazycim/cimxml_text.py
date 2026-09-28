"""Read and patch CIM/XML text line by line, leaving untouched lines as they are.

CGMES exchange files are flat: a model header, then one subject block after
another, each property on a line of its own. That regularity lets an edit be
applied to the text itself -- a changed value rewrites one line, a removed
statement deletes one -- so every line the edit does not touch stays
byte-identical, where re-serialising the whole file would reorder and reformat
all of it.

Anything that does not fit that layout raises :class:`Unpatchable`, and the
caller writes the file whole instead. :func:`verify` proves a scan read the
file right by comparing its statements with a real parse.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import re
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal
from xml.etree import ElementTree

from rdflib import Graph, URIRef
from rdflib import Literal as RdfLiteral

from lazycim.constants import RDF_TYPE

if TYPE_CHECKING:
    from rdflib.term import Node

__all__ = ["Block", "PropertyLine", "ScannedFile", "Unpatchable", "scan", "verify"]

_NAME = r"[A-Za-z_][\w.-]*"
_QNAME = rf"{_NAME}:{_NAME}"

_PROLOG = re.compile(r"\s*<\?xml[^>]*\?>\s*")
_COMMENT = re.compile(r"\s*<!--.*-->\s*")
_BLANK = re.compile(r"\s*")
_ROOT_OPEN = re.compile(r"\s*<rdf:RDF\b")
_ROOT_CLOSE = re.compile(r"\s*</rdf:RDF\s*>\s*")
_DECLARATION = re.compile(rf'xmlns(?::({_NAME}))?\s*=\s*"([^"]*)"')
_SUBJECT_OPEN = re.compile(rf'(\s*)<({_QNAME})\s+rdf:(ID|about)\s*=\s*"([^"]*)"\s*>\s*')
_SUBJECT_CLOSE = re.compile(rf"(\s*)</({_QNAME})\s*>\s*")
_LITERAL = re.compile(rf"(\s*)<({_QNAME})>([^<]*)</\2\s*>\s*")
_RESOURCE = re.compile(rf'(\s*)<({_QNAME})\s+rdf:resource\s*=\s*"([^"]*)"\s*/>\s*')

#: What kgraphpy's parser recognises as an identifier inside any URI.
_UUID = re.compile(
    r"[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}"
)

_RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"


class Unpatchable(ValueError):
    """The file does not have the flat layout line patching relies on."""


@dataclass
class PropertyLine:
    """One ``<prefix:Property>`` line of a subject block.

    ``value`` is the raw text between the tags, still escaped, or the raw
    ``rdf:resource`` attribute.
    """

    index: int
    qname: str
    value: str
    is_resource: bool


@dataclass
class Block:
    """One subject: its opening line, its properties, its closing line."""

    open_index: int
    close_index: int
    qname: str
    id_attr: Literal["ID", "about"]
    identifier: str
    indent: str
    properties: list[PropertyLine] = field(default_factory=list)
    property_indent: str | None = None


@dataclass
class ScannedFile:
    """A CIM/XML file read into lines, with every line accounted for.

    Parameters
    ----------
    lines : list[str]
        The file's lines, each with its own line ending.
    newline : str
        The line ending the file uses.
    namespaces : dict[str, str]
        Prefixes the root element declares.
    declarations : list[int]
        Indices of the lines holding those declarations.
    root_open_end : int
        Index of the line that closes the root element's start tag.
    header : Block | None
        The ``md:FullModel`` block.
    blocks : list[Block]
        Every other subject block, in file order.
    root_close_index : int
        Index of the ``</rdf:RDF>`` line.
    """

    lines: list[str]
    newline: str
    namespaces: dict[str, str]
    declarations: list[int]
    root_open_end: int
    header: Block | None
    blocks: list[Block]
    root_close_index: int

    def triples(self) -> Graph:
        """What the scanned lines state, identifiers normalised as kgraphpy does."""
        graph = Graph()
        rdf_type = URIRef(RDF_TYPE)
        for block in ([self.header] if self.header else []) + self.blocks:
            subject = self.subject(block)
            graph.add((subject, rdf_type, self.expand(block.qname)))
            for prop in block.properties:
                graph.add((subject, self.expand(prop.qname), self.value(prop)))
        return graph

    def subject(self, block: Block) -> URIRef:
        """The URI kgraphpy gives the block's subject."""
        return _identifier(block.identifier, block.open_index)

    def value(self, prop: PropertyLine) -> Node:
        """The object a property line states."""
        if prop.is_resource:
            return _identifier(prop.value, prop.index)
        return RdfLiteral(_unescape(prop.value))

    def expand(self, qname: str) -> URIRef:
        """The full URI of a ``prefix:name`` in this file."""
        prefix, _, name = qname.partition(":")
        if prefix not in self.namespaces:
            raise Unpatchable(f"prefix {prefix!r} is not declared")
        return URIRef(self.namespaces[prefix] + name)


def scan(text: str) -> ScannedFile:
    """Read ``text`` into lines, blocks and properties.

    Raises
    ------
    Unpatchable
        At the first line that is not part of the flat CGMES layout, naming it.
    """
    lines = text.splitlines(keepends=True)
    newline = "\r\n" if lines and lines[0].endswith("\r\n") else "\n"

    namespaces: dict[str, str] = {}
    declarations: list[int] = []
    header: Block | None = None
    blocks: list[Block] = []
    root_open_end = root_close = -1
    current: Block | None = None
    index = 0

    def refuse(reason: str) -> Unpatchable:
        return Unpatchable(f"line {index + 1}: {reason}: {lines[index].strip()[:80]!r}")

    while index < len(lines):
        line = lines[index].rstrip("\r\n")

        if root_open_end < 0:
            if (
                _PROLOG.fullmatch(line)
                or _BLANK.fullmatch(line)
                or _COMMENT.fullmatch(line)
            ):
                index += 1
                continue
            if not _ROOT_OPEN.match(line):
                raise refuse("expected the rdf:RDF root element")
            # The root start tag may span several lines, one declaration each.
            while True:
                segment = lines[index].rstrip("\r\n")
                if "xml:base" in segment:
                    raise refuse("xml:base changes what identifiers resolve to")
                for prefix, namespace in _DECLARATION.findall(segment):
                    namespaces[prefix] = namespace
                if _DECLARATION.search(segment):
                    declarations.append(index)
                if ">" in segment:
                    break
                index += 1
                if index >= len(lines):
                    raise refuse("the root element never closes")
            root_open_end = index
            index += 1
            continue

        if current is None:
            if _BLANK.fullmatch(line) or _COMMENT.fullmatch(line):
                index += 1
                continue
            if _ROOT_CLOSE.fullmatch(line):
                root_close = index
                index += 1
                break
            opened = _SUBJECT_OPEN.fullmatch(line)
            if opened is None:
                raise refuse("expected a subject block")
            indent, qname, id_attr, identifier = opened.groups()
            if qname == "rdf:Description":
                raise refuse("an untyped subject")
            current = Block(index, -1, qname, id_attr, identifier, indent)
            index += 1
            continue

        if _BLANK.fullmatch(line) or _COMMENT.fullmatch(line):
            # Nordic44 has whitespace-only lines inside blocks; they state
            # nothing and are left where they are.
            index += 1
            continue

        closed = _SUBJECT_CLOSE.fullmatch(line)
        if closed is not None:
            if closed.group(2) != current.qname:
                raise refuse(f"expected </{current.qname}>")
            current.close_index = index
            if current.qname == "md:FullModel" and header is None:
                header = current
            else:
                blocks.append(current)
            current = None
            index += 1
            continue

        literal = _LITERAL.fullmatch(line)
        resource = None if literal else _RESOURCE.fullmatch(line)
        if literal is None and resource is None:
            raise refuse("expected a property on one line")
        indent, qname, value = (literal or resource).groups()
        current.properties.append(
            PropertyLine(index, qname, value, resource is not None)
        )
        if current.property_indent is None:
            current.property_indent = indent
        index += 1

    if current is not None or root_close < 0:
        raise Unpatchable("the file ends inside an element")
    for trailing in range(index, len(lines)):
        if not _BLANK.fullmatch(lines[trailing].rstrip("\r\n")):
            index = trailing
            raise refuse("content after </rdf:RDF>")

    scanned = ScannedFile(
        lines,
        newline,
        namespaces,
        declarations,
        root_open_end,
        header,
        blocks,
        root_close,
    )
    for block in ([header] if header else []) + blocks:
        scanned.expand(block.qname)
        for prop in block.properties:
            scanned.expand(prop.qname)
    return scanned


def verify(scanned: ScannedFile, parsed: Graph) -> None:
    """Refuse a scan whose statements are not exactly the file's parsed ones.

    Raises
    ------
    Unpatchable
        When they differ, so the scan cannot be trusted to patch the file.
    """
    read, expected = set(scanned.triples()), set(parsed)
    if read != expected:
        raise Unpatchable(
            f"the scanned lines and the parsed file differ by "
            f"{len(read - expected)} and {len(expected - read)} statements"
        )


def _identifier(value: str, index: int) -> URIRef:
    """An identifier as kgraphpy parses it: any UUID becomes ``urn:uuid:``."""
    found = _UUID.search(value)
    if found is not None:
        return URIRef(f"urn:uuid:{found.group(0).lower()}")
    if value.startswith(("#", "_")) or ":" not in value:
        raise Unpatchable(
            f"line {index + 1}: {value!r} is a relative identifier without a UUID"
        )
    return URIRef(value)


def _unescape(text: str) -> str:
    if "&" not in text:
        return text
    return ElementTree.fromstring(f"<v>{text}</v>").text or ""
