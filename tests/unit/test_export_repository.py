"""CIMRepository.export: an edited exchange written back as its own files."""

import difflib
import hashlib
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.compare import isomorphic

pytest.importorskip("kgraphpy", reason="profile export writes through kgraphpy")

from kgraphpy.utilities import load_cimxml_graph

from lazycim import CIMRepository
from lazycim.export import (
    DEFAULT_PRECEDENCE,
    ExportReport,
    PendingChangesError,
    SourceChangedError,
)

from ..conftest import RecordingRDFStore
from ..fixtures.cgmes_mini import (
    BREAKER,
    CIM,
    LINE,
    copy_mini,
    mini_backend,
    mini_repository,
    multiline_variant,
)

INSTANCE_NAMES = {"mini_EQ.xml", "mini_SSH.xml", "mini_TP.xml"}

RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"


def cim(name: str) -> URIRef:
    return URIRef(f"{CIM}{name}")


def as_written(graph: Graph) -> set:
    """Statements as CIM/XML can carry them: literals without datatypes."""
    return {
        (s, p, Literal(str(o)) if isinstance(o, Literal) else o) for s, p, o in graph
    }


@pytest.fixture
def exchange(tmp_path):
    """A repository over a private copy of the mini exchange."""
    instances, vocabularies = copy_mini(tmp_path / "source")
    backend = mini_backend(files=instances, ontology=vocabularies)
    return mini_repository(backend), tmp_path / "out"


def test_export_writes_every_instance_file_under_its_own_name(exchange):
    repo, target = exchange

    report = repo.export(target, mode="rewrite")

    assert isinstance(report, ExportReport)
    assert {path.name for path in target.iterdir()} == INSTANCE_NAMES
    assert {path.name for path in report.files} == INSTANCE_NAMES
    for source in repo.db.sources:
        if source.kind != "instance":
            continue
        written = load_cimxml_graph(target / source.path.name)
        expected = Graph()
        expected += source.triples
        expected += source.header
        assert isomorphic(written, expected), source.path.name
        assert not report.files[source.path].changed


def test_export_refuses_uncommitted_changes(exchange):
    repo, target = exchange
    repo.from_uri(LINE).r = 0.123

    with pytest.raises(
        PendingChangesError,
        match=r"^There are uncommitted changes; commit\(\) or rollback\(\) them "
        r"before exporting\.$",
    ):
        repo.export(target, mode="rewrite")


def test_export_does_not_overwrite_unless_told_to(exchange):
    repo, target = exchange
    target.mkdir()
    (target / "mini_SSH.xml").write_text("keep me", encoding="utf-8")

    with pytest.raises(FileExistsError, match=r"mini_SSH.xml"):
        repo.export(target, mode="rewrite")

    assert (target / "mini_SSH.xml").read_text(encoding="utf-8") == "keep me"
    assert not (target / "mini_EQ.xml").exists()

    repo.export(target, mode="rewrite", overwrite=True)
    assert (target / "mini_SSH.xml").read_text(encoding="utf-8") != "keep me"


def test_export_refuses_a_source_changed_since_it_was_loaded(exchange):
    repo, target = exchange
    eq = next(s for s in repo.db.sources if s.path.name == "mini_EQ.xml")
    eq.path.write_bytes(eq.path.read_bytes() + b"\n")

    with pytest.raises(SourceChangedError, match=r"mini_EQ.xml"):
        repo.export(target, mode="rewrite")


def test_export_needs_a_backend_that_records_its_sources(tmp_path):
    repo = CIMRepository(RecordingRDFStore(Graph()), default_namespace=CIM)

    with pytest.raises(TypeError, match="source files"):
        repo.export(tmp_path, mode="rewrite")


def test_an_edited_exchange_is_written_back_with_only_its_edits(exchange):
    repo, target = exchange
    line = repo.from_uri(LINE)
    line.r = 0.123
    line.inService = False
    terminal = repo.L.Terminal(
        name="LINE-1 T3", sequenceNumber=3, ConductingEquipment=line
    )
    repo.from_uri(BREAKER).delete()
    repo.commit()

    report = repo.export(target, mode="rewrite")

    for source in repo.db.sources:
        if source.kind != "instance":
            continue
        file = report.files[source.path]
        written = as_written(load_cimxml_graph(file.target)) - as_written(source.header)
        expected = (as_written(source.triples) - set(file.removed)) | set(file.added)
        assert written == expected, source.path.name

    eq = report.files[next(p for p in report.files if p.name == "mini_EQ.xml")]
    new = URIRef(terminal.uri)
    assert (URIRef(LINE), cim("ACLineSegment.r"), Literal("0.123")) in set(eq.added)
    assert (URIRef(LINE), cim("ACLineSegment.r"), Literal("7.056")) in set(eq.removed)
    assert (new, cim("ACDCTerminal.sequenceNumber"), Literal("3")) in set(eq.added)
    assert {s for s, _p, _o in eq.removed} == {URIRef(LINE), URIRef(BREAKER)}

    ssh = report.files[next(p for p in report.files if p.name == "mini_SSH.xml")]
    in_service = cim("Equipment.inService")
    assert set(ssh.added) == {(URIRef(LINE), in_service, Literal("false"))}
    assert (URIRef(LINE), in_service, Literal("true")) in set(ssh.removed)
    assert {s for s, _p, _o in ssh.removed} == {URIRef(LINE), URIRef(BREAKER)}

    tp = report.files[next(p for p in report.files if p.name == "mini_TP.xml")]
    assert not tp.changed


def test_a_source_hash_is_what_the_file_held(exchange):
    repo, _target = exchange
    for source in repo.db.sources:
        assert source.sha256 == hashlib.sha256(source.path.read_bytes()).hexdigest()


def test_the_report_lists_the_files_that_changed(exchange):
    repo, target = exchange
    repo.from_uri(LINE).r = 0.5
    repo.commit()

    report = repo.export(target, mode="rewrite")

    assert [file.source.name for file in report.changed] == ["mini_EQ.xml"]


def test_export_refuses_a_source_that_has_gone(exchange):
    repo, target = exchange
    next(s for s in repo.db.sources if s.path.name == "mini_TP.xml").path.unlink()

    with pytest.raises(SourceChangedError, match="mini_TP"):
        repo.export(target, mode="rewrite")


def test_export_refuses_an_unknown_mode(exchange):
    repo, target = exchange

    with pytest.raises(ValueError, match="mode"):
        repo.export(target, mode="sideways")


def test_two_sources_with_one_name_cannot_share_a_target(tmp_path):
    instances, vocabularies = copy_mini(tmp_path / "a")
    twin = tmp_path / "b" / "mini_EQ.xml"
    twin.parent.mkdir()
    twin.write_bytes(
        instances[0].read_bytes().replace(b"-000000000001", b"-000000000077")
    )
    repo = mini_repository(
        mini_backend(files=[*instances, twin], ontology=vocabularies)
    )

    with pytest.raises(ValueError, match="share a file name"):
        repo.export(tmp_path / "out", mode="rewrite")


# ======================================================
# mode="patch": only the edited lines change
# ======================================================


@pytest.fixture
def captured_warnings():
    """Collect loguru WARNING messages."""
    from loguru import logger

    messages: list[str] = []
    sink = logger.add(
        lambda msg: messages.append(msg.record["message"]), level="WARNING"
    )
    try:
        yield messages
    finally:
        logger.remove(sink)


def line_diff(before: str, after: str) -> list[str]:
    return [
        line
        for line in difflib.unified_diff(
            before.splitlines(), after.splitlines(), lineterm="", n=0
        )
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]


def text_of(path) -> str:
    return path.read_bytes().decode("utf-8")


def test_patching_is_the_default_and_an_unedited_export_is_byte_identical(exchange):
    repo, target = exchange

    report = repo.export(target)

    for source in repo.db.sources:
        if source.kind == "instance":
            written = target / source.path.name
            assert written.read_bytes() == source.path.read_bytes(), source.path.name
            assert report.files[source.path].rewritten is False


def test_a_patched_export_changes_only_the_edited_lines(exchange):
    repo, target = exchange
    line = repo.from_uri(LINE)
    line.r = 0.123
    line.inService = False
    repo.from_uri(BREAKER).delete()
    repo.commit()

    report = repo.export(target)

    sources = {s.path.name: s for s in repo.db.sources if s.kind == "instance"}
    eq_diff = line_diff(
        text_of(sources["mini_EQ.xml"].path), text_of(target / "mini_EQ.xml")
    )
    assert eq_diff == [
        "-\t\t<cim:ACLineSegment.r>7.056</cim:ACLineSegment.r>",
        "+\t\t<cim:ACLineSegment.r>0.123</cim:ACLineSegment.r>",
        '-\t<cim:Breaker rdf:ID="_4a000000-0000-4000-8000-000000000001">',
        "-\t\t<cim:IdentifiedObject.mRID>4a000000-0000-4000-8000-000000000001"
        + "</cim:IdentifiedObject.mRID>",
        "-\t\t<cim:IdentifiedObject.name>BRK-1</cim:IdentifiedObject.name>",
        "-\t\t<cim:Switch.normalOpen>false</cim:Switch.normalOpen>",
        "-\t</cim:Breaker>",
    ]
    ssh_diff = line_diff(
        text_of(sources["mini_SSH.xml"].path), text_of(target / "mini_SSH.xml")
    )
    assert ssh_diff == [
        "-\t\t<cim:Equipment.inService>true</cim:Equipment.inService>",
        "+\t\t<cim:Equipment.inService>false</cim:Equipment.inService>",
        '-\t<cim:Breaker rdf:about="#_4a000000-0000-4000-8000-000000000001">',
        "-\t\t<cim:Equipment.inService>true</cim:Equipment.inService>",
        "-\t\t<cim:Switch.open>false</cim:Switch.open>",
        "-\t</cim:Breaker>",
    ]
    tp = sources["mini_TP.xml"].path
    assert (target / "mini_TP.xml").read_bytes() == tp.read_bytes()
    assert not any(file.rewritten for file in report.files.values())

    for source in sources.values():
        file = report.files[source.path]
        written = as_written(load_cimxml_graph(file.target)) - as_written(source.header)
        expected = (as_written(source.triples) - set(file.removed)) | set(file.added)
        assert written == expected, source.path.name


def test_a_created_object_is_patched_in_as_new_blocks(exchange):
    repo, target = exchange
    line = repo.from_uri(LINE)
    terminal = repo.L.Terminal(
        name="LINE-1 T3", sequenceNumber=3, ConductingEquipment=line
    )
    repo.commit()

    report = repo.export(target)

    eq = next(s for s in repo.db.sources if s.path.name == "mini_EQ.xml")
    diff = line_diff(text_of(eq.path), text_of(target / "mini_EQ.xml"))
    assert all(change.startswith("+") for change in diff)
    uuid = terminal.uri.removeprefix("urn:uuid:")
    assert diff[0] == f'+\t<cim:Terminal rdf:ID="_{uuid}">'
    assert diff[-1] == "+\t</cim:Terminal>"
    assert not report.files[eq.path].rewritten


def test_a_file_that_cannot_be_patched_is_rewritten_with_a_warning(
    tmp_path, captured_warnings
):
    instances, vocabularies = copy_mini(tmp_path / "source")
    multiline_variant(instances[0], instances[0])
    repo = mini_repository(mini_backend(files=instances, ontology=vocabularies))
    repo.from_uri(LINE).r = 0.5
    repo.commit()

    report = repo.export(tmp_path / "out")

    eq = report.files[instances[0]]
    assert eq.rewritten is True
    assert any("mini_EQ.xml" in message for message in captured_warnings)
    assert (URIRef(LINE), cim("ACLineSegment.r"), Literal("0.5")) in set(
        load_cimxml_graph(eq.target)
    )
    assert not report.files[instances[1]].rewritten


def test_strict_refuses_a_file_that_cannot_be_patched(tmp_path):
    from lazycim.cimxml_text import Unpatchable

    instances, vocabularies = copy_mini(tmp_path / "source")
    multiline_variant(instances[0], instances[0])
    repo = mini_repository(mini_backend(files=instances, ontology=vocabularies))

    with pytest.raises(Unpatchable, match="line"):
        repo.export(tmp_path / "out", strict=True)


def test_rewrite_mode_rewrites_every_file(exchange):
    repo, target = exchange

    report = repo.export(target, mode="rewrite")

    assert all(file.rewritten for file in report.files.values())


def test_export_hands_every_option_to_the_exporter(exchange, monkeypatch):
    repo, target = exchange
    seen = {}

    def record(backend, target_dir, **options):
        seen.update(backend=backend, target_dir=target_dir, **options)
        return "report"

    monkeypatch.setattr("lazycim.repository.export_files", record)
    route = object()
    clock = object()

    report = repo.export(
        target,
        mode="rewrite",
        strict=True,
        bump_header=True,
        precedence=("SSH", "EQ"),
        route=route,
        overwrite=True,
        clock=clock,
        create_missing_profiles=True,
    )

    assert report == "report"
    assert seen == {
        "backend": repo.db,
        "target_dir": target,
        "mode": "rewrite",
        "strict": True,
        "bump_header": True,
        "precedence": ("SSH", "EQ"),
        "route": route,
        "overwrite": True,
        "clock": clock,
        "create_missing_profiles": True,
    }


def test_export_defaults_are_the_conservative_ones(exchange, monkeypatch):
    repo, target = exchange
    seen = {}
    monkeypatch.setattr(
        "lazycim.repository.export_files",
        lambda backend, target_dir, **options: seen.update(options),
    )

    repo.export(target)

    assert seen == {
        "mode": "patch",
        "strict": False,
        "bump_header": False,
        "precedence": DEFAULT_PRECEDENCE,
        "route": None,
        "overwrite": False,
        "clock": None,
        "create_missing_profiles": False,
    }


# ======================================================
# Network Code files beside the grid
# ======================================================


@pytest.fixture
def nc_exchange(tmp_path):
    """The mini exchange plus the CO file, each under a private copy."""
    import shutil

    from ..fixtures.nc_mini import CO_DESCRIPTOR, CO_FILE, CO_VOCABULARY, nc_backend

    instances, vocabularies = copy_mini(tmp_path / "source")
    extra = [
        Path(shutil.copy2(path, tmp_path / "source"))
        for path in (CO_FILE, CO_VOCABULARY, CO_DESCRIPTOR)
    ]
    backend = nc_backend(
        files=[*instances, extra[0]], ontology=[*vocabularies, *extra[1:]]
    )
    return mini_repository(backend), tmp_path / "out"


def test_an_unedited_network_code_file_is_written_back_byte_identical(nc_exchange):
    repo, target = nc_exchange

    report = repo.export(target)

    co = next(path for path in report.files if path.name == "mini_CO.xml")
    assert report.files[co].rewritten is False
    assert (target / "mini_CO.xml").read_bytes() == co.read_bytes()


def test_a_network_code_file_can_be_rewritten_whole(nc_exchange):
    repo, target = nc_exchange

    repo.export(target, mode="rewrite")

    written = load_cimxml_graph(target / "mini_CO.xml")
    dataset = URIRef("http://www.w3.org/ns/dcat#Dataset")
    assert len(set(written.subjects(URIRef(RDF_TYPE), dataset))) == 1


def test_a_new_contingency_element_is_patched_into_the_co_file(nc_exchange):
    from ..fixtures.nc_mini import CONTINGENCY, CU

    repo, target = nc_exchange
    repo.L.ContingencyEquipment(
        namespace=CU,
        name="LINE-1 again",
        Contingency=repo.from_uri(CONTINGENCY),
        Equipment=repo.from_uri(LINE),
    )
    repo.commit()

    report = repo.export(target)

    changed = {f.source.name: f for f in report.changed}
    assert set(changed) == {"mini_CO.xml"}
    assert changed["mini_CO.xml"].rewritten is False
    text = (target / "mini_CO.xml").read_text(encoding="utf-8")
    assert text.count("<cim:ContingencyEquipment ") == 2
    assert "LINE-1 again" in text


def test_a_bumped_network_code_file_gets_a_new_dcat_identity(nc_exchange):
    from ..fixtures.nc_mini import CO_HEADER

    repo, target = nc_exchange

    repo.export(target, bump_header=True)

    text = (target / "mini_CO.xml").read_text(encoding="utf-8")
    assert f'<dcat:previousVersion rdf:resource="{CO_HEADER}"/>' in text
    assert "<dcat:version>1.0.1</dcat:version>" in text
    assert "md:" not in text


def test_an_object_created_in_a_namespace_is_typed_in_it(nc_exchange):
    from ..fixtures.nc_mini import CU, NC

    repo, _target = nc_exchange
    element = repo.L.ContingencyEquipment(namespace=CU, name="typed in CU")
    contingency = repo.L.OrdinaryContingency(namespace=NC, name="typed in NC")
    repo.commit()

    graph = repo.db.graph
    assert (
        URIRef(element.uri),
        URIRef(RDF_TYPE),
        URIRef(f"{CU}ContingencyEquipment"),
    ) in graph
    assert (
        URIRef(contingency.uri),
        URIRef(RDF_TYPE),
        URIRef(f"{NC}OrdinaryContingency"),
    ) in graph
    assert not list(
        graph.triples(
            (URIRef(element.uri), URIRef(RDF_TYPE), cim("ContingencyEquipment"))
        )
    )
    # IdentifiedObject lives in the cim namespace, not in nc: the mRID is still stated.
    mrid = URIRef(f"{CU}IdentifiedObject.mRID")
    assert (URIRef(contingency.uri), mrid, None) in graph


def test_a_loaded_object_in_another_namespace_can_be_edited(nc_exchange):
    from ..fixtures.nc_mini import CONTINGENCY_EQUIPMENT, CU

    repo, target = nc_exchange
    element = repo.from_uri(CONTINGENCY_EQUIPMENT)

    element.name = "LINE-1 out, reviewed"
    repo.commit()

    graph = repo.db.graph
    name = URIRef(f"{CU}IdentifiedObject.name")
    assert set(graph.objects(URIRef(CONTINGENCY_EQUIPMENT), name)) == {
        Literal("LINE-1 out, reviewed")
    }
    report = repo.export(target)
    assert [f.source.name for f in report.changed] == ["mini_CO.xml"]


def test_an_edited_network_code_value_leaves_one_statement_to_export(nc_exchange):
    """Pinned before the write path changes: an edit may not leave two values."""
    from ..fixtures.nc_mini import CONTINGENCY_EQUIPMENT, CU

    repo, target = nc_exchange
    repo.from_uri(CONTINGENCY_EQUIPMENT).name = "once"
    repo.commit()
    repo.from_uri(CONTINGENCY_EQUIPMENT).name = "twice"
    repo.commit()

    repo.export(target)

    written = load_cimxml_graph(target / "mini_CO.xml")
    name = URIRef(f"{CU}IdentifiedObject.name")
    assert set(written.objects(URIRef(CONTINGENCY_EQUIPMENT), name)) == {
        Literal("twice")
    }


def test_a_network_code_object_stated_in_the_wrong_namespace_cannot_be_routed(
    nc_exchange,
):
    """What a write path that retyped NC objects as ``cim:`` would hand to export."""
    from lazycim.export import UnroutableTriplesError

    from ..fixtures.nc_mini import CONTINGENCY_EQUIPMENT

    repo, target = nc_exchange
    repo.db.graph.add(
        (
            URIRef(CONTINGENCY_EQUIPMENT),
            URIRef(f"{CIM}IdentifiedObject.name"),
            Literal("in the wrong namespace"),
        )
    )

    with pytest.raises(UnroutableTriplesError):
        repo.export(target)
