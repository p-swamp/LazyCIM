"""The model headers written back with each file.

A header describes the file, not the grid. By default it is written back as
read; ``bump=True`` makes every exported file a new model version that
supersedes the one loaded, with its dependencies pointing at the new versions.
"""

from datetime import UTC, datetime, timedelta, timezone
from itertools import count

import pytest
from rdflib import Literal, URIRef
from rdflib.compare import isomorphic

pytest.importorskip("kgraphpy", reason="the mini exchange loads through kgraphpy")

from lazycim.export import plan_headers

from ..fixtures.cgmes_mini import EQ_HEADER, MD, SSH_HEADER, TP_HEADER, mini_backend

NOW = datetime(2026, 9, 28, 12, 30, 0, tzinfo=UTC)


def md(name: str) -> URIRef:
    return URIRef(f"{MD}{name}")


@pytest.fixture
def instances():
    return [s for s in mini_backend().sources if s.kind == "instance"]


def sequential_ids():
    numbers = count(1)
    return lambda: f"0f000000-0000-4000-8000-{next(numbers):012d}"


def by_name(headers):
    return {source.path.name: graph for source, graph in headers.items()}


def test_headers_are_written_back_as_read_by_default(instances):
    headers = plan_headers(instances)

    for source in instances:
        assert isomorphic(headers[source], source.header), source.path.name


def test_a_bumped_header_is_a_new_model_superseding_the_old(instances):
    headers = by_name(
        plan_headers(instances, bump=True, clock=lambda: NOW, new_id=sequential_ids())
    )

    eq = headers["mini_EQ.xml"]
    new = URIRef("urn:uuid:0f000000-0000-4000-8000-000000000001")
    assert set(eq.subjects()) == {new}
    assert eq.value(new, md("Model.Supersedes")) == URIRef(EQ_HEADER)
    assert eq.value(new, md("Model.created")) == Literal("2026-09-28T12:30:00Z")
    assert eq.value(new, md("Model.version")) == Literal("2")
    assert eq.value(new, md("Model.scenarioTime")) == Literal("2014-12-31T23:00:00Z")
    assert len(list(eq.objects(new, md("Model.created")))) == 1


def test_a_zero_padded_version_keeps_its_width(instances):
    # MicroGrid numbers its versions "001"; the next one is "002", not "2".
    eq = instances[0]
    eq.header.set((URIRef(EQ_HEADER), md("Model.version"), Literal("001")))

    headers = by_name(plan_headers(instances, bump=True, clock=lambda: NOW))

    assert set(headers["mini_EQ.xml"].objects(None, md("Model.version"))) == {
        Literal("002")
    }


def test_a_version_that_is_not_a_number_is_left_alone(instances):
    eq = instances[0]
    eq.header.set((URIRef(EQ_HEADER), md("Model.version"), Literal("2024-rev-A")))

    headers = by_name(plan_headers(instances, bump=True, clock=lambda: NOW))

    assert set(headers["mini_EQ.xml"].objects(None, md("Model.version"))) == {
        Literal("2024-rev-A")
    }


def test_dependencies_follow_the_exported_models_to_their_new_ids(instances):
    headers = by_name(
        plan_headers(instances, bump=True, clock=lambda: NOW, new_id=sequential_ids())
    )

    new_eq = URIRef("urn:uuid:0f000000-0000-4000-8000-000000000001")
    for name in ("mini_SSH.xml", "mini_TP.xml"):
        assert set(headers[name].objects(None, md("Model.DependentOn"))) == {new_eq}, (
            name
        )


def test_a_dependency_outside_the_export_is_kept(instances):
    boundary = URIRef("urn:uuid:0b000000-0000-4000-8000-000000000001")
    ssh = instances[1]
    ssh.header.add((URIRef(SSH_HEADER), md("Model.DependentOn"), boundary))

    headers = by_name(plan_headers(instances, bump=True, clock=lambda: NOW))

    assert boundary in set(
        headers["mini_SSH.xml"].objects(None, md("Model.DependentOn"))
    )


def test_a_bumped_export_gives_every_file_a_distinct_new_id(instances):
    headers = plan_headers(instances, bump=True, clock=lambda: NOW)

    subjects = [next(iter(set(graph.subjects()))) for graph in headers.values()]
    assert len(set(subjects)) == 3
    assert not {URIRef(EQ_HEADER), URIRef(SSH_HEADER), URIRef(TP_HEADER)} & set(
        subjects
    )


def test_a_file_without_a_header_keeps_none_when_bumped(instances):
    from lazycim.export import SourceFile

    headless = SourceFile(
        path=instances[0].path, kind="instance", triples=instances[0].triples
    )

    headers = plan_headers([headless, *instances[1:]], bump=True, clock=lambda: NOW)

    assert len(headers[headless]) == 0
    assert set(headers) == {headless, *instances[1:]}
    for source in instances[1:]:
        assert md("Model.Supersedes") in {p for _s, p, _o in headers[source]}


def test_a_bumped_header_is_stamped_now_by_default(instances):
    before = datetime.now(UTC).replace(microsecond=0)
    headers = plan_headers(instances, bump=True)
    after = datetime.now(UTC)

    (created,) = set(headers[instances[0]].objects(None, md("Model.created")))
    stamped = datetime.strptime(str(created), "%Y-%m-%dT%H:%M:%SZ").replace(tzinfo=UTC)
    assert before <= stamped <= after


def test_a_clock_in_another_zone_is_written_as_utc(instances):
    local = datetime(2026, 9, 28, 17, 30, 0, tzinfo=timezone(timedelta(hours=5)))

    headers = plan_headers(instances, bump=True, clock=lambda: local)

    assert set(headers[instances[0]].objects(None, md("Model.created"))) == {
        Literal("2026-09-28T12:30:00Z")
    }


def test_a_statement_about_another_subject_keeps_that_subject(instances):
    other = URIRef("urn:uuid:0c000000-0000-4000-8000-000000000001")
    instances[0].header.add((other, md("Model.version"), Literal("kept")))

    headers = plan_headers(instances, bump=True, clock=lambda: NOW)

    assert (other, md("Model.version"), Literal("kept")) in headers[instances[0]]
