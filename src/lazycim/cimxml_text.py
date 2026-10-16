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
from collections import Counter, defaultdict
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Literal, Protocol
from xml.etree import ElementTree

from rdflib import Graph, URIRef
from rdflib import Literal as RdfLiteral

from lazycim.constants import DCAT_DATASET, MD_FULL_MODEL, RDF_TYPE

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Mapping

    from rdflib.term import Node

    type Triple = tuple[Node, Node, Node]

__all__ = [
    "Block",
    "PropertyLine",
    "Renderer",
    "ScannedFile",
    "Unpatchable",
    "patch",
    "scan",
    "verify",
]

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
        The model header block: an ``md:FullModel`` or a ``dcat:Dataset``.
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


#: The subject types a model header is written as, CIM 61970-552 and W3C.
_HEADERS = frozenset({MD_FULL_MODEL, DCAT_DATASET})


def _expanded(qname: str, namespaces: Mapping[str, str]) -> str:
    """``prefix:local`` as a full IRI, by the file's own declarations."""
    prefix, _, local = qname.partition(":")
    return f"{namespaces.get(prefix, prefix + ':')}{local}"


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
        shown = lines[index].strip()[:80] if index < len(lines) else "end of file"
        return Unpatchable(f"line {index + 1}: {reason}: {shown!r}")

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
            if header is None and _expanded(current.qname, namespaces) in _HEADERS:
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


# ======================================================
# Patching
# ======================================================


class Renderer(Protocol):
    """Renders single lines of one file; see ``LineRenderer`` for kgraphpy's."""

    def property(self, predicate: Node, obj: Node) -> str:
        """One property line: ``<cim:X.y>value</cim:X.y>``, or a reference."""
        ...

    def open_tag(self, rdf_type: Node, subject: Node, id_attr: str) -> str:
        """The opening line of a subject block, naming it by ``id_attr``."""
        ...

    def close_tag(self, rdf_type: Node) -> str:
        """The closing line of a subject block."""
        ...

    def missing_namespaces(self, terms: Iterable[Node]) -> set[str]:
        """The namespaces ``terms`` use that the file does not yet declare."""
        ...


type RendererFactory = Callable[[Mapping[str, str], str], Renderer]


@dataclass
class _Edits:
    """Line-level edits, applied in one pass so indices never shift."""

    replace: dict[int, str] = field(default_factory=dict)
    delete: set[int] = field(default_factory=set)
    insert: defaultdict[int, list[str]] = field(
        default_factory=lambda: defaultdict(list)
    )


def patch(
    scanned: ScannedFile,
    *,
    removed: set[Triple],
    added: set[Triple],
    renderer: RendererFactory,
    qualifier: str,
    header: Graph | None = None,
    prefixes: Mapping[str, str] | None = None,
    default_id_attr: Callable[[Node], str] | None = None,
) -> str:
    """Apply an edit to a scanned file's text, touching only the lines it must.

    * A statement removed and another added for the same subject and predicate
      -- an edited value -- rewrite that one line in place.
    * Any other removed statement deletes its line; a subject whose type is
      removed loses its whole block.
    * An added statement about a subject the file describes goes on a new line
      just before that block closes; a new subject gets a new block just
      before ``</rdf:RDF>``.
    * A prefix the file lacks is declared on one new line in the root tag.
    * With ``header``, the model header block is patched the same way, its
      opening line rewritten if the model's identity changed.

    Parameters
    ----------
    scanned : ScannedFile
        The file as read by :func:`scan`.
    removed, added : set[Triple]
        Body statements to take out and put in, as the source graph states them.
    renderer : RendererFactory
        ``renderer(namespaces, qualifier)`` builds the line renderer.
    qualifier : str
        The file's identifier style, ``"underscore"`` or ``"urn"``.
    header : Graph | None
        The header the file should have; ``None`` leaves it alone.
    prefixes : Mapping[str, str] | None
        Preferred prefix for a namespace the file must newly declare, as
        ``{namespace: prefix}``.
    default_id_attr : Callable[[Node], str] | None
        ``rdf:ID`` or ``rdf:about`` for a new block, when the file has no block
        at all to follow.

    Returns
    -------
    str
        The patched text.

    Raises
    ------
    Unpatchable
        When the edit cannot be expressed as line edits of this file.
    """
    rdf_type = URIRef(RDF_TYPE)
    edits = _Edits()

    namespaces = dict(scanned.namespaces)
    needed = {p for _s, p, _o in added} | {o for _s, p, o in added if p == rdf_type}
    if header is not None:
        needed |= {p for _s, p, _o in header} | set(header.objects(None, rdf_type))
    missing = renderer(namespaces, qualifier).missing_namespaces(needed)
    for namespace in sorted(missing):
        prefix = _new_prefix(namespace, namespaces, prefixes or {})
        _declare(scanned, prefix, namespace, edits)
        namespaces[prefix] = namespace

    body = renderer(namespaces, qualifier)
    _patch_blocks(
        scanned,
        scanned.blocks,
        removed,
        added,
        body,
        edits,
        create=True,
        default_id_attr=default_id_attr,
    )
    if header is not None:
        _patch_header(scanned, header, renderer(namespaces, "urn"), edits)
    _drop_doubled_blanks(scanned, edits)

    out: list[str] = []
    for index, line in enumerate(scanned.lines):
        out.extend(edits.insert.get(index, ()))
        if index not in edits.delete:
            out.append(edits.replace.get(index, line))
    out.extend(edits.insert.get(len(scanned.lines), ()))
    return "".join(out)


def _patch_blocks(
    scanned: ScannedFile,
    blocks: list[Block],
    removed: set[Triple],
    added: set[Triple],
    render: Renderer,
    edits: _Edits,
    *,
    create: bool,
    default_id_attr: Callable[[Node], str] | None = None,
) -> None:
    """Turn removed and added statements about ``blocks`` into line edits."""
    rdf_type = URIRef(RDF_TYPE)
    newline = scanned.newline

    located: dict[Triple, list[PropertyLine]] = defaultdict(list)
    block_of: dict[Node, Block] = {}
    for block in blocks:
        subject = scanned.subject(block)
        if subject in block_of:
            raise Unpatchable(f"{subject} is described by two blocks")
        block_of[subject] = block
        for prop in block.properties:
            triple = (subject, scanned.expand(prop.qname), scanned.value(prop))
            located[triple].append(prop)

    removed_values: dict[tuple[Node, Node], list[PropertyLine]] = defaultdict(list)
    removed_types: dict[Node, Node] = {}
    for triple in sorted(removed):
        subject, predicate, obj = triple
        if predicate == rdf_type:
            block = block_of.get(subject)
            if block is None or scanned.expand(block.qname) != obj:
                raise Unpatchable(f"{subject} is not typed {obj} in this file")
            removed_types[subject] = obj
            continue
        if not located.get(triple):
            raise Unpatchable(f"the file does not state {triple}")
        removed_values[(subject, predicate)].append(located[triple].pop(0))

    added_values: dict[tuple[Node, Node], list[Node]] = defaultdict(list)
    added_types: dict[Node, list[Node]] = defaultdict(list)
    for subject, predicate, obj in sorted(added):
        if predicate == rdf_type:
            added_types[subject].append(obj)
        else:
            added_values[(subject, predicate)].append(obj)

    # An edited value: one line out, one in, in the same place.
    pending: dict[Node, list[tuple[Node, Node]]] = defaultdict(list)
    for (subject, predicate), objects in added_values.items():
        lines_out = sorted(removed_values.pop((subject, predicate), []), key=_index)
        for prop, obj in zip(lines_out, objects, strict=False):
            edits.replace[prop.index] = _relined(
                scanned.lines[prop.index], render.property(predicate, obj)
            )
        edits.delete.update(prop.index for prop in lines_out[len(objects) :])
        pending[subject].extend((predicate, obj) for obj in objects[len(lines_out) :])
    for props in removed_values.values():
        edits.delete.update(prop.index for prop in props)

    for subject, old_type in removed_types.items():
        block = block_of[subject]
        new_types = added_types.pop(subject, [])
        if len(new_types) == 1:
            edits.replace[block.open_index] = _relined(
                scanned.lines[block.open_index],
                render.open_tag(new_types[0], subject, block.id_attr),
            )
            edits.replace[block.close_index] = _relined(
                scanned.lines[block.close_index], render.close_tag(new_types[0])
            )
            continue
        # Deleting the block deletes every line in it, so it is only right when
        # every statement in it is going too.
        kept = [p for p in block.properties if p.index not in edits.delete]
        if new_types or pending.get(subject) or kept:
            raise Unpatchable(
                f"{subject} loses its type {old_type} but not its statements"
            )
        edits.delete.update(range(block.open_index, block.close_index + 1))

    for subject in added_types:
        if subject in block_of:
            raise Unpatchable(f"{subject} would be typed twice in one file")

    property_indent = _common((b.property_indent for b in blocks), "\t\t")
    for subject, statements in pending.items():
        block = block_of.get(subject)
        if block is not None and statements:
            indent = block.property_indent or property_indent
            edits.insert[block.close_index].extend(
                f"{indent}{render.property(p, o)}{newline}"
                for p, o in _ordered(statements)
            )

    new_subjects = set(added_types) | {
        s for s, st in pending.items() if st and s not in block_of
    }
    if not new_subjects:
        return
    if not create:
        raise Unpatchable("a new subject in the model header")
    block_indent = _common((b.indent for b in blocks), "\t")
    for subject in sorted(
        new_subjects, key=lambda s: (str(added_types.get(s, [""])[0]), str(s))
    ):
        types = added_types.get(subject, [])
        if len(types) != 1:
            raise Unpatchable(f"new subject {subject} has {len(types)} types, not one")
        id_attr = _id_attr_for(scanned, blocks, types[0], default_id_attr)
        lines = [
            f"{block_indent}{render.open_tag(types[0], subject, id_attr)}{newline}"
        ]
        lines.extend(
            f"{property_indent}{render.property(p, o)}{newline}"
            for p, o in _ordered(pending.get(subject, []))
        )
        lines.append(f"{block_indent}{render.close_tag(types[0])}{newline}")
        edits.insert[scanned.root_close_index].extend(lines)


def _patch_header(
    scanned: ScannedFile, header: Graph, render: Renderer, edits: _Edits
) -> None:
    """Patch the model header block to state ``header``, identity included."""
    block = scanned.header
    if block is None:
        raise Unpatchable("the file has no model header to patch")
    subjects = set(header.subjects())
    if len(subjects) != 1:
        raise Unpatchable("a header must describe exactly one model")
    (new,) = subjects
    old = scanned.subject(block)

    current = {triple for triple in scanned.triples() if triple[0] == old}
    wanted = {(old, p, o) for _s, p, o in header}
    _patch_blocks(
        scanned,
        [block],
        current - wanted,
        wanted - current,
        render,
        edits,
        create=False,
    )
    if new != old:
        edits.replace[block.open_index] = _relined(
            scanned.lines[block.open_index],
            render.open_tag(scanned.expand(block.qname), new, "about"),
        )


def _declare(scanned: ScannedFile, prefix: str, namespace: str, edits: _Edits) -> None:
    """Declare ``prefix`` in the root tag, in the style of the last declaration."""
    if not scanned.declarations:
        raise Unpatchable("the root element declares no namespace to follow")
    last = scanned.declarations[-1]
    declaration = f'xmlns:{prefix}="{namespace}"'
    text = edits.replace.get(last, scanned.lines[last])
    body = text.rstrip("\r\n")
    if ">" in body:
        # The declarations end on the tag's closing line: add this one before ">".
        cut = body.rindex(">")
        edits.replace[last] = (
            f"{body[:cut].rstrip()} {declaration}{body[cut:]}{text[len(body) :]}"
        )
        return
    indent = body[: len(body) - len(body.lstrip())]
    if body.lstrip().startswith("<rdf:RDF"):
        indent = "\t\t"
    edits.insert[last + 1].append(f"{indent}{declaration}{scanned.newline}")


def _new_prefix(
    namespace: str, namespaces: dict[str, str], preferred: Mapping[str, str]
) -> str:
    wanted = preferred.get(namespace)
    if wanted and wanted not in namespaces:
        return wanted
    number = 1
    while f"ns{number}" in namespaces:
        number += 1
    return f"ns{number}"


def _id_attr_for(
    scanned: ScannedFile,
    blocks: list[Block],
    rdf_type: Node,
    default_id_attr: Callable[[Node], str] | None,
) -> str:
    """The identifier attribute a new block of ``rdf_type`` should use.

    Blocks of the same type in the file decide; failing that, the file's
    majority; failing that -- a file without blocks -- ``default_id_attr``.
    """
    same = [b.id_attr for b in blocks if scanned.expand(b.qname) == rdf_type]
    for group in (same, [b.id_attr for b in blocks]):
        if group:
            return max(("about", "ID"), key=group.count)
    return default_id_attr(rdf_type) if default_id_attr else "about"


def _drop_doubled_blanks(scanned: ScannedFile, edits: _Edits) -> None:
    """Where a deleted block sat between two blank lines, keep only one."""
    lines = scanned.lines

    def blank(index: int) -> bool:
        return 0 <= index < len(lines) and not lines[index].strip()

    for block in scanned.blocks:
        if block.open_index not in edits.delete:
            continue
        before = block.open_index - 1
        while before in edits.delete:
            before -= 1
        after = block.close_index + 1
        while after in edits.delete:
            after += 1
        if blank(before) and blank(after) and not edits.insert.get(after):
            edits.delete.add(after)


def _relined(original: str, content: str) -> str:
    """``content`` with the indentation and line ending of ``original``."""
    body = original.rstrip("\r\n")
    indent = body[: len(body) - len(body.lstrip())]
    return f"{indent}{content}{original[len(body) :]}"


def _ordered(statements: Iterable[tuple[Node, Node]]) -> list[tuple[Node, Node]]:
    return sorted(statements, key=lambda po: (str(po[0]), str(po[1])))


def _common(values: Iterable[str | None], default: str) -> str:
    counted = Counter(value for value in values if value)
    return counted.most_common(1)[0][0] if counted else default


def _index(prop: PropertyLine) -> int:
    return prop.index
