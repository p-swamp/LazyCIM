"""Nordic44 loaded into one graph, edited, and written back as its five files.

This is the acceptance test for profile export: the files that come out must
be the files that went in, except for exactly the statements that were edited.
"""

from __future__ import annotations

import pytest
from rdflib import Literal, URIRef

from lazycim import L
from lazycim._corpora import CGMES_DEMO_FILES
from lazycim._corpora import cgmes_rdfs_files as fetch_rdfs

from ..fixtures.corpora import CACHE_DIR, CorpusUnavailable, nordic44_files

pytestmark = pytest.mark.integration

CIM = "http://iec.ch/TC57/CIM100#"
MD = "http://iec.ch/TC57/61970-552/ModelDescription/1#"
NAMES = {
    "Nordic44-HV_EQ.xml",
    "Nordic44-HV_GL.xml",
    "Nordic44-HV_SSH.xml",
    "Nordic44-HV_SV.xml",
    "Nordic44-HV_TP.xml",
}


def cim(name: str) -> URIRef:
    return URIRef(f"{CIM}{name}")


def as_written(graph) -> set:
    """Statements as CIM/XML carries them: literals without datatypes."""
    return {
        (s, p, Literal(str(o)) if isinstance(o, Literal) else o) for s, p, o in graph
    }


@pytest.fixture
def nordic44(tmp_path):
    """A fresh repository over Nordic44, with the Operation vocabulary too."""
    pytest.importorskip("kgraphpy", reason="needs the 'kgraphpy' extra")
    from lazycim import CIMRepository, KGraphPyBackend

    try:
        files = nordic44_files()
        vocabularies = fetch_rdfs(CACHE_DIR, CGMES_DEMO_FILES)
    except CorpusUnavailable as error:
        pytest.skip(f"corpus unavailable: {error}")

    backend = KGraphPyBackend(
        "nordic44",
        files=[str(path) for path in files],
        ontology=[str(path) for path in vocabularies],
    )
    return CIMRepository(backend, default_namespace=CIM), tmp_path / "out"


def instance_sources(repo):
    return {s.path.name: s for s in repo.db.sources if s.kind == "instance"}


def written(report, name: str):
    from kgraphpy.utilities import load_cimxml_graph

    file = next(f for path, f in report.files.items() if path.name == name)
    return file, as_written(load_cimxml_graph(file.target))


def a_line_with_state(repo):
    """A line that states both its resistance (EQ) and inService (SSH)."""
    for line in repo.query(L.ACLineSegments).all():
        if line.r is not None and line.inService is not None:
            return line
    raise AssertionError("Nordic44 has no line with both r and inService")


# ======================================================
# Stage 1: graph-level write-back
# ======================================================


def test_an_unedited_export_reproduces_every_file(nordic44):
    repo, target = nordic44

    report = repo.export(target, mode="rewrite")

    assert {path.name for path in report.files} == NAMES
    assert report.changed == []
    for name, source in instance_sources(repo).items():
        _file, statements = written(report, name)
        expected = as_written(source.triples) | as_written(source.header)
        assert statements == expected, name


def test_an_edit_changes_exactly_its_own_statements(nordic44):
    repo, target = nordic44
    line = a_line_with_state(repo)
    old_r, old_in_service = line.r, line.inService
    line.r = 0.123
    line.inService = not old_in_service
    repo.commit()

    report = repo.export(target, mode="rewrite")

    subject = URIRef(line.uri)
    eq, eq_statements = written(report, "Nordic44-HV_EQ.xml")
    assert set(eq.added) == {(subject, cim("ACLineSegment.r"), Literal("0.123"))}
    assert {(s, p) for s, p, _o in eq.removed} == {(subject, cim("ACLineSegment.r"))}
    assert float(next(iter(eq.removed))[2]) == pytest.approx(old_r)

    ssh, _ = written(report, "Nordic44-HV_SSH.xml")
    flipped = "false" if old_in_service else "true"
    assert set(ssh.added) == {(subject, cim("Equipment.inService"), Literal(flipped))}
    assert len(ssh.removed) == 1

    assert [f.source.name for f in report.changed] == [
        "Nordic44-HV_EQ.xml",
        "Nordic44-HV_SSH.xml",
    ]
    sources = instance_sources(repo)
    for name in NAMES:
        file, statements = written(report, name)
        source = sources[name]
        expected = (
            (as_written(source.triples) - set(file.removed))
            | set(file.added)
            | as_written(source.header)
        )
        assert statements == expected, name
    assert (subject, cim("ACLineSegment.r"), Literal("0.123")) in eq_statements


def test_an_object_of_a_profile_without_a_file_is_refused(nordic44):
    from lazycim.export import UnroutableTriplesError

    repo, target = nordic44
    line = a_line_with_state(repo)
    repo.L.Analog(name="PMU", PowerSystemResource=line)
    repo.commit()

    with pytest.raises(UnroutableTriplesError, match=r"Analog|PMU"):
        repo.export(target, mode="rewrite")
    assert not target.exists()


def test_a_route_hook_can_file_it_anyway(nordic44):
    repo, target = nordic44
    line = a_line_with_state(repo)
    analog = repo.L.Analog(name="PMU", PowerSystemResource=line)
    repo.commit()
    eq_path = instance_sources(repo)["Nordic44-HV_EQ.xml"].path

    report = repo.export(target, mode="rewrite", route=lambda t, c: eq_path)

    eq, statements = written(report, "Nordic44-HV_EQ.xml")
    subject = URIRef(analog.uri)
    assert (
        subject,
        URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
        cim("Analog"),
    ) in statements
    assert (subject, cim("IdentifiedObject.name"), Literal("PMU")) in statements
    assert {s for s, _p, _o in eq.added} == {subject}


def test_a_bumped_export_is_a_consistent_new_model_set(nordic44):
    repo, target = nordic44

    report = repo.export(target, mode="rewrite", bump_header=True)

    old = {s.header_subject for s in instance_sources(repo).values()}
    new = {}
    dependencies = {}
    for name in NAMES:
        _file, statements = written(report, name)
        (subject,) = {s for s, p, o in statements if o == URIRef(f"{MD}FullModel")}
        new[name] = subject
        dependencies[name] = {
            o for s, p, o in statements if p == URIRef(f"{MD}Model.DependentOn")
        }
        supersedes = {
            o for s, p, o in statements if p == URIRef(f"{MD}Model.Supersedes")
        }
        assert len(supersedes) == 1, name
        assert supersedes <= old, name
    assert not old & set(new.values())
    for name, targets in dependencies.items():
        assert targets <= set(new.values()), name
    assert dependencies["Nordic44-HV_SSH.xml"] == {new["Nordic44-HV_EQ.xml"]}
