"""export_files: the orchestration behind ``CIMRepository.export``.

These tests drive the exporter on the mini exchange and on small stand-ins, so
each option, message and helper of the export is pinned by what it produces.
"""

import re
import uuid
from datetime import UTC, datetime, timedelta, timezone
from pathlib import Path

import pytest
from loguru import logger
from rdflib import Graph, Literal, URIRef

pytest.importorskip("kgraphpy", reason="profile export writes through kgraphpy")

import dataclasses

from kgraphpy.utilities import load_cimxml_graph

from lazycim.backends.kgraphpy import KGraphPyBackend
from lazycim.constants import DCAT_DATASET, DCTERMS_CONFORMS_TO, DCTERMS_ISSUED
from lazycim.export import (
    ProfileIndex,
    SourceChangedError,
    SourceFile,
    Unpatchable,
    UnroutableTriplesError,
    _check_unchanged,
    _missing_profile_path,
    _new_profile_source,
    _patched_text,
    export_files,
)

from ..fixtures.cgmes_mini import (
    CIM,
    EQ_HEADER,
    EQ_PROFILE,
    LINE,
    MD,
    TOPOLOGICAL_NODE,
    TP_PROFILE,
    copy_mini,
    mini_backend,
    mini_repository,
    multiline_variant,
    urn_variant,
)

RDF_TYPE = URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
FULL_MODEL = URIRef(f"{MD}FullModel")
NOW = datetime(2026, 1, 2, 3, 4, 5, tzinfo=UTC)
NAMES = {"mini_EQ.xml", "mini_SSH.xml", "mini_TP.xml"}


def cim(name: str) -> URIRef:
    return URIRef(f"{CIM}{name}")


def md(name: str) -> URIRef:
    return URIRef(f"{MD}{name}")


@pytest.fixture
def tree(tmp_path):
    instances, vocabularies = copy_mini(tmp_path / "source")
    return instances, vocabularies, tmp_path / "out"


@pytest.fixture
def logged():
    messages = []
    sink = logger.add(lambda m: messages.append(m.record["message"]))
    yield messages
    logger.remove(sink)


@pytest.fixture
def partial(tree):
    """A repository that loaded EQ and SSH, but no TP instance file."""
    instances, vocabularies, out = tree
    backend = mini_backend(files=instances[:2], ontology=vocabularies)
    return mini_repository(backend), backend, out


def add_a_node(repo):
    repo.L.TopologicalNode(name="TN-NEW")
    repo.commit()


# ======================================================
# What the backend must record
# ======================================================


class Bare:
    """Records nothing about its sources."""


@pytest.mark.parametrize("missing", ["sources", "graph", "write_cimxml"])
def test_a_backend_missing_any_part_of_the_record_is_refused(tmp_path, missing):
    parts = {"sources": (), "graph": Graph(), "write_cimxml": lambda *a: None}
    del parts[missing]
    backend = Bare()
    for name, value in parts.items():
        setattr(backend, name, value)

    expected = (
        "Bare does not record the source files it was loaded from, so there is "
        "nothing to write back to. Load the model with KGraphPyBackend or an "
        "Oxigraph backend to export it as CGMES files."
    )
    with pytest.raises(TypeError, match=f"^{re.escape(expected)}$"):
        export_files(backend, tmp_path)


# ======================================================
# Defaults of the exporter itself
# ======================================================


def test_the_defaults_patch_in_place_and_leave_headers_alone(tree):
    instances, vocabularies, out = tree
    backend = mini_backend(files=instances, ontology=vocabularies)

    report = export_files(backend, out)

    assert {path.name for path in out.iterdir()} == NAMES
    for source in instances:
        assert (out / source.name).read_bytes() == source.read_bytes()
    assert not any(file.rewritten for file in report.files.values())


def test_the_defaults_refuse_to_overwrite(tree):
    instances, vocabularies, out = tree
    backend = mini_backend(files=instances, ontology=vocabularies)
    export_files(backend, out)

    with pytest.raises(FileExistsError):
        export_files(backend, out)


def test_the_defaults_write_a_file_that_cannot_be_patched_whole(tree, logged):
    instances, vocabularies, out = tree
    multiline_variant(instances[0], instances[0])
    backend = mini_backend(files=instances, ontology=vocabularies)

    report = export_files(backend, out)

    assert report.files[instances[0]].rewritten
    assert not report.files[instances[1]].rewritten
    assert len(logged) == 1
    pattern = r"^mini_EQ\.xml cannot be patched in place \((?!None).+\); writing it whole instead\.$"
    assert re.match(pattern, logged[0])


def test_strict_refuses_a_file_that_cannot_be_patched(tree):
    instances, vocabularies, out = tree
    multiline_variant(instances[0], instances[0])
    backend = mini_backend(files=instances, ontology=vocabularies)

    with pytest.raises(Unpatchable):
        export_files(backend, out, strict=True)
    assert not out.exists()


def test_an_overwrite_refusal_names_every_file_in_the_way(tree):
    instances, vocabularies, out = tree
    backend = mini_backend(files=instances, ontology=vocabularies)
    out.mkdir()
    (out / "mini_SSH.xml").write_text("x")
    (out / "mini_EQ.xml").write_text("x")

    expected = (
        f"Refusing to overwrite {out / 'mini_EQ.xml'}, {out / 'mini_SSH.xml'}; "
        "pass overwrite=True to replace them."
    )
    with pytest.raises(FileExistsError, match=f"^{re.escape(expected)}$"):
        export_files(backend, out)
    assert (out / "mini_EQ.xml").read_text() == "x"


def test_two_sources_with_one_file_name_cannot_share_a_target(tmp_path):
    first, vocabularies = copy_mini(tmp_path / "a")
    second, _ = copy_mini(tmp_path / "b")
    backend = mini_backend(files=[first[0], second[0]], ontology=vocabularies)

    expected = (
        "Two source files share a file name, so they cannot be written to one "
        "target directory."
    )
    with pytest.raises(ValueError, match=f"^{re.escape(expected)}$"):
        export_files(backend, tmp_path / "out")


def test_the_target_directory_is_created_with_its_parents(tree):
    instances, vocabularies, out = tree
    backend = mini_backend(files=instances, ontology=vocabularies)

    export_files(backend, out / "deeper" / "still")

    assert {path.name for path in (out / "deeper" / "still").iterdir()} == NAMES


def test_a_file_in_urn_style_is_rewritten_in_urn_style(tree):
    instances, vocabularies, out = tree
    urn_variant(instances[0], instances[0])
    backend = mini_backend(files=instances, ontology=vocabularies)

    export_files(backend, out, mode="rewrite")

    body = (out / "mini_EQ.xml").read_text(encoding="utf-8")
    body = body.split("</md:FullModel>", 1)[1]
    assert '="urn:uuid:1a000000-0000-4000-8000-000000000001"' in body
    assert '="_1a000000' not in body


# ======================================================
# Hooks and options reach the plan, headers and patcher
# ======================================================


def test_a_route_hook_reaches_the_plan(tree):
    instances, vocabularies, out = tree
    backend = mini_backend(files=instances, ontology=vocabularies)
    repo = mini_repository(backend)
    note = URIRef(
        "http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#IdentifiedObject.note"
    )
    backend.graph.add((URIRef(LINE), note, Literal("hello")))
    eq = next(s for s in backend.sources if s.path.name == "mini_EQ.xml")
    asked = []

    def route(triple, candidates):
        asked.append(triple)
        return eq.path

    report = repo.export(out, route=route)

    assert asked == [(URIRef(LINE), note, Literal("hello"))]
    assert (URIRef(LINE), note, Literal("hello")) in set(report.files[eq.path].added)


def drop_from_the_file(backend, file_name, triple):
    """Make ``file_name`` never have stated ``triple``, as if loaded that way."""
    source = next(s for s in backend.sources if s.path.name == file_name)
    source.triples.remove(triple)
    backend.graph.remove(triple)


@pytest.mark.parametrize(
    ("precedence", "winner"),
    [(None, "mini_EQ.xml"), (("TP", "EQ"), "mini_TP.xml")],
)
def test_a_precedence_reaches_the_plan(tree, precedence, winner):
    instances, vocabularies, out = tree
    backend = mini_backend(files=instances, ontology=vocabularies)
    repo = mini_repository(backend)
    name = cim("IdentifiedObject.name")
    drop_from_the_file(
        backend,
        "mini_EQ.xml",
        (
            URIRef("urn:uuid:3a000000-0000-4000-8000-000000000001"),
            name,
            Literal("CN-1"),
        ),
    )
    named = (
        URIRef("urn:uuid:3a000000-0000-4000-8000-000000000001"),
        name,
        Literal("NEW"),
    )
    backend.graph.add(named)

    report = repo.export(out, mode="rewrite", precedence=precedence)

    landed = {
        file.target.name for file in report.files.values() if named in set(file.added)
    }
    assert landed == {winner}


def test_a_bumped_header_is_patched_into_the_file(tree):
    instances, vocabularies, out = tree
    backend = mini_backend(files=instances, ontology=vocabularies)

    mini_repository(backend).export(out, bump_header=True, clock=lambda: NOW)

    text = (out / "mini_EQ.xml").read_text(encoding="utf-8")
    assert "<md:Model.created>2026-01-02T03:04:05Z</md:Model.created>" in text
    assert EQ_HEADER in text  # as the superseded model
    assert "md:Model.Supersedes" in text


def test_a_namespace_the_file_lacks_is_declared_with_the_graphs_prefix(tree):
    instances, vocabularies, out = tree
    backend = mini_backend(files=instances, ontology=vocabularies)
    repo = mini_repository(backend)
    namespace = "http://example.org/ext#"
    backend.graph.bind("zzz", namespace)
    backend.graph.add((URIRef(LINE), URIRef(f"{namespace}note"), Literal("hi")))
    eq = next(s for s in backend.sources if s.path.name == "mini_EQ.xml")

    repo.export(out, route=lambda triple, candidates: eq.path)

    text = (out / "mini_EQ.xml").read_text(encoding="utf-8")
    assert f'xmlns:zzz="{namespace}"' in text
    assert "<zzz:note>hi</zzz:note>" in text


# ======================================================
# Profiles with data but no file
# ======================================================


def test_a_missing_profile_file_is_created_beside_the_exchange(partial):
    repo, backend, out = partial
    add_a_node(repo)
    template = next(s for s in backend.sources if s.path.name == "mini_EQ.xml")

    report = repo.export(
        out,
        create_missing_profiles=True,
        clock=lambda: datetime(
            2026, 1, 2, 8, 4, 5, tzinfo=timezone(timedelta(hours=5))
        ),
    )

    assert {file.target.name for file in report.files.values()} == NAMES
    created = next(f for f in report.files.values() if f.target.name == "mini_TP.xml")
    assert created.rewritten
    assert len(created.added) > 0
    assert not any(f.rewritten for f in report.files.values() if f is not created)

    written = load_cimxml_graph(out / "mini_TP.xml")
    subject = next(written.subjects(RDF_TYPE, FULL_MODEL))
    assert subject != URIRef(EQ_HEADER)
    assert uuid.UUID(str(subject).removeprefix("urn:uuid:"))
    replaced = {
        md("Model.created"),
        md("Model.description"),
        md("Model.profile"),
        md("Model.Supersedes"),
    }
    copied = {
        (predicate, obj)
        for _s, predicate, obj in template.header
        if predicate not in replaced and predicate != RDF_TYPE
    }
    assert copied  # the template header has something worth carrying over
    assert set(written.predicate_objects(subject)) == copied | {
        (RDF_TYPE, FULL_MODEL),
        (md("Model.created"), Literal("2026-01-02T03:04:05Z")),
        (md("Model.profile"), Literal(TP_PROFILE)),
    }
    assert (
        URIRef(next(written.subjects(RDF_TYPE, cim("TopologicalNode")))),
        RDF_TYPE,
        cim("TopologicalNode"),
    ) in written


def test_a_missing_profile_file_takes_the_template_identifier_style(tree):
    instances, vocabularies, out = tree
    urn_variant(instances[0], instances[0])
    backend = mini_backend(files=instances[:2], ontology=vocabularies)
    repo = mini_repository(backend)
    add_a_node(repo)

    repo.export(out, create_missing_profiles=True)

    body = (out / "mini_TP.xml").read_text(encoding="utf-8")
    body = body.split("</md:FullModel>", 1)[1]
    assert '="urn:uuid:' in body
    assert '="_' not in body


def test_no_file_is_created_for_a_profile_with_nothing_new(partial):
    repo, _backend, out = partial

    report = repo.export(out, create_missing_profiles=True)

    assert {file.target.name for file in report.files.values()} == {
        "mini_EQ.xml",
        "mini_SSH.xml",
    }
    assert not (out / "mini_TP.xml").exists()


def test_a_missing_profile_is_not_created_unless_asked(partial):
    repo, _backend, out = partial
    add_a_node(repo)

    with pytest.raises(UnroutableTriplesError):
        repo.export(out)


def test_the_exporter_creates_no_profile_file_by_default(partial):
    repo, backend, out = partial
    add_a_node(repo)

    with pytest.raises(UnroutableTriplesError):
        export_files(backend, out)


def test_a_new_object_still_lands_in_the_files_that_exist(partial):
    repo, _backend, out = partial
    line = repo.from_uri(LINE)
    node = repo.from_uri(TOPOLOGICAL_NODE)
    repo.L.Terminal(
        name="T3", ConductingEquipment=line, connected=True, TopologicalNode=node
    )
    repo.commit()

    report = repo.export(out, create_missing_profiles=True)

    assert {file.target.name for file in report.files.values()} == NAMES
    for profile_file in ("mini_EQ.xml", "mini_SSH.xml", "mini_TP.xml"):
        text = (out / profile_file).read_text(encoding="utf-8")
        assert "cim:Terminal" in text, profile_file
    assert sum(len(f.added) > 0 for f in report.files.values()) == 3


def test_a_profile_described_twice_gets_one_file(tree):
    instances, vocabularies, out = tree
    duplicate = tree[0][0].parent / "again_TP.rdf"
    duplicate.write_bytes(vocabularies[2].read_bytes())
    backend = mini_backend(files=instances[:2], ontology=[*vocabularies, duplicate])
    repo = mini_repository(backend)
    add_a_node(repo)

    report = repo.export(out, create_missing_profiles=True)

    assert {file.target.name for file in report.files.values()} == NAMES


def test_missing_profiles_are_found_whatever_order_sources_were_loaded_in(partial):
    repo, backend, out = partial
    add_a_node(repo)
    backend._sources.sort(key=lambda source: source.kind != "instance")

    repo.export(out, create_missing_profiles=True)

    assert (out / "mini_TP.xml").exists()


def test_a_profile_no_vocabulary_names_cannot_get_a_file(partial):
    repo, backend, out = partial
    add_a_node(repo)
    backend._sources[:] = [
        dataclasses.replace(source, keyword=None)
        if source.profiles == {TP_PROFILE} and source.kind == "vocabulary"
        else source
        for source in backend._sources
    ]

    with pytest.raises(UnroutableTriplesError):
        repo.export(out, create_missing_profiles=True)


def test_a_new_file_is_named_for_the_backend_when_no_file_names_it(tmp_path):
    instances, vocabularies = copy_mini(tmp_path / "source")
    renamed = [
        Path(instance.rename(instance.with_name(f"part{number}.xml")))
        for number, instance in enumerate(instances[:2])
    ]
    backend = KGraphPyBackend(
        "grid",
        files=[str(path) for path in renamed],
        ontology=[str(path) for path in vocabularies],
    )
    repo = mini_repository(backend)
    add_a_node(repo)

    repo.export(tmp_path / "out", create_missing_profiles=True)

    assert "grid_TP.xml" in {path.name for path in (tmp_path / "out").iterdir()}


class NamelessBackend:
    """A backend that has everything but a name."""

    def __init__(self, backend):
        self.sources = backend.sources
        self.graph = backend.graph
        self.write_cimxml = backend.write_cimxml
        self.line_renderer = backend.line_renderer
        self.rdf_id_attr = backend.rdf_id_attr


def test_a_new_file_is_named_cim_for_a_backend_without_a_name(tmp_path):
    instances, vocabularies = copy_mini(tmp_path / "source")
    renamed = [
        Path(instance.rename(instance.with_name(f"part{number}.xml")))
        for number, instance in enumerate(instances[:2])
    ]
    backend = KGraphPyBackend(
        "grid",
        files=[str(path) for path in renamed],
        ontology=[str(path) for path in vocabularies],
    )
    node = URIRef("urn:uuid:5a000000-0000-4000-8000-000000000009")
    backend.graph.add((node, RDF_TYPE, cim("TopologicalNode")))
    backend.graph.add((node, cim("IdentifiedObject.name"), Literal("TN")))

    export_files(
        NamelessBackend(backend), tmp_path / "out", create_missing_profiles=True
    )

    assert "CIM_TP.xml" in {path.name for path in (tmp_path / "out").iterdir()}


# ======================================================
# Naming a new profile file
# ======================================================


@pytest.fixture
def index():
    from lazycim.export import vocabulary_source

    from ..fixtures.cgmes_mini import VOCABULARY_FILES

    return ProfileIndex.from_sources(
        vocabulary_source(path) for path in VOCABULARY_FILES
    )


def instance(path, *profiles):
    return SourceFile(
        path=Path(path), kind="instance", triples=Graph(), profiles=frozenset(profiles)
    )


def test_a_new_file_is_named_after_the_files_beside_it(index):
    named = _missing_profile_path(
        Path("out"), "TP", [instance("src/mini_EQ.xml", EQ_PROFILE)], index, "grid"
    )

    assert named == Path("out") / "mini_TP.xml"


def test_a_new_file_keeps_its_neighbours_extension(index):
    named = _missing_profile_path(
        Path("out"), "TP", [instance("src/mini_EQ.cimxml", EQ_PROFILE)], index, "grid"
    )

    assert named.name == "mini_TP.cimxml"


def test_a_new_file_is_xml_when_its_neighbour_has_no_extension(index):
    named = _missing_profile_path(
        Path("out"), "TP", [instance("src/mini_EQ", EQ_PROFILE)], index, "grid"
    )

    assert named.name == "mini_TP.xml"


def test_files_of_unknown_profiles_do_not_name_a_new_one(index):
    unknown = "http://example.org/unknown/1.0"
    named = _missing_profile_path(
        Path("out"),
        "TP",
        [
            instance("src/a_None.xml", unknown),
            instance("src/bXXXX.xml", unknown),
            instance("src/mini_EQ.xml", EQ_PROFILE),
        ],
        index,
        "grid",
    )

    assert named == Path("out") / "mini_TP.xml"


def test_a_new_file_falls_back_to_the_backends_name(index):
    named = _missing_profile_path(
        Path("out"), "TP", [instance("src/other.xml", EQ_PROFILE)], index, "grid"
    )

    assert named == Path("out") / "grid_TP.xml"


# ======================================================
# What a new profile file starts with
# ======================================================

TEMPLATE_SUBJECT = URIRef("urn:uuid:0a000000-0000-4000-8000-0000000000aa")
OTHER_SUBJECT = URIRef("urn:uuid:0a000000-0000-4000-8000-0000000000bb")


def template(qualifier="urn"):
    header = Graph()
    for predicate, obj in [
        (RDF_TYPE, FULL_MODEL),
        (md("Model.created"), Literal("2001-01-01T00:00:00Z")),
        (md("Model.description"), Literal("old description")),
        (md("Model.profile"), Literal(EQ_PROFILE)),
        (
            md("Model.Supersedes"),
            URIRef("urn:uuid:0a000000-0000-4000-8000-0000000000cc"),
        ),
        (md("Model.version"), Literal("7")),
        (md("Model.DependentOn"), TEMPLATE_SUBJECT),
    ]:
        header.add((TEMPLATE_SUBJECT, predicate, obj))
    header.add((OTHER_SUBJECT, md("Model.version"), Literal("kept")))
    header.add((OTHER_SUBJECT, md("Model.DependentOn"), TEMPLATE_SUBJECT))
    return SourceFile(
        path=Path("src/tmpl_EQ.xml"),
        kind="instance",
        triples=Graph(),
        header_subject=TEMPLATE_SUBJECT,
        header=header,
        profiles=frozenset({EQ_PROFILE}),
        qualifier=qualifier,
    )


def test_a_new_profile_source_without_a_template_has_a_minimal_w3c_header():
    source = _new_profile_source(
        Path("out/new_TP.xml"), TP_PROFILE, "TP", None, clock=lambda: NOW
    )

    subject = source.header_subject
    assert str(subject).startswith("urn:uuid:")
    assert uuid.UUID(str(subject).removeprefix("urn:uuid:"))
    assert set(source.header) == {
        (subject, RDF_TYPE, URIRef(DCAT_DATASET)),
        (subject, URIRef(DCTERMS_ISSUED), Literal("2026-01-02T03:04:05Z")),
        (subject, URIRef(DCTERMS_CONFORMS_TO), URIRef(TP_PROFILE)),
    }
    assert source.path == Path("out/new_TP.xml")
    assert source.kind == "instance"
    assert len(source.triples) == 0
    assert source.profiles == frozenset({TP_PROFILE})
    assert source.keyword == "TP"
    assert source.qualifier == "underscore"


def test_every_new_profile_source_has_its_own_identity():
    first = _new_profile_source(Path("a"), TP_PROFILE, "TP", None, clock=None)
    second = _new_profile_source(Path("b"), TP_PROFILE, "TP", None, clock=None)

    assert first.header_subject != second.header_subject


def test_a_new_profile_source_is_stamped_now_by_default():
    before = datetime.now(UTC).replace(microsecond=0)
    source = _new_profile_source(Path("a"), TP_PROFILE, "TP", None, clock=None)
    after = datetime.now(UTC)

    (issued,) = source.header.objects(source.header_subject, URIRef(DCTERMS_ISSUED))
    stamped = datetime.strptime(str(issued), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert before <= stamped <= after


def test_a_new_profile_source_copies_what_its_template_keeps():
    source = _new_profile_source(
        Path("out/new_TP.xml"), TP_PROFILE, "TP", template(), clock=lambda: NOW
    )

    subject = source.header_subject
    assert subject not in {TEMPLATE_SUBJECT, OTHER_SUBJECT}
    assert set(source.header) == {
        (subject, RDF_TYPE, FULL_MODEL),
        (subject, md("Model.created"), Literal("2026-01-02T03:04:05Z")),
        (subject, md("Model.profile"), Literal(TP_PROFILE)),
        (subject, md("Model.version"), Literal("7")),
        (subject, md("Model.DependentOn"), subject),
        (OTHER_SUBJECT, md("Model.version"), Literal("kept")),
        (OTHER_SUBJECT, md("Model.DependentOn"), subject),
    }
    assert source.qualifier == "urn"


def test_a_template_without_a_header_contributes_only_its_identifier_style():
    headerless = dataclasses.replace(template("urn"), header_subject=None)

    source = _new_profile_source(
        Path("out/new_TP.xml"), TP_PROFILE, "TP", headerless, clock=lambda: NOW
    )

    assert {predicate for _s, predicate, _o in source.header} == {
        RDF_TYPE,
        URIRef(DCTERMS_ISSUED),
        URIRef(DCTERMS_CONFORMS_TO),
    }
    assert source.qualifier == "urn"


# ======================================================
# Patching a file's own text
# ======================================================


class NoRenderer:
    """A backend that cannot render CIM/XML lines."""


def a_source(path):
    return SourceFile(path=Path(path), kind="instance", triples=Graph())


def test_a_backend_that_cannot_render_lines_cannot_patch(tmp_path):
    with pytest.raises(Unpatchable) as raised:
        _patched_text(NoRenderer(), a_source(tmp_path / "x.xml"), Graph(), Graph(), {})

    assert str(raised.value) == "NoRenderer cannot render CIM/XML lines"


def test_a_file_that_is_not_utf8_cannot_be_patched(tmp_path):
    path = tmp_path / "latin.xml"
    path.write_bytes(b"caf\xe9")
    backend = mini_backend()

    with pytest.raises(Unpatchable, match=r"^not UTF-8: .*0xe9"):
        _patched_text(backend, a_source(path), Graph(), Graph(), {})


class IdRuleBackend:
    """Renders lines through kgraphpy and answers the rdf:ID question."""

    def __init__(self, backend, answer):
        self.line_renderer = backend.line_renderer
        self.answer = answer
        self.asked = []

    def rdf_id_attr(self, rdf_type, profiles):
        self.asked.append((str(rdf_type), profiles))
        return self.answer


class WithoutIdRule:
    def __init__(self, backend):
        self.line_renderer = backend.line_renderer


@pytest.fixture
def header_only(tree):
    """A loaded instance file with a header and no objects at all."""
    instances, vocabularies, _out = tree
    text = instances[0].read_text(encoding="utf-8")
    head = text[: text.index("</md:FullModel>") + len("</md:FullModel>")]
    path = instances[0].with_name("only_EQ.xml")
    path.write_text(head + "\n</rdf:RDF>\n", encoding="utf-8")
    backend = mini_backend(files=[path], ontology=vocabularies)
    source = next(s for s in backend.sources if s.kind == "instance")
    new = URIRef("urn:uuid:9a000000-0000-4000-8000-000000000001")
    written = Graph()
    written.add((new, RDF_TYPE, cim("Terminal")))
    return backend, source, written


def test_a_new_block_follows_the_backends_rdf_id_rule(header_only):
    backend, source, written = header_only
    stub = IdRuleBackend(backend, "ID")

    text = _patched_text(stub, source, written, source.header, {})

    assert 'rdf:ID="_9a000000-0000-4000-8000-000000000001"' in text
    assert stub.asked == [(str(cim("Terminal")), [EQ_PROFILE])]


def test_a_new_block_uses_about_when_the_backend_has_no_rdf_id_rule(header_only):
    backend, source, written = header_only

    text = _patched_text(WithoutIdRule(backend), source, written, source.header, {})

    assert 'rdf:about="#_9a000000-0000-4000-8000-000000000001"' in text


def test_the_planned_header_is_what_the_patched_file_carries(header_only):
    backend, source, written = header_only
    header = Graph()
    for triple in source.header:
        header.add(triple)
    header.set((source.header_subject, md("Model.version"), Literal("42")))

    text = _patched_text(WithoutIdRule(backend), source, written, header, {})

    assert "<md:Model.version>42</md:Model.version>" in text


def test_the_preferred_prefix_names_a_new_namespace(header_only):
    backend, source, written = header_only
    namespace = "http://example.org/ext#"
    written.add((next(written.subjects()), URIRef(f"{namespace}note"), Literal("hi")))

    text = _patched_text(
        WithoutIdRule(backend), source, written, source.header, {namespace: "zzz"}
    )

    assert f'xmlns:zzz="{namespace}"' in text


# ======================================================
# Has a source changed since it was loaded?
# ======================================================


def test_a_source_that_is_gone_has_changed(tmp_path):
    gone = a_source(tmp_path / "gone.xml")

    expected = (
        f"{gone.path} changed since it was loaded; reload the model before "
        "exporting, or its edits could be written over the change."
    )
    with pytest.raises(SourceChangedError, match=f"^{re.escape(expected)}$"):
        _check_unchanged([gone])
