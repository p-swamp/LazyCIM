"""Reading a CIM/XML file line by line, so it can be patched in place.

CGMES files are flat: one subject block after another, one property per line.
The scanner maps every line to what it states, and proves it read the file
right by comparing its statements with kgraphpy's parse of the same file.
"""

import pytest
from rdflib import Graph

pytest.importorskip("kgraphpy", reason="the scan is checked against kgraphpy's parse")

from kgraphpy.utilities import load_cimxml_graph

from lazycim.cimxml_text import Unpatchable, scan, verify

from ..fixtures.cgmes_mini import (
    CIM,
    EQ_FILE,
    EU,
    INSTANCE_FILES,
    MD,
    SSH_FILE,
    TP_FILE,
    crlf_variant,
    multiline_variant,
    urn_variant,
)

RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"


def read(path) -> str:
    return path.read_bytes().decode("utf-8")


def test_the_root_tag_gives_the_declared_namespaces():
    scanned = scan(read(EQ_FILE))

    assert scanned.namespaces == {"cim": CIM, "eu": EU, "md": MD, "rdf": RDF}
    assert scanned.declarations == [1, 2, 3, 4]
    assert scanned.newline == "\n"


def test_the_header_is_a_block_of_its_own():
    scanned = scan(read(EQ_FILE))

    header = scanned.header
    assert header.qname == "md:FullModel"
    assert (header.open_index, header.close_index) == (6, 13)
    assert len(header.properties) == 6


def test_every_subject_becomes_a_block_with_its_properties():
    scanned = scan(read(EQ_FILE))

    assert [block.qname for block in scanned.blocks] == [
        "cim:ACLineSegment",
        "cim:Terminal",
        "cim:Terminal",
        "cim:ConnectivityNode",
        "cim:ConnectivityNode",
        "cim:Breaker",
    ]
    line = scanned.blocks[0]
    assert (line.id_attr, line.identifier) == (
        "ID",
        "_1a000000-0000-4000-8000-000000000001",
    )
    assert line.indent == "\t"
    assert line.property_indent == "\t\t"
    assert [p.qname for p in line.properties] == [
        "cim:ACLineSegment.r",
        "cim:ACLineSegment.x",
        "cim:IdentifiedObject.mRID",
        "cim:IdentifiedObject.name",
        "eu:IdentifiedObject.shortName",
    ]
    assert scanned.root_close_index == len(scanned.lines) - 1


def test_about_identifiers_and_blank_lines_are_read():
    scanned = scan(read(SSH_FILE))

    assert {block.id_attr for block in scanned.blocks} == {"about"}
    assert scanned.blocks[0].identifier == "#_1a000000-0000-4000-8000-000000000001"
    terminal = scanned.blocks[1].properties[0]
    assert (terminal.qname, terminal.value, terminal.is_resource) == (
        "cim:ACDCTerminal.connected",
        "true",
        False,
    )


@pytest.mark.parametrize("path", INSTANCE_FILES, ids=lambda p: p.name)
def test_what_the_scan_reads_is_what_kgraphpy_parses(path):
    scanned = scan(read(path))

    assert set(scanned.triples()) == set(load_cimxml_graph(path))


@pytest.mark.parametrize(
    ("variant", "source"),
    [(crlf_variant, SSH_FILE), (urn_variant, EQ_FILE), (urn_variant, TP_FILE)],
    ids=["crlf", "urn-EQ", "urn-TP"],
)
def test_variants_read_as_kgraphpy_parses_them(tmp_path, variant, source):
    path = variant(source, tmp_path / source.name)

    scanned = scan(read(path))

    assert set(scanned.triples()) == set(load_cimxml_graph(path))
    if variant is crlf_variant:
        assert scanned.newline == "\r\n"


def test_a_literal_over_several_lines_cannot_be_patched(tmp_path):
    path = multiline_variant(EQ_FILE, tmp_path / "EQ.xml")

    with pytest.raises(Unpatchable, match="line 20"):
        scan(read(path))


@pytest.mark.parametrize(
    "line",
    [
        '\t<cim:Breaker rdf:about="#_4a000000-0000-4000-8000-000000000009"/>',
        '\t\t<cim:IdentifiedObject.name xml:lang="en">X</cim:IdentifiedObject.name>',
        '\t<rdf:Description rdf:about="#_4a000000-0000-4000-8000-000000000009">',
    ],
    ids=["self-closing subject", "attributed literal", "untyped subject"],
)
def test_a_layout_the_scanner_does_not_know_cannot_be_patched(line):
    text = read(EQ_FILE).replace("</rdf:RDF>", f"{line}\n</rdf:RDF>")

    with pytest.raises(Unpatchable):
        scan(text)


def test_a_scan_that_disagrees_with_the_parse_is_refused():
    scanned = scan(read(EQ_FILE))
    parsed = Graph()
    for triple in load_cimxml_graph(EQ_FILE):
        parsed.add(triple)
    parsed.remove((None, None, next(iter(parsed.objects()))))

    with pytest.raises(Unpatchable, match="differ"):
        verify(scanned, parsed)


def test_a_scan_that_agrees_with_the_parse_passes():
    scanned = scan(read(EQ_FILE))

    verify(scanned, load_cimxml_graph(EQ_FILE))


def test_a_blank_line_inside_a_block_is_tolerated(tmp_path):
    # Nordic44's SSH file has whitespace-only lines inside subject blocks.
    text = read(EQ_FILE).replace(
        "\t</cim:ACLineSegment>", "\t\t\n\t</cim:ACLineSegment>", 1
    )
    path = tmp_path / "EQ.xml"
    path.write_bytes(text.encode("utf-8"))

    scanned = scan(text)

    assert len(scanned.blocks[0].properties) == 5
    verify(scanned, load_cimxml_graph(path))
