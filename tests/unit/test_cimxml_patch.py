"""Patching a CIM/XML file in place: only the edited lines change.

Each test applies an edit to a mini file's text and checks the exact line
diff against the original -- the property profile export is judged on.
"""

import difflib

import pytest
from rdflib import Graph, Literal, URIRef

pytest.importorskip("kgraphpy", reason="patched lines are rendered by kgraphpy")

from kgraphpy.utilities import load_cimxml_graph

from lazycim.backends._kgraphpy_render import LineRenderer
from lazycim.cimxml_text import Unpatchable, patch, scan

from ..fixtures.cgmes_mini import (
    BREAKER,
    CIM,
    EQ_FILE,
    EQ_HEADER,
    EU,
    LINE,
    MD,
    NODE_2,
    SSH_FILE,
    TERMINAL_2,
    TP_FILE,
    crlf_variant,
)

RDF_TYPE = URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")


def cim(name: str) -> URIRef:
    return URIRef(f"{CIM}{name}")


def md(name: str) -> URIRef:
    return URIRef(f"{MD}{name}")


def read(path) -> str:
    return path.read_bytes().decode("utf-8")


def apply(text: str, removed=(), added=(), qualifier="underscore", **options) -> str:
    return patch(
        scan(text),
        removed=set(removed),
        added=set(added),
        renderer=LineRenderer,
        qualifier=qualifier,
        **options,
    )


def line_diff(before: str, after: str) -> list[str]:
    """The changed lines only, marked '-' or '+', without line endings."""
    return [
        line
        for line in difflib.unified_diff(
            before.splitlines(), after.splitlines(), lineterm="", n=0
        )
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]


def statements(text: str, tmp_path) -> set:
    path = tmp_path / "patched.xml"
    path.write_bytes(text.encode("utf-8"))
    return set(load_cimxml_graph(path))


# ======================================================
# Body edits
# ======================================================


def test_no_edit_is_byte_identical():
    text = read(EQ_FILE)

    assert apply(text) == text


def test_a_changed_value_rewrites_one_line_in_place():
    text = read(EQ_FILE)
    r = cim("ACLineSegment.r")

    patched = apply(
        text,
        removed={(URIRef(LINE), r, Literal("7.056"))},
        added={(URIRef(LINE), r, Literal("0.123"))},
    )

    assert line_diff(text, patched) == [
        "-\t\t<cim:ACLineSegment.r>7.056</cim:ACLineSegment.r>",
        "+\t\t<cim:ACLineSegment.r>0.123</cim:ACLineSegment.r>",
    ]


def test_a_removed_statement_deletes_one_line():
    text = read(EQ_FILE)

    patched = apply(
        text,
        removed={
            (URIRef(LINE), URIRef(f"{EU}IdentifiedObject.shortName"), Literal("L1"))
        },
    )

    assert line_diff(text, patched) == [
        "-\t\t<eu:IdentifiedObject.shortName>L1</eu:IdentifiedObject.shortName>"
    ]


def test_one_of_two_values_of_a_predicate_can_go(tmp_path):
    name = cim("IdentifiedObject.name")
    text = apply(read(EQ_FILE), added={(URIRef(LINE), name, Literal("ALIAS"))})

    patched = apply(text, removed={(URIRef(LINE), name, Literal("LINE-1"))})

    assert line_diff(text, patched) == [
        "-\t\t<cim:IdentifiedObject.name>LINE-1</cim:IdentifiedObject.name>"
    ]
    assert (URIRef(LINE), name, Literal("ALIAS")) in statements(patched, tmp_path)


def test_an_added_statement_goes_before_its_block_closes():
    text = read(SSH_FILE)
    locked = (URIRef(BREAKER), cim("Switch.locked"), Literal("false"))

    patched = apply(text, added={locked})

    assert line_diff(text, patched) == [
        "+\t\t<cim:Switch.locked>false</cim:Switch.locked>"
    ]
    lines = patched.splitlines()
    assert lines[
        lines.index("\t\t<cim:Switch.locked>false</cim:Switch.locked>") + 1
    ] == ("\t</cim:Breaker>")


def test_a_deleted_subject_loses_its_whole_block(tmp_path):
    text = read(TP_FILE)
    node = URIRef(NODE_2)
    removed = {
        (node, RDF_TYPE, cim("ConnectivityNode")),
        (
            node,
            cim("ConnectivityNode.TopologicalNode"),
            URIRef("urn:uuid:5a000000-0000-4000-8000-000000000001"),
        ),
    }

    patched = apply(text, removed=removed)

    assert line_diff(text, patched) == [
        '-\t<cim:ConnectivityNode rdf:about="#_3a000000-0000-4000-8000-000000000002">',
        (
            "-\t\t<cim:ConnectivityNode.TopologicalNode"
            ' rdf:resource="#_5a000000-0000-4000-8000-000000000001"/>'
        ),
        "-\t</cim:ConnectivityNode>",
    ]
    assert "\n\n\n" not in patched


def test_deleting_a_block_leaves_no_double_blank_line():
    text = read(SSH_FILE)
    line = URIRef(LINE)

    patched = apply(
        text,
        removed={
            (line, RDF_TYPE, cim("Equipment")),
            (line, cim("Equipment.inService"), Literal("true")),
        },
    )

    assert "\n\n\n" not in patched
    assert len(line_diff(text, patched)) == 4


def test_a_new_subject_is_written_before_the_root_closes(tmp_path):
    text = read(EQ_FILE)
    node = URIRef("urn:uuid:3a000000-0000-4000-8000-000000000003")
    added = {
        (node, RDF_TYPE, cim("ConnectivityNode")),
        (node, cim("IdentifiedObject.name"), Literal("CN-3")),
        (
            node,
            cim("IdentifiedObject.mRID"),
            Literal("3a000000-0000-4000-8000-000000000003"),
        ),
    }

    patched = apply(text, added=added)

    assert line_diff(text, patched) == [
        '+\t<cim:ConnectivityNode rdf:ID="_3a000000-0000-4000-8000-000000000003">',
        (
            "+\t\t<cim:IdentifiedObject.mRID>3a000000-0000-4000-8000-000000000003"
            "</cim:IdentifiedObject.mRID>"
        ),
        "+\t\t<cim:IdentifiedObject.name>CN-3</cim:IdentifiedObject.name>",
        "+\t</cim:ConnectivityNode>",
    ]
    assert patched.endswith("\t</cim:ConnectivityNode>\n</rdf:RDF>\n")
    assert added <= statements(patched, tmp_path)


def test_a_new_subject_follows_the_identifier_form_of_its_type():
    # TP writes TopologicalNode with rdf:ID but everything else with rdf:about.
    text = read(TP_FILE)
    node = URIRef("urn:uuid:5a000000-0000-4000-8000-000000000002")
    terminal = URIRef("urn:uuid:2a000000-0000-4000-8000-000000000003")
    added = {
        (node, RDF_TYPE, cim("TopologicalNode")),
        (terminal, RDF_TYPE, cim("Terminal")),
        (terminal, cim("Terminal.TopologicalNode"), node),
    }

    patched = apply(text, added=added)

    diff = line_diff(text, patched)
    assert (
        '+\t<cim:TopologicalNode rdf:ID="_5a000000-0000-4000-8000-000000000002">'
        in diff
    )
    assert (
        '+\t<cim:Terminal rdf:about="#_2a000000-0000-4000-8000-000000000003">' in diff
    )


def test_a_type_the_file_has_never_used_follows_the_file_majority():
    text = read(SSH_FILE)
    machine = URIRef("urn:uuid:7a000000-0000-4000-8000-000000000001")

    patched = apply(
        text,
        added={
            (machine, RDF_TYPE, cim("SynchronousMachine")),
            (machine, cim("Equipment.inService"), Literal("true")),
        },
    )

    assert (
        '+\t<cim:SynchronousMachine rdf:about="#_7a000000-0000-4000-8000-000000000001">'
        in (line_diff(text, patched))
    )


def test_a_new_namespace_is_declared_in_the_file_style(tmp_path):
    text = read(SSH_FILE)
    extension = URIRef(f"{EU}Equipment.note")
    noted = (URIRef(BREAKER), extension, Literal("hi"))

    patched = apply(text, added={noted}, prefixes={EU: "eu"})

    assert line_diff(text, patched) == [
        f'+\t\txmlns:eu="{EU}"',
        "+\t\t<eu:Equipment.note>hi</eu:Equipment.note>",
    ]
    assert noted in statements(patched, tmp_path)


def test_line_endings_and_trailing_newline_are_kept(tmp_path):
    source = crlf_variant(SSH_FILE, tmp_path / "SSH.xml")
    text = read(source)
    open_ = cim("Switch.open")

    patched = apply(
        text,
        removed={(URIRef(BREAKER), open_, Literal("false"))},
        added={
            (URIRef(BREAKER), open_, Literal("true")),
            (URIRef(TERMINAL_2), cim("ACDCTerminal.sequenceNumber"), Literal("2")),
        },
    )

    assert "\n" not in patched.replace("\r\n", "")
    assert patched.endswith("</rdf:RDF>\r\n")
    assert len(line_diff(text, patched)) == 3


# ======================================================
# The header
# ======================================================


def test_a_bumped_header_changes_only_header_lines():
    text = read(SSH_FILE)
    scanned = scan(text)
    old = URIRef("urn:uuid:0a000000-0000-4000-8000-000000000002")
    new = URIRef("urn:uuid:0f000000-0000-4000-8000-000000000002")
    header = Graph()
    for s, p, o in scanned.triples():
        if s == old:
            header.add((new, p, o))
    header.set((new, md("Model.created"), Literal("2026-09-28T12:30:00Z")))
    header.set((new, md("Model.version"), Literal("2")))
    header.add((new, md("Model.Supersedes"), old))
    header.set(
        (
            new,
            md("Model.DependentOn"),
            URIRef("urn:uuid:0f000000-0000-4000-8000-000000000001"),
        )
    )

    patched = apply(text, header=header)

    assert line_diff(text, patched) == [
        f'-\t<md:FullModel rdf:about="{old}">',
        "-\t\t<md:Model.created>2025-02-14T12:00:00Z</md:Model.created>",
        f'+\t<md:FullModel rdf:about="{new}">',
        "+\t\t<md:Model.created>2026-09-28T12:30:00Z</md:Model.created>",
        '-\t\t<md:Model.DependentOn rdf:resource="urn:uuid:0a000000-0000-4000-8000-000000000001"/>',
        '+\t\t<md:Model.DependentOn rdf:resource="urn:uuid:0f000000-0000-4000-8000-000000000001"/>',
        "-\t\t<md:Model.version>1</md:Model.version>",
        "+\t\t<md:Model.version>2</md:Model.version>",
        f'+\t\t<md:Model.Supersedes rdf:resource="{old}"/>',
    ]


def test_an_unchanged_header_is_left_alone():
    text = read(EQ_FILE)
    scanned = scan(text)
    header = Graph()
    for triple in scanned.triples().triples((URIRef(EQ_HEADER), None, None)):
        header.add(triple)

    assert apply(text, header=header) == text


# ======================================================
# Edge cases
# ======================================================

ONE_LINE_ROOT = (
    '<?xml version="1.0" encoding="UTF-8"?>\n'
    f'<rdf:RDF xmlns:cim="{CIM}" xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#">\n'
    "</rdf:RDF>\n"
)


def test_a_retyped_subject_keeps_its_block_under_a_new_tag():
    text = read(SSH_FILE)
    line = URIRef(LINE)

    patched = apply(
        text,
        removed={(line, RDF_TYPE, cim("Equipment"))},
        added={(line, RDF_TYPE, cim("ConductingEquipment"))},
    )

    assert line_diff(text, patched) == [
        '-\t<cim:Equipment rdf:about="#_1a000000-0000-4000-8000-000000000001">',
        '+\t<cim:ConductingEquipment rdf:about="#_1a000000-0000-4000-8000-000000000001">',
        "-\t</cim:Equipment>",
        "+\t</cim:ConductingEquipment>",
    ]


def test_a_prefix_is_declared_on_a_one_line_root_tag():
    node = URIRef("urn:uuid:3a000000-0000-4000-8000-000000000001")

    patched = apply(
        ONE_LINE_ROOT,
        added={
            (node, RDF_TYPE, cim("ConnectivityNode")),
            (node, URIRef(f"{EU}IdentifiedObject.note"), Literal("x")),
        },
    )

    assert patched.splitlines()[1].endswith(f' xmlns:ns1="{EU}">')


def test_an_empty_file_asks_kgraphpy_which_identifier_form_to_use():
    node = URIRef("urn:uuid:3a000000-0000-4000-8000-000000000001")
    asked = []

    def rule(rdf_type):
        asked.append(rdf_type)
        return "ID"

    patched = apply(
        ONE_LINE_ROOT,
        added={(node, RDF_TYPE, cim("ConnectivityNode"))},
        default_id_attr=rule,
    )

    assert asked == [cim("ConnectivityNode")]
    assert 'rdf:ID="_3a000000-0000-4000-8000-000000000001"' in patched


def test_adjacent_deleted_blocks_leave_no_double_blank_line():
    text = read(SSH_FILE)
    removed = set()
    for terminal in ("1", "2"):
        subject = URIRef(f"urn:uuid:2a000000-0000-4000-8000-00000000000{terminal}")
        removed |= {
            (subject, RDF_TYPE, cim("Terminal")),
            (subject, cim("ACDCTerminal.connected"), Literal("true")),
        }

    patched = apply(text, removed=removed)

    assert "\n\n\n" not in patched
    assert len(line_diff(text, patched)) == 7


@pytest.mark.parametrize(
    ("removed", "added", "reason"),
    [
        ({(URIRef(LINE), RDF_TYPE, cim("Breaker"))}, set(), "not typed"),
        (
            {(URIRef(LINE), cim("ACLineSegment.r"), Literal("9"))},
            set(),
            "does not state",
        ),
        (
            {(URIRef(LINE), RDF_TYPE, cim("ACLineSegment"))},
            set(),
            "loses its type",
        ),
        (set(), {(URIRef(LINE), RDF_TYPE, cim("Equipment"))}, "typed twice"),
        (
            set(),
            {
                (
                    URIRef("urn:uuid:9a000000-0000-4000-8000-000000000001"),
                    cim("IdentifiedObject.name"),
                    Literal("x"),
                )
            },
            "0 types",
        ),
    ],
    ids=[
        "wrong type",
        "absent value",
        "type without its statements",
        "second type",
        "untyped new subject",
    ],
)
def test_the_patcher_refuses_an_edit_it_cannot_express(removed, added, reason):
    with pytest.raises(Unpatchable, match=reason):
        apply(read(EQ_FILE), removed=removed, added=added)


def test_a_header_can_only_be_patched_into_a_file_that_has_one():
    header = Graph()
    header.add((URIRef(EQ_HEADER), md("Model.version"), Literal("2")))

    with pytest.raises(Unpatchable, match="no model header"):
        apply(ONE_LINE_ROOT, header=header)


def test_a_header_describes_one_model():
    header = Graph()
    header.add((URIRef(EQ_HEADER), md("Model.version"), Literal("2")))
    header.add((URIRef(SSH_FILE.as_uri()), md("Model.version"), Literal("2")))

    with pytest.raises(Unpatchable, match="exactly one model"):
        apply(read(EQ_FILE), header=header)
