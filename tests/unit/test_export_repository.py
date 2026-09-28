"""CIMRepository.export: an edited exchange written back as its own files."""

import hashlib

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.compare import isomorphic

pytest.importorskip("kgraphpy", reason="profile export writes through kgraphpy")

from kgraphpy.utilities import load_cimxml_graph

from lazycim import CIMRepository
from lazycim.export import (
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
)

INSTANCE_NAMES = {"mini_EQ.xml", "mini_SSH.xml", "mini_TP.xml"}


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

    with pytest.raises(PendingChangesError, match="commit"):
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
