"""Single CIM/XML lines, rendered by kgraphpy's own serializer.

The line patcher writes only the lines an edit touches, and has kgraphpy render
each one so they read exactly like the lines kgraphpy writes. The renderer
reaches into serializer internals to do that, so these tests pin the output: a
kgraphpy upgrade that changes it fails here first.
"""

import pytest
from rdflib import Literal, URIRef

pytest.importorskip("kgraphpy", reason="the renderer is kgraphpy's serializer")

from lazycim.backends._kgraphpy_render import LineRenderer

CIM = "http://iec.ch/TC57/CIM100#"
RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
NAMESPACES = {"cim": CIM, "rdf": RDF}
LINE = URIRef("urn:uuid:1a000000-0000-4000-8000-000000000001")


def cim(name: str) -> URIRef:
    return URIRef(f"{CIM}{name}")


def test_a_literal_property_is_one_element():
    renderer = LineRenderer(NAMESPACES, "underscore")

    line = renderer.property(cim("ACLineSegment.r"), Literal("0.123"))

    assert line == "<cim:ACLineSegment.r>0.123</cim:ACLineSegment.r>"


def test_a_literal_is_escaped():
    renderer = LineRenderer(NAMESPACES, "underscore")

    line = renderer.property(cim("IdentifiedObject.name"), Literal("A < B & C"))

    assert (
        line
        == "<cim:IdentifiedObject.name>A &lt; B &amp; C</cim:IdentifiedObject.name>"
    )


@pytest.mark.parametrize(
    ("qualifier", "reference"),
    [
        ("underscore", "#_1a000000-0000-4000-8000-000000000001"),
        ("urn", "urn:uuid:1a000000-0000-4000-8000-000000000001"),
    ],
)
def test_a_reference_takes_the_file_identifier_style(qualifier, reference):
    renderer = LineRenderer(NAMESPACES, qualifier)

    line = renderer.property(cim("Terminal.ConductingEquipment"), LINE)

    assert line == f'<cim:Terminal.ConductingEquipment rdf:resource="{reference}"/>'


def test_a_reference_that_is_no_identifier_is_written_whole():
    renderer = LineRenderer(NAMESPACES, "underscore")
    kind = URIRef(f"{CIM}LimitKind.highVoltage")

    line = renderer.property(cim("OperationalLimitType.kind"), kind)

    assert line == f'<cim:OperationalLimitType.kind rdf:resource="{kind}"/>'


@pytest.mark.parametrize(
    ("qualifier", "id_attr", "opening"),
    [
        ("underscore", "ID", 'rdf:ID="_1a000000-0000-4000-8000-000000000001"'),
        ("underscore", "about", 'rdf:about="#_1a000000-0000-4000-8000-000000000001"'),
        ("urn", "about", 'rdf:about="urn:uuid:1a000000-0000-4000-8000-000000000001"'),
    ],
)
def test_a_subject_opens_and_closes_with_its_type(qualifier, id_attr, opening):
    renderer = LineRenderer(NAMESPACES, qualifier)

    assert renderer.open_tag(cim("ACLineSegment"), LINE, id_attr) == (
        f"<cim:ACLineSegment {opening}>"
    )
    assert renderer.close_tag(cim("ACLineSegment")) == "</cim:ACLineSegment>"


def test_a_urn_style_file_never_uses_rdf_id():
    renderer = LineRenderer(NAMESPACES, "urn")

    opening = renderer.open_tag(cim("ACLineSegment"), LINE, "ID")

    assert opening == (
        '<cim:ACLineSegment rdf:about="urn:uuid:1a000000-0000-4000-8000-000000000001">'
    )


def test_a_namespace_the_file_does_not_declare_is_reported():
    renderer = LineRenderer(NAMESPACES, "underscore")
    extension = URIRef("http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#Thing.x")

    missing = renderer.missing_namespaces([cim("ACLineSegment.r"), extension])

    assert missing == {"http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#"}


def test_the_longest_matching_namespace_names_a_term():
    # A namespace that prefixes another must not capture the other's terms.
    renderer = LineRenderer(
        {"ext": "http://example.org/", "sub": "http://example.org/sub#", "rdf": RDF},
        "underscore",
    )

    line = renderer.close_tag(URIRef("http://example.org/sub#Thing"))

    assert line == "</sub:Thing>"


def test_a_namespace_ends_at_the_last_hash_or_slash():
    from lazycim.backends._kgraphpy_render import namespace_of

    assert namespace_of("http://x.org/a#b#c") == "http://x.org/a#b#"
    assert namespace_of("http://x.org/a/b/Thing") == "http://x.org/a/b/"
    assert namespace_of("http://x.org/a#Thing/more") == "http://x.org/a#Thing/"
    assert namespace_of("http://x.org/a/b#Thing") == "http://x.org/a/b#"
