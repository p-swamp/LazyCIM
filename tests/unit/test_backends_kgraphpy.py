"""Unit tests for the KGraphPy-backed backend.

This is the backend LazyCIM actually ships for file-based models, so it is
exercised directly rather than through the test suite's own store.
"""

import hashlib
import uuid

import pytest
from loguru import logger
from rdflib import BNode, Graph, Literal, URIRef
from rdflib.compare import isomorphic

from lazycim.config import MissingSettingError

kgraphpy = pytest.importorskip(
    "kgraphpy", reason="KGraphPyBackend requires the 'kgraphpy' extra"
)

from kgraphpy.utilities import load_cimxml_graph

from lazycim.backends import kgraphpy as kgraphpy_module
from lazycim.backends.kgraphpy import KGraphPyBackend, _qualifier

from ..fixtures.cgmes_mini import (
    EQ_FILE,
    EQ_HEADER,
    EQ_PROFILE,
    INSTANCE_FILES,
    MD,
    SSH_FILE,
    SSH_HEADER,
    SSH_PROFILE,
    TP_HEADER,
    TP_PROFILE,
    VOCABULARY_FILES,
    copy_mini,
    mini_backend,
    urn_variant,
)

HEADERS = (EQ_HEADER, SSH_HEADER, TP_HEADER)
PROFILES = (EQ_PROFILE, SSH_PROFILE, TP_PROFILE)

CIM = "http://iec.ch/TC57/CIM100#"
RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"


@pytest.fixture
def ontology_file(tmp_path):
    """An RDFS profile declaring one class."""
    # A suffix rdflib would read as Turtle: the ontology is always RDF/XML.
    path = tmp_path / "Equipment-RDFS.txt"
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#">
    <rdfs:Class rdf:about="{CIM}ACLineSegment">
        <rdfs:subClassOf rdf:resource="{CIM}Conductor"/>
    </rdfs:Class>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    return path


SUBCLASS = (
    URIRef(f"{CIM}ACLineSegment"),
    URIRef("http://www.w3.org/2000/01/rdf-schema#subClassOf"),
    URIRef(f"{CIM}Conductor"),
)


@pytest.fixture
def cimxml_file(tmp_path):
    """One small CIM/XML profile file on disk."""
    path = tmp_path / "grid_EQ.xml"
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="{CIM}">
    <cim:ACLineSegment rdf:ID="_line1">
        <cim:IdentifiedObject.mRID>LINE-1</cim:IdentifiedObject.mRID>
        <cim:IdentifiedObject.name>Line one</cim:IdentifiedObject.name>
    </cim:ACLineSegment>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    return path


# ======================================================
# Construction
# ======================================================


def test_empty_backend_has_an_empty_graph():
    backend = KGraphPyBackend()

    assert backend.name == "CIM"
    assert len(backend.graph) == 0


def test_files_none_is_treated_as_no_files():
    assert len(KGraphPyBackend("CIM", files=None).graph) == 0


def test_loading_a_cimxml_file_populates_the_graph(cimxml_file):
    backend = KGraphPyBackend("grid", files=[str(cimxml_file)])

    assert backend.name == "grid"
    assert len(backend.graph) > 0

    names = list(backend.graph.objects(None, URIRef(f"{CIM}IdentifiedObject.name")))
    assert [str(name) for name in names] == ["Line one"]


def test_loading_merges_namespace_bindings(cimxml_file):
    backend = KGraphPyBackend("grid", files=[str(cimxml_file)])

    bound = {
        prefix: str(uri) for prefix, uri in backend.graph.namespace_manager.namespaces()
    }
    assert bound["cim"] == CIM


def test_ontology_files_are_loaded_alongside_the_instances(ontology_file, cimxml_file):
    backend = KGraphPyBackend(
        "grid", files=[str(cimxml_file)], ontology=[str(ontology_file)]
    )

    assert SUBCLASS in backend.graph
    assert (None, URIRef(f"{CIM}IdentifiedObject.name"), None) in backend.graph


# ======================================================
# Sources
#
# The merged graph forgets which file a statement came from; profile export
# needs exactly that, so the backend keeps a per-file view alongside it.
# ======================================================


def _without_header(graph, header_subject):
    body = Graph()
    for triple in graph:
        if triple[0] != URIRef(header_subject):
            body.add(triple)
    return body


def test_each_instance_file_becomes_a_source():
    backend = mini_backend()

    instances = [source for source in backend.sources if source.kind == "instance"]

    assert [source.path for source in instances] == list(INSTANCE_FILES)
    for source, header in zip(instances, HEADERS, strict=True):
        alone = _without_header(load_cimxml_graph(source.path), header)
        assert isomorphic(source.triples, alone), source.path.name


def test_an_instance_source_keeps_its_header_apart():
    backend = mini_backend()

    instances = [source for source in backend.sources if source.kind == "instance"]

    for source, header, profile in zip(instances, HEADERS, PROFILES, strict=True):
        assert source.header_subject == URIRef(header)
        assert set(source.header.subjects()) == {URIRef(header)}
        assert (URIRef(header), URIRef(f"{MD}Model.version"), Literal("1")) in (
            source.header
        )
        assert source.profiles == frozenset({profile})


def test_each_ontology_file_becomes_a_vocabulary_source():
    backend = mini_backend()

    vocabularies = [s for s in backend.sources if s.kind == "vocabulary"]

    assert [source.path for source in vocabularies] == list(VOCABULARY_FILES)
    assert [source.keyword for source in vocabularies] == ["EQ", "SSH", "TP"]
    assert [source.profiles for source in vocabularies] == [
        frozenset({profile}) for profile in PROFILES
    ]
    for source in vocabularies:
        alone = Graph().parse(source.path, format="xml")
        assert isomorphic(source.triples, alone), source.path.name


def test_the_merged_graph_still_holds_the_ontology():
    backend = mini_backend()

    declared = URIRef(f"{CIM}Equipment.inService")

    assert (declared, None, None) in backend.graph


def test_a_source_remembers_the_identifier_style_of_its_file(tmp_path):
    # kgraphpy rewrites every identifier to urn:uuid on parse, so the style a
    # file was written in survives only if it is read off the text.
    urn_file = urn_variant(EQ_FILE, tmp_path / "mini_urn_EQ.xml")

    backend = mini_backend(files=[EQ_FILE, SSH_FILE, urn_file])

    styles = {s.path.name: s.qualifier for s in backend.sources if s.kind == "instance"}
    assert styles == {
        "mini_EQ.xml": "underscore",
        "mini_SSH.xml": "underscore",
        "mini_urn_EQ.xml": "urn",
    }


def test_a_source_records_the_hash_of_what_was_read():
    backend = mini_backend()

    for source in backend.sources:
        expected = hashlib.sha256(source.path.read_bytes()).hexdigest()
        assert source.sha256 == expected, source.path.name


def test_keeping_sources_leaves_the_merged_graph_as_it_was():
    backend = mini_backend()

    merged = Graph()
    for path in VOCABULARY_FILES:
        merged.parse(path, format="xml")
    for path in INSTANCE_FILES:
        merged += load_cimxml_graph(path)

    assert isomorphic(backend.graph, merged)


def test_a_uuid_in_the_file_path_does_not_merge_subjects(tmp_path):
    # kgraphpy keeps the first UUID it finds in a resolved identifier, and a
    # path-relative rdf:ID resolves to the file's path: a directory named by a
    # UUID used to turn every subject of the file into that one directory.
    plain = copy_mini(tmp_path / "plain")
    named = copy_mini(tmp_path / str(uuid.uuid4()))

    expected = mini_backend(files=plain[0], ontology=plain[1])
    loaded = mini_backend(files=named[0], ontology=named[1])

    assert isomorphic(loaded.graph, expected.graph)
    for source, reference in zip(loaded.sources, expected.sources, strict=True):
        assert isomorphic(source.triples, reference.triples), source.path.name


def test_a_file_that_does_not_parse_is_skipped(tmp_path):
    broken = tmp_path / "broken_EQ.xml"
    broken.write_text("<rdf:RDF this is not xml", encoding="utf-8")

    backend = mini_backend(files=[broken, SSH_FILE], ontology=[])

    assert [source.path.name for source in backend.sources] == ["mini_SSH.xml"]


def _subjects(*identifiers):
    return "".join(f'<cim:Terminal rdf:about="{i}"/>\n' for i in identifiers)


HEADER_SUBJECT = "urn:uuid:0a000000-0000-4000-8000-000000000000"


@pytest.mark.parametrize(
    ("identifiers", "expected"),
    [
        ((), "underscore"),
        ((HEADER_SUBJECT,), "underscore"),
        (("urn:uuid:1",), "urn"),
        (("_a",), "underscore"),
        (("urn:uuid:1", "urn:uuid:2", "_a"), "urn"),
        (("urn:uuid:1", "_a"), "underscore"),
        (("urn:uuid:1", "urn:uuid:2", "_a", "_b", "_c"), "underscore"),
        (("urn:uuid:1", "urn:uuid:2", "#_a", "#_b", "#_c"), "underscore"),
        (("urn:uuid:1", "urn:uuid:2", "#_a"), "urn"),
        (("urn:uuid:1", "urn:uuid:2", "_a", "other"), "urn"),
    ],
)
def test_the_identifier_style_is_the_majority_outside_the_header(identifiers, expected):
    text = _subjects(HEADER_SUBJECT, *identifiers)

    assert _qualifier(text, URIRef(HEADER_SUBJECT)) == expected


def test_a_header_with_no_objects_leaves_the_default_identifier_style(tmp_path):
    path = tmp_path / "header_only_EQ.xml"
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:md="{MD}">
    <md:FullModel rdf:about="{HEADER_SUBJECT}">
        <md:Model.profile>{EQ_PROFILE}</md:Model.profile>
    </md:FullModel>
</rdf:RDF>
""",
        encoding="utf-8",
    )

    backend = KGraphPyBackend("header", files=[str(path)])

    assert [source.qualifier for source in backend.sources] == ["underscore"]


def test_a_file_is_parsed_under_the_fixed_base(monkeypatch, cimxml_file):
    seen = []

    class Spy(kgraphpy_module.CIMGraph):
        def parse(self, *args, **kwargs):
            seen.append(kwargs.get("publicID"))
            return super().parse(*args, **kwargs)

    monkeypatch.setattr(kgraphpy_module, "CIMGraph", Spy)

    KGraphPyBackend("spy", files=[str(cimxml_file)])

    assert seen == [kgraphpy_module._CIMXML_BASE]


def test_a_skipped_file_is_reported_with_its_path_and_the_reason(tmp_path):
    broken = tmp_path / "broken_EQ.xml"
    broken.write_text("<rdf:RDF this is not xml", encoding="utf-8")
    messages = []
    sink = logger.add(lambda message: messages.append(message.record["message"]))
    try:
        KGraphPyBackend("broken", files=[str(broken)])
    finally:
        logger.remove(sink)

    assert len(messages) == 1
    prefix = f"{broken} could not be parsed and is skipped: "
    assert messages[0].startswith(prefix)
    assert messages[0][len(prefix) :].strip() not in ("", "None")


def test_vocabulary_prefixes_are_bound_in_the_merged_graph(tmp_path):
    path = tmp_path / "Extension-RDFS.txt"
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
         xmlns:ext="http://example.org/ext#">
    <rdfs:Class rdf:about="http://example.org/ext#Thing"/>
</rdf:RDF>
""",
        encoding="utf-8",
    )

    backend = KGraphPyBackend("vocab", ontology=[str(path)])

    assert dict(backend.graph.namespaces())["ext"] == URIRef("http://example.org/ext#")


def test_an_instance_file_binds_its_prefixes_in_the_merged_graph(cimxml_file):
    backend = KGraphPyBackend("grid", files=[str(cimxml_file)])

    assert dict(backend.graph.namespaces())["cim"] == URIRef(CIM)


@pytest.mark.parametrize(
    ("rdf_type", "profiles", "expected"),
    [
        (
            "https://cim.ucaiug.io/ns#EnergyConsumer",
            ["http://iec.ch/TC57/ns/CIM/Dynamics-EU/1.0"],
            "about",
        ),
        (
            URIRef(f"{CIM}ACLineSegment"),
            ["http://iec.ch/TC57/ns/CIM/Dynamics-EU/1.0"],
            "ID",
        ),
        (f"{CIM}ACLineSegment", [], "about"),
    ],
)
def test_the_id_attribute_follows_kgraphpys_profile_rules(rdf_type, profiles, expected):
    assert KGraphPyBackend.rdf_id_attr(rdf_type, profiles) == expected


# ======================================================
# write_cimxml
#
# The whole-file writer: kgraphpy's cimxml serializer, given one file's
# statements and header. It is the fallback when a file cannot be patched.
# ======================================================


def _eq_source(backend):
    return next(s for s in backend.sources if s.path.name == "mini_EQ.xml")


def test_a_written_file_reads_back_as_the_same_statements(tmp_path):
    backend = mini_backend()
    source = _eq_source(backend)
    target = tmp_path / "EQ.xml"

    backend.write_cimxml(target, source.triples, source.header, source.qualifier)

    expected = Graph()
    for triple in source.triples:
        expected.add(triple)
    for triple in source.header:
        expected.add(triple)
    assert isomorphic(load_cimxml_graph(target), expected)


def test_a_written_file_opens_with_its_header(tmp_path):
    backend = mini_backend()
    source = _eq_source(backend)
    target = tmp_path / "EQ.xml"

    backend.write_cimxml(target, source.triples, source.header, source.qualifier)

    elements = [
        line.strip()
        for line in target.read_text(encoding="utf-8").splitlines()
        if line.strip().startswith("<")
        and not line.strip().startswith(("<?", "<rdf:RDF", "xmlns"))
    ]
    assert elements[0] == f'<md:FullModel rdf:about="{EQ_HEADER}">'


@pytest.mark.parametrize(
    ("qualifier", "written", "absent"),
    [
        ("underscore", "_2a000000-0000-4000-8000-000000000009", "urn:uuid:2a000000"),
        ("urn", "urn:uuid:2a000000-0000-4000-8000-000000000009", '"_2a000000'),
    ],
)
def test_a_created_object_takes_the_identifier_style_of_its_file(
    tmp_path, qualifier, written, absent
):
    backend = mini_backend()
    source = _eq_source(backend)
    created = URIRef("urn:uuid:2a000000-0000-4000-8000-000000000009")
    triples = Graph()
    triples.add((created, URIRef(f"{RDF_NS}type"), URIRef(f"{CIM}Terminal")))
    triples.add((created, URIRef(f"{CIM}IdentifiedObject.name"), Literal("NEW")))
    target = tmp_path / "EQ.xml"

    backend.write_cimxml(target, triples, source.header, qualifier)

    text = target.read_text(encoding="utf-8")
    body = text.split("</md:FullModel>", 1)[1]
    assert written in body
    assert absent not in body


# ======================================================
# execute
# ======================================================


def test_execute_returns_sparql_json(cimxml_file):
    backend = KGraphPyBackend("grid", files=[str(cimxml_file)])

    result = backend.execute(
        f"SELECT ?s ?name WHERE {{ ?s <{CIM}IdentifiedObject.name> ?name }}"
    )

    assert result["head"]["vars"] == ["s", "name"]
    bindings = result["results"]["bindings"]
    assert len(bindings) == 1
    assert bindings[0]["name"] == {"type": "literal", "value": "Line one"}
    assert bindings[0]["s"]["type"] == "uri"


def test_execute_omits_unbound_variables():
    """An OPTIONAL that does not match must leave its variable out of the row."""
    backend = KGraphPyBackend()
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")

    result = backend.execute(
        f"""
        SELECT ?s ?missing WHERE {{
            ?s <{CIM}IdentifiedObject.name> ?name .
            OPTIONAL {{ ?s <{CIM}IdentifiedObject.mRID> ?missing }}
        }}
        """
    )

    row = result["results"]["bindings"][0]
    assert "s" in row
    assert "missing" not in row


def test_execute_returns_no_bindings_for_an_unmatched_pattern():
    backend = KGraphPyBackend()

    result = backend.execute("SELECT ?s WHERE { ?s <http://grid/nope> ?o }")

    assert result["results"]["bindings"] == []


# ======================================================
# Writes
# ======================================================


def test_add_triple_writes_a_literal():
    backend = KGraphPyBackend()

    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")

    assert (
        URIRef("http://grid/a"),
        URIRef(f"{CIM}IdentifiedObject.name"),
        Literal("A"),
    ) in backend.graph


def test_add_triple_writes_a_reference():
    backend = KGraphPyBackend()

    backend.add_triple("http://grid/a", f"{CIM}Terminal.ConnectivityNode", "urn:uuid:1")

    assert (
        URIRef("http://grid/a"),
        URIRef(f"{CIM}Terminal.ConnectivityNode"),
        URIRef("urn:uuid:1"),
    ) in backend.graph


def test_remove_triple_removes_an_exact_match():
    backend = KGraphPyBackend()
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")

    backend.remove_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")

    assert len(backend.graph) == 0


def test_remove_triple_treats_none_as_a_wildcard():
    backend = KGraphPyBackend()
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.mRID", "A-1")
    backend.add_triple("http://grid/b", f"{CIM}IdentifiedObject.name", "B")

    backend.remove_triple("http://grid/a", None, None)

    assert len(backend.graph) == 1


def test_remove_triple_keeps_triples_differing_in_a_bound_term():
    backend = KGraphPyBackend()
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.mRID", "A")
    backend.add_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "B")

    backend.remove_triple("http://grid/a", f"{CIM}IdentifiedObject.name", "A")

    assert len(backend.graph) == 2


def test_remove_triple_can_wildcard_the_subject():
    backend = KGraphPyBackend()
    backend.add_triple("http://grid/a", f"{CIM}Terminal.ConnectivityNode", "urn:uuid:1")
    backend.add_triple("http://grid/b", f"{CIM}Terminal.ConnectivityNode", "urn:uuid:1")

    backend.remove_triple(None, None, "urn:uuid:1")

    assert len(backend.graph) == 0


# ======================================================
# Term handling
#
# The conversion rules themselves are pinned in tests/unit/test_rdf.py, which
# is where they now live. These check that this backend is wired to them.
# ======================================================


@pytest.mark.parametrize(
    "value",
    ["http://grid/a", "https://grid/a", "urn:uuid:1234"],
)
def test_written_values_with_a_uri_scheme_become_references(value):
    backend = KGraphPyBackend()

    backend.add_triple("http://grid/s", "http://grid/p", value)

    assert (None, None, URIRef(value)) in backend.graph


@pytest.mark.parametrize("value", ["plain", 42, 3.5, True])
def test_other_written_values_become_literals(value):
    backend = KGraphPyBackend()

    backend.add_triple("http://grid/s", "http://grid/p", value)

    assert (None, None, Literal(value)) in backend.graph


def test_execute_reports_each_node_kind():
    backend = KGraphPyBackend()
    backend.graph.add((BNode("b0"), URIRef("http://grid/p"), URIRef("http://grid/a")))
    backend.graph.add((URIRef("http://grid/s"), URIRef("http://grid/p"), Literal("x")))

    rows = backend.execute("SELECT ?s ?o WHERE { ?s <http://grid/p> ?o }")
    kinds = {
        (row["s"]["type"], row["o"]["type"]) for row in rows["results"]["bindings"]
    }

    assert kinds == {("bnode", "uri"), ("uri", "literal")}


# ======================================================
# from_env
# ======================================================


def test_from_env_loads_the_declared_files(monkeypatch, cimxml_file):
    monkeypatch.setenv("GRID_CIM_FILES", str(cimxml_file))

    backend = KGraphPyBackend.from_env("grid")

    assert backend.name == "grid"
    assert len(backend.graph) > 0


def test_from_env_accepts_a_comma_separated_list(monkeypatch, cimxml_file, tmp_path):
    second = tmp_path / "grid_GL.xml"
    second.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="{CIM}">
    <cim:Location rdf:ID="_loc1">
        <cim:IdentifiedObject.name>Location one</cim:IdentifiedObject.name>
    </cim:Location>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    monkeypatch.setenv("GRID_CIM_FILES", f"{cimxml_file},{second}")

    backend = KGraphPyBackend.from_env("grid")

    names = {
        str(name)
        for name in backend.graph.objects(None, URIRef(f"{CIM}IdentifiedObject.name"))
    }
    assert names == {"Line one", "Location one"}


def test_from_env_overrides_take_precedence(monkeypatch, cimxml_file):
    monkeypatch.setenv("GRID_CIM_FILES", "does-not-exist.xml")

    backend = KGraphPyBackend.from_env("grid", files=[str(cimxml_file)])

    assert len(backend.graph) > 0


def test_from_env_loads_the_ontology_files(monkeypatch, cimxml_file, ontology_file):
    monkeypatch.setenv("GRID_CIM_FILES", str(cimxml_file))
    monkeypatch.setenv("GRID_ONTOLOGY_FILES", str(ontology_file))

    assert SUBCLASS in KGraphPyBackend.from_env("grid").graph


def test_from_env_an_ontology_override_wins(monkeypatch, cimxml_file, ontology_file):
    monkeypatch.setenv("GRID_CIM_FILES", str(cimxml_file))
    monkeypatch.setenv("GRID_ONTOLOGY_FILES", "does-not-exist.rdf")

    backend = KGraphPyBackend.from_env("grid", ontology=[str(ontology_file)])

    assert SUBCLASS in backend.graph


def test_from_env_requires_the_files_setting(monkeypatch):
    monkeypatch.delenv("GRID_CIM_FILES", raising=False)

    with pytest.raises(MissingSettingError, match="GRID_CIM_FILES"):
        KGraphPyBackend.from_env("grid")


def test_env_settings_are_declared():
    assert [setting.setting for setting in KGraphPyBackend.env_settings] == [
        "CIM_FILES",
        "ONTOLOGY_FILES",
    ]
    assert KGraphPyBackend.env_settings[0].required is True


def test_show_config_lists_the_files_variable(capsys):
    KGraphPyBackend.show_config("grid")

    assert "GRID_CIM_FILES" in capsys.readouterr().out


# ======================================================
# CIMGraph interop
# ======================================================


def test_to_cimgraph_backend_wraps_the_graph(cimgraph_stub):
    backend = KGraphPyBackend()

    connection = backend.to_CIMGraph_backend()

    assert isinstance(connection, cimgraph_stub)
    assert connection.connection_obj is backend.graph


def test_a_file_is_written_in_underscore_style_unless_told_otherwise(tmp_path):
    backend = mini_backend()
    source = _eq_source(backend)
    created = URIRef("urn:uuid:2a000000-0000-4000-8000-000000000009")
    triples = Graph()
    triples.add((created, URIRef(f"{RDF_NS}type"), URIRef(f"{CIM}Terminal")))
    target = tmp_path / "EQ.xml"

    backend.write_cimxml(target, triples, source.header)

    body = target.read_text(encoding="utf-8").split("</md:FullModel>", 1)[1]
    assert "_2a000000-0000-4000-8000-000000000009" in body
    assert "urn:uuid:2a000000" not in body


def test_a_header_built_without_prefixes_is_still_written_with_md_and_rdf(tmp_path):
    backend = mini_backend()
    subject = URIRef(HEADER_SUBJECT)
    header = Graph(bind_namespaces="none")
    header.add((subject, URIRef(f"{RDF_NS}type"), URIRef(f"{MD}FullModel")))
    header.add((subject, URIRef(f"{MD}Model.version"), Literal("1")))
    target = tmp_path / "EQ.xml"

    backend.write_cimxml(target, Graph(), header)

    text = target.read_text(encoding="utf-8")
    assert f'<md:FullModel rdf:about="{HEADER_SUBJECT}">' in text
    assert "<md:Model.version>1</md:Model.version>" in text


def test_writing_refuses_a_header_of_no_known_type(tmp_path):
    backend = mini_backend()
    header = Graph()
    header.add(
        (
            URIRef("urn:uuid:0f000000-0000-4000-8000-000000000009"),
            URIRef("http://purl.org/dc/terms/description"),
            Literal("untyped"),
        )
    )

    with pytest.raises(ValueError, match=r"neither a dcat:Dataset nor an md:FullModel"):
        backend.write_cimxml(tmp_path / "x.xml", Graph(), header)

    assert not (tmp_path / "x.xml").exists()


def test_a_non_uuid_identifier_is_written_back_as_it_was_read(tmp_path):
    """Svedala identifies some objects by 32 hex digits, which are not UUIDs.

    Rewritten whole, such a file must still say rdf:ID="_x" and "#_x", not
    leak the parse base into the identifier and become unparsable.
    """
    from ..fixtures.cgmes_mini import (
        INSTANCE_FILES,
        NON_UUID_NODE,
        VOCABULARY_FILES,
        non_uuid_variant,
    )

    files = [non_uuid_variant(path, tmp_path / path.name) for path in INSTANCE_FILES]
    backend = mini_backend(files=files, ontology=VOCABULARY_FILES)
    eq = next(source for source in backend.sources if source.path.name == "mini_EQ.xml")

    backend.write_cimxml(tmp_path / "out.xml", eq.triples, eq.header, eq.qualifier)

    text = (tmp_path / "out.xml").read_text(encoding="utf-8")
    assert f'rdf:ID="_{NON_UUID_NODE}"' in text
    assert f'rdf:resource="#_{NON_UUID_NODE}"' in text
    assert "lazycim.invalid" not in text
    reread = mini_backend(files=[tmp_path / "out.xml"], ontology=VOCABULARY_FILES)
    assert isomorphic(reread.sources[-1].triples, eq.triples)
