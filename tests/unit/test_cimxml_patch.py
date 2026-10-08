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


# ======================================================
# Small documents, laid out the way each test needs
# ======================================================

RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
ROOT = f'<rdf:RDF xmlns:cim="{CIM}" xmlns:md="{MD}" xmlns:rdf="{RDF_NS}">'
NAME = cim("IdentifiedObject.name")
DESCRIPTION = cim("IdentifiedObject.description")


def node(n: int) -> URIRef:
    return URIRef(f"urn:uuid:3a000000-0000-4000-8000-00000000000{n}")


def identifier(n: int) -> str:
    return f"_3a000000-0000-4000-8000-00000000000{n}"


def block(
    n: int,
    cls: str = "ConnectivityNode",
    props: tuple[tuple[str, str], ...] = (),
    *,
    indent: str = "\t",
    inner: str = "\t\t",
    attr: str = "ID",
) -> str:
    lines = [f'{indent}<cim:{cls} rdf:{attr}="{identifier(n)}">']
    lines += [f"{inner}<cim:{name}>{value}</cim:{name}>" for name, value in props]
    lines.append(f"{indent}</cim:{cls}>")
    return "\n".join(lines)


def document(*parts: str, root: str = ROOT) -> str:
    body = "\n".join(parts)
    return f'<?xml version="1.0" encoding="UTF-8"?>\n{root}\n{body}\n</rdf:RDF>\n'


def typed(n: int, cls: str = "ConnectivityNode"):
    return (node(n), RDF_TYPE, cim(cls))


def named(n: int, value: str, predicate: URIRef = NAME):
    return (node(n), predicate, Literal(value))


def lines_of(text: str) -> list[str]:
    return text.splitlines()


# ======================================================
# What the patcher refuses, word for word
# ======================================================


def refused(text: str, **edit) -> str:
    with pytest.raises(Unpatchable) as raised:
        apply(text, **edit)
    return str(raised.value)


def test_two_blocks_for_one_subject_are_refused():
    text = document(block(1, props=(("IdentifiedObject.name", "a"),)), block(1))

    assert refused(text) == f"{node(1)} is described by two blocks"


def test_a_removed_type_the_block_does_not_have_is_refused():
    text = document(block(1))

    message = refused(text, removed={typed(1, "Terminal")})

    assert message == f"{node(1)} is not typed {cim('Terminal')} in this file"


def test_a_header_that_is_not_in_the_file_is_refused_in_so_many_words():
    header = Graph()
    header.add((URIRef(EQ_HEADER), md("Model.version"), Literal("2")))

    assert refused(document(block(1)), header=header) == (
        "the file has no model header to patch"
    )


def test_a_header_of_two_models_is_refused_in_so_many_words():
    text = document(
        '\t<md:FullModel rdf:about="urn:uuid:0a000000-0000-4000-8000-000000000001">',
        "\t</md:FullModel>",
    )
    header = Graph()
    header.add((URIRef(EQ_HEADER), md("Model.version"), Literal("2")))
    header.add((node(1), md("Model.version"), Literal("2")))

    assert refused(text, header=header) == "a header must describe exactly one model"


def test_a_block_losing_its_type_but_not_its_statements_is_refused():
    text = document(block(1, props=(("IdentifiedObject.name", "a"),)))

    message = refused(
        text,
        removed={typed(1), named(1, "a")},
        added={typed(1, "Terminal"), typed(1, "ACLineSegment")},
    )

    assert message == (
        f"{node(1)} loses its type {cim('ConnectivityNode')} but not its statements"
    )


def test_a_block_losing_its_type_while_gaining_a_statement_is_refused():
    text = document(block(1, props=(("IdentifiedObject.name", "a"),)))

    message = refused(
        text,
        removed={typed(1), named(1, "a")},
        added={named(1, "fresh", DESCRIPTION)},
    )

    assert "loses its type" in message


# ======================================================
# Which line takes which value
# ======================================================


def test_several_edited_values_replace_their_lines_in_line_order():
    text = document(
        block(
            1,
            props=(
                ("IdentifiedObject.name", "b"),
                ("IdentifiedObject.name", "a"),
            ),
        )
    )

    patched = apply(
        text,
        removed={named(1, "a"), named(1, "b")},
        added={named(1, "x"), named(1, "y")},
    )

    assert lines_of(patched)[3:5] == [
        "\t\t<cim:IdentifiedObject.name>x</cim:IdentifiedObject.name>",
        "\t\t<cim:IdentifiedObject.name>y</cim:IdentifiedObject.name>",
    ]


def test_a_line_keeps_no_trailing_spaces_when_rewritten():
    text = document(block(1, props=(("IdentifiedObject.name", "old"),))).replace(
        "</cim:IdentifiedObject.name>", "</cim:IdentifiedObject.name>   "
    )

    patched = apply(text, removed={named(1, "old")}, added={named(1, "new")})

    assert lines_of(patched)[3] == (
        "\t\t<cim:IdentifiedObject.name>new</cim:IdentifiedObject.name>"
    )


def test_a_retyped_block_keeps_its_rdf_id():
    text = read(EQ_FILE)
    line = URIRef(LINE)

    patched = apply(
        text,
        removed={(line, RDF_TYPE, cim("ACLineSegment"))},
        added={(line, RDF_TYPE, cim("Conductor"))},
    )

    assert '<cim:Conductor rdf:ID="_1a000000-0000-4000-8000-000000000001">' in patched


# ======================================================
# Where new statements and subjects go
# ======================================================


def test_added_statements_follow_their_predicate_not_their_value():
    text = document(block(1, props=(("IdentifiedObject.name", "keep"),)))

    patched = apply(
        text,
        added={named(1, "aaa"), named(1, "zzz", DESCRIPTION)},
    )

    assert lines_of(patched)[4:6] == [
        "\t\t<cim:IdentifiedObject.description>zzz</cim:IdentifiedObject.description>",
        "\t\t<cim:IdentifiedObject.name>aaa</cim:IdentifiedObject.name>",
    ]


def test_new_subjects_are_written_by_type_then_identifier_in_the_default_layout():
    text = document()

    patched = apply(
        text,
        added={
            typed(1, "Terminal"),
            typed(9),
            typed(3),
            typed(7),
            typed(2),
            typed(8),
            typed(5),
            named(2, "N"),
        },
    )

    assert lines_of(patched)[3:-1] == [
        f'	<cim:ConnectivityNode rdf:about="#{identifier(2)}">',
        "		<cim:IdentifiedObject.name>N</cim:IdentifiedObject.name>",
        "	</cim:ConnectivityNode>",
        *[
            line
            for n in (3, 5, 7, 8, 9)
            for line in (
                f'	<cim:ConnectivityNode rdf:about="#{identifier(n)}">',
                "	</cim:ConnectivityNode>",
            )
        ],
        f'	<cim:Terminal rdf:about="#{identifier(1)}">',
        "	</cim:Terminal>",
    ]


def test_several_retyped_blocks_are_all_retyped():
    text = document(block(1), block(2), block(3))

    patched = apply(
        text,
        removed={typed(1), typed(2), typed(3)},
        added={typed(1, "Terminal"), typed(2, "Breaker"), typed(3, "Switch")},
    )

    assert patched == document(
        block(1, "Terminal"), block(2, "Breaker"), block(3, "Switch")
    )


def test_new_lines_follow_the_layout_most_of_the_file_uses():
    text = document(
        block(1, indent="  "),
        block(2, indent="  ", inner="      ", props=(("IdentifiedObject.name", "b"),)),
        block(3, indent="  ", inner="    ", props=(("IdentifiedObject.name", "c"),)),
        block(4, indent="  ", inner="    ", props=(("IdentifiedObject.name", "d"),)),
    )

    patched = apply(
        text,
        added={
            named(1, "empty block", DESCRIPTION),
            named(2, "own indent", DESCRIPTION),
            typed(5),
            named(5, "new", DESCRIPTION),
        },
    )

    out = lines_of(patched)
    assert "    <cim:IdentifiedObject.description>empty block" in out[3]
    assert "      <cim:IdentifiedObject.description>own indent" in out[7]
    assert out[-4] == f'  <cim:ConnectivityNode rdf:ID="{identifier(5)}">'
    assert out[-3] == (
        "    <cim:IdentifiedObject.description>new</cim:IdentifiedObject.description>"
    )
    assert out[-2] == "  </cim:ConnectivityNode>"


def test_a_new_block_follows_the_identifier_form_the_file_leans_to():
    about = document(block(1, "Terminal", attr="about"), block(2, "Breaker", attr="ID"))

    # One of each: a tie goes to rdf:about.
    tied = apply(about, added={typed(3, "Switch")})
    assert f'<cim:Switch rdf:about="#{identifier(3)}">' in tied

    # Two rdf:about blocks outvote one rdf:ID.
    leaning = document(
        block(1, "Terminal", attr="about"),
        block(2, "Breaker", attr="about"),
        block(4, "ACLineSegment", attr="ID"),
    )
    assert f'<cim:Switch rdf:about="#{identifier(3)}">' in apply(
        leaning, added={typed(3, "Switch")}
    )


def test_an_empty_file_with_no_rule_uses_rdf_about():
    patched = apply(document(), added={typed(1)})

    assert f'rdf:about="#{identifier(1)}"' in patched


# ======================================================
# Declaring a namespace
# ======================================================

NEW_A = "http://example.org/a#"
NEW_B = "http://example.org/b#"


def noted(n: int, namespace: str):
    return (node(n), URIRef(f"{namespace}note"), Literal("x"))


def test_several_new_prefixes_share_the_root_tag():
    text = document(block(1), root=ROOT)

    patched = apply(text, added={noted(1, NEW_A), noted(1, NEW_B)})

    assert lines_of(patched)[1] == (
        f'<rdf:RDF xmlns:cim="{CIM}" xmlns:md="{MD}" xmlns:rdf="{RDF_NS}" '
        f'xmlns:ns1="{NEW_A}" xmlns:ns2="{NEW_B}">'
    )


def test_a_prefix_follows_the_last_declaration_before_the_closing_bracket():
    root = f'<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="http://example.org/a>b#"   >'

    patched = apply(document(block(1), root=root), added={noted(1, NEW_A)})

    assert lines_of(patched)[1] == (
        f'<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="http://example.org/a>b#" '
        f'xmlns:ns1="{NEW_A}">'
    )


def test_a_prefix_on_the_opening_line_of_a_multi_line_tag_goes_on_a_new_line():
    text = (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f'  <rdf:RDF xmlns:rdf="{RDF_NS}"\n'
        "  >\n"
        f'\t<cim:Terminal rdf:ID="{identifier(1)}">\n'
        "\t</cim:Terminal>\n"
        "</rdf:RDF>\n"
    )
    added = {
        (node(1), URIRef(f"{NEW_A}note"), Literal("x")),
    }
    # cim is not declared, so the existing block needs it as well.
    text = text.replace(f'{RDF_NS}"', f'{RDF_NS}" xmlns:cim="{CIM}"')

    patched = apply(text, added=added)

    assert lines_of(patched)[2] == f'\t\txmlns:ns1="{NEW_A}"'
    assert lines_of(patched)[3] == "  >"


def test_a_root_tag_with_no_declaration_cannot_take_a_prefix():
    text = '<?xml version="1.0" encoding="UTF-8"?>\n<rdf:RDF>\n</rdf:RDF>\n'

    with pytest.raises(Unpatchable) as raised:
        apply(text, added={typed(1)})

    assert str(raised.value) == "the root element declares no namespace to follow"


def test_a_new_prefix_skips_the_numbers_already_taken():
    root = f'<rdf:RDF xmlns:cim="{CIM}" xmlns:rdf="{RDF_NS}" xmlns:ns1="{NEW_B}">'

    patched = apply(document(block(1), root=root), added={noted(1, NEW_A)})

    assert f'xmlns:ns2="{NEW_A}"' in lines_of(patched)[1]


# ======================================================
# The header decides which prefixes the file needs
# ======================================================


def header_document() -> str:
    return (
        '<?xml version="1.0" encoding="UTF-8"?>\n'
        f"{ROOT}\n"
        '\t<md:FullModel rdf:about="urn:uuid:0a000000-0000-4000-8000-000000000001">\n'
        "\t\t<md:Model.version>1</md:Model.version>\n"
        "\t</md:FullModel>\n"
        f"{block(1)}\n"
        "</rdf:RDF>\n"
    )


def a_header(*extra) -> Graph:
    header = Graph()
    subject = URIRef("urn:uuid:0a000000-0000-4000-8000-000000000001")
    header.add((subject, RDF_TYPE, URIRef(f"{MD}FullModel")))
    header.add((subject, md("Model.version"), Literal("1")))
    for predicate, obj in extra:
        header.add((subject, predicate, obj))
    return header


def test_a_namespace_only_the_header_needs_is_declared():
    header = a_header((URIRef(f"{NEW_A}note"), Literal("x")))

    patched = apply(header_document(), header=header)

    assert f'xmlns:ns1="{NEW_A}"' in lines_of(patched)[1]
    assert "<ns1:note>x</ns1:note>" in patched


def test_a_namespace_the_header_type_needs_is_declared():
    header = Graph()
    subject = URIRef("urn:uuid:0a000000-0000-4000-8000-000000000001")
    header.add((subject, RDF_TYPE, URIRef(f"{NEW_A}Model")))
    header.add((subject, md("Model.version"), Literal("1")))

    patched = apply(header_document(), header=header)

    assert f'xmlns:ns1="{NEW_A}"' in lines_of(patched)[1]
    assert "<ns1:Model " in patched


def test_the_body_and_the_header_each_declare_what_they_need():
    header = a_header((URIRef(f"{NEW_A}note"), Literal("x")))

    patched = apply(header_document(), header=header, added={noted(1, NEW_B)})

    root = lines_of(patched)[1]
    assert f'xmlns:ns1="{NEW_A}"' in root
    assert f'xmlns:ns2="{NEW_B}"' in root


# ======================================================
# Blank lines around a deleted block
# ======================================================


def test_deleting_adjacent_blocks_leaves_one_blank_line():
    props = (("IdentifiedObject.name", "x"),)
    text = document(
        block(1, props=props),
        "",
        block(2, props=props),
        block(3, props=props),
        "",
        block(4, props=props),
    )

    patched = apply(
        text,
        removed={typed(2), named(2, "x"), typed(3), named(3, "x")},
    )

    assert patched == document(
        block(1, props=props),
        "",
        block(4, props=props),
    )
