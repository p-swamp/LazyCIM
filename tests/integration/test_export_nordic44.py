"""Nordic44 loaded into one graph, edited, and written back as its five files.

This is the acceptance test for profile export: the files that come out must
be the files that went in, except for exactly the statements that were edited.
"""

from __future__ import annotations

import difflib

import pytest
from rdflib import Literal, URIRef

from lazycim import L
from lazycim._corpora import CGMES_DEMO_FILES
from lazycim._corpora import cgmes_rdfs_files as fetch_rdfs
from lazycim.constants import MD_FULL_MODEL, RDF_TYPE

from ..fixtures.corpora import CACHE_DIR, CorpusUnavailable, nordic44_files

pytestmark = pytest.mark.integration

CIM = "http://iec.ch/TC57/CIM100#"
MD = "http://iec.ch/TC57/61970-552/ModelDescription/1#"
NAMES = {
    "Nordic44-HV_DL.xml",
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


def test_export_can_create_a_missing_profile_file(nordic44):
    repo, target = nordic44
    line = a_line_with_state(repo)
    analog = repo.L.Analog(name="PMU", PowerSystemResource=line)
    repo.commit()

    report = repo.export(target, create_missing_profiles=True)

    output = target / "Nordic44-HV_OP.xml"
    assert output.exists()
    _file, op_file = written(report, "Nordic44-HV_OP.xml")
    analog_uri = URIRef(analog.uri)
    header_subject = next(
        subject
        for subject, predicate, obj in op_file
        if predicate == URIRef(RDF_TYPE) and obj == URIRef(MD_FULL_MODEL)
    )
    operation = next(
        source
        for source in repo.db.sources
        if source.kind == "vocabulary" and source.keyword == "OP"
    )
    profile_iri = next(iter(operation.profiles))

    assert (
        header_subject,
        URIRef(f"{MD}Model.profile"),
        Literal(profile_iri),
    ) in op_file
    assert (analog_uri, URIRef(RDF_TYPE), cim("Analog")) in op_file
    assert any(
        subject == analog_uri and predicate != URIRef(RDF_TYPE)
        for subject, predicate, _ in op_file
    )
    assert {file.target.name for file in report.files.values()} == NAMES | {
        "Nordic44-HV_OP.xml"
    }
    assert any(file.target == output for file in report.changed)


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


# ======================================================
# Stage 2: line-level write-back (the default)
# ======================================================


def line_diff(before: bytes, after: bytes) -> list[str]:
    """The changed lines only, marked '-' or '+'."""
    return [
        line
        for line in difflib.unified_diff(
            before.decode("utf-8").splitlines(),
            after.decode("utf-8").splitlines(),
            lineterm="",
            n=0,
        )
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]


def diffs(repo, report) -> dict[str, list[str]]:
    return {
        source.path.name: line_diff(
            source.path.read_bytes(), report.files[source.path].target.read_bytes()
        )
        for source in instance_sources(repo).values()
    }


def test_an_unedited_patched_export_is_byte_identical(nordic44):
    repo, target = nordic44

    report = repo.export(target)

    for name, source in instance_sources(repo).items():
        assert (target / name).read_bytes() == source.path.read_bytes(), name
        assert report.files[source.path].rewritten is False, name


def test_a_patched_edit_changes_exactly_one_line_per_statement(nordic44):
    repo, target = nordic44
    line = a_line_with_state(repo)
    old_in_service = line.inService
    line.r = 0.123
    line.inService = not old_in_service
    repo.commit()

    report = repo.export(target)

    changed = diffs(repo, report)
    assert len(changed["Nordic44-HV_EQ.xml"]) == 2
    assert changed["Nordic44-HV_EQ.xml"][0].startswith("-\t\t<cim:ACLineSegment.r>")
    assert changed["Nordic44-HV_EQ.xml"][1] == (
        "+\t\t<cim:ACLineSegment.r>0.123</cim:ACLineSegment.r>"
    )
    flipped = "false" if old_in_service else "true"
    assert changed["Nordic44-HV_SSH.xml"] == [
        f"-\t\t<cim:Equipment.inService>{str(old_in_service).lower()}</cim:Equipment.inService>",
        f"+\t\t<cim:Equipment.inService>{flipped}</cim:Equipment.inService>",
    ]
    for name in ("Nordic44-HV_TP.xml", "Nordic44-HV_SV.xml", "Nordic44-HV_GL.xml"):
        assert changed[name] == [], name

    for name, source in instance_sources(repo).items():
        file, statements = written(report, name)
        expected = (
            (as_written(source.triples) - set(file.removed))
            | set(file.added)
            | as_written(source.header)
        )
        assert statements == expected, name


def test_created_and_deleted_objects_only_add_and_remove_lines(nordic44):
    repo, target = nordic44
    created = repo.L.Breaker(name="BRK-NEW", normalOpen=False, open=True)
    doomed = repo.query(L.Breakers).first()
    doomed_uri = doomed.uri
    doomed.delete()
    repo.commit()

    report = repo.export(target)

    changed = diffs(repo, report)
    uuid = created.uri.removeprefix("urn:uuid:")
    eq_added = [c for c in changed["Nordic44-HV_EQ.xml"] if c.startswith("+")]
    ssh_added = [c for c in changed["Nordic44-HV_SSH.xml"] if c.startswith("+")]
    # The only lines added anywhere are the new breaker's block in EQ and SSH.
    assert eq_added[0] == f'+\t<cim:Breaker rdf:ID="_{uuid}">'
    assert ssh_added[0] == f'+\t<cim:Breaker rdf:about="#_{uuid}">'
    for added in (eq_added, ssh_added):
        assert added[-1] == "+\t</cim:Breaker>"
        assert all(line.startswith("+\t\t<cim:") for line in added[1:-1])
    for name in ("Nordic44-HV_TP.xml", "Nordic44-HV_SV.xml", "Nordic44-HV_GL.xml"):
        assert not [c for c in changed[name] if c.startswith("+")], name
    # And every removed line is gone for the deleted breaker, never the new one.
    doomed_id = doomed_uri.removeprefix("urn:uuid:")
    assert any(doomed_id in c for c in changed["Nordic44-HV_EQ.xml"])
    for name, lines in changed.items():
        assert not any(uuid in c for c in lines if c.startswith("-")), name

    for name, source in instance_sources(repo).items():
        file, statements = written(report, name)
        assert not file.rewritten, name
        expected = (
            (as_written(source.triples) - set(file.removed))
            | set(file.added)
            | as_written(source.header)
        )
        assert statements == expected, name
        assert not any(URIRef(doomed_uri) in (s, o) for s, _p, o in statements), name


def test_a_bumped_patched_export_changes_only_header_lines(nordic44):
    repo, target = nordic44

    report = repo.export(target, bump_header=True)

    for name, source in instance_sources(repo).items():
        text = source.path.read_bytes().decode("utf-8").splitlines()
        header_end = next(
            i for i, line in enumerate(text) if line.strip() == "</md:FullModel>"
        )
        changed = line_diff(
            source.path.read_bytes(), report.files[source.path].target.read_bytes()
        )
        assert changed, name
        assert all("md:" in change or change[1:].strip() == "" for change in changed), (
            name
        )
        written_text = report.files[source.path].target.read_bytes().decode("utf-8")
        assert written_text.splitlines()[header_end + 2 :] == text[header_end + 1 :], (
            name
        )
