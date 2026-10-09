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


# ======================================================
# W3C headers
#
# A Network Code file's dcat:Dataset is bumped in its own vocabulary: DCAT and
# Dublin Core terms, never md: ones.
# ======================================================

DCAT = "http://www.w3.org/ns/dcat#"
DCTERMS = "http://purl.org/dc/terms/"


@pytest.fixture
def nc_instances():
    from ..fixtures.nc_mini import nc_backend

    return [s for s in nc_backend().sources if s.kind == "instance"]


def test_a_bumped_dcat_header_stays_dcat(nc_instances):
    from ..fixtures.nc_mini import CO_HEADER

    headers = by_name(
        plan_headers(
            nc_instances, bump=True, clock=lambda: NOW, new_id=sequential_ids()
        )
    )

    co = headers["mini_CO.xml"]
    (new,) = set(co.subjects())
    assert new != URIRef(CO_HEADER)
    assert co.value(new, URIRef(f"{DCAT}previousVersion")) == URIRef(CO_HEADER)
    assert co.value(new, URIRef(f"{DCTERMS}issued")) == Literal("2026-09-28T12:30:00Z")
    assert len(list(co.objects(new, URIRef(f"{DCTERMS}issued")))) == 1
    assert not [p for p in co.predicates() if str(p).startswith(MD)]


def test_a_dotted_version_moves_its_last_number(nc_instances):
    headers = by_name(plan_headers(nc_instances, bump=True, clock=lambda: NOW))

    assert set(headers["mini_CO.xml"].objects(None, URIRef(f"{DCAT}version"))) == {
        Literal("1.0.1")
    }


def test_a_dcat_requirement_follows_the_exported_model(nc_instances):
    headers = by_name(
        plan_headers(
            nc_instances, bump=True, clock=lambda: NOW, new_id=sequential_ids()
        )
    )

    new_eq = next(iter(set(headers["mini_EQ.xml"].subjects())))
    assert set(headers["mini_CO.xml"].objects(None, URIRef(f"{DCTERMS}requires"))) == {
        new_eq
    }


def test_md_headers_are_still_bumped_in_md_beside_a_dcat_one(nc_instances):
    headers = by_name(plan_headers(nc_instances, bump=True, clock=lambda: NOW))

    eq = headers["mini_EQ.xml"]
    assert set(eq.objects(None, md("Model.Supersedes"))) == {URIRef(EQ_HEADER)}
    assert not [p for p in eq.predicates() if str(p).startswith((DCAT, DCTERMS))]


# ======================================================
# The header of a file export creates
# ======================================================

RDF_TYPE = URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")


def test_a_new_file_without_a_template_gets_a_w3c_header(tmp_path):
    from lazycim.export import _new_profile_source

    from ..fixtures.nc_mini import CO_VOCABULARY_IRI

    source = _new_profile_source(
        tmp_path / "x_CO.xml", CO_VOCABULARY_IRI, "CO", None, clock=lambda: NOW
    )

    subject = source.header_subject
    assert (subject, RDF_TYPE, URIRef(f"{DCAT}Dataset")) in source.header
    assert source.header.value(subject, URIRef(f"{DCTERMS}conformsTo")) == URIRef(
        CO_VOCABULARY_IRI
    )
    assert source.header.value(subject, URIRef(f"{DCTERMS}issued")) == Literal(
        "2026-09-28T12:30:00Z"
    )
    assert not [p for p in source.header.predicates() if str(p).startswith(MD)]


@pytest.mark.parametrize(
    ("template_name", "header_type"),
    [("mini_CO.xml", f"{DCAT}Dataset"), ("mini_EQ.xml", f"{MD}FullModel")],
)
def test_a_new_file_follows_its_templates_vocabulary(
    nc_instances, tmp_path, template_name, header_type
):
    from lazycim.export import _new_profile_source

    template = next(s for s in nc_instances if s.path.name == template_name)

    source = _new_profile_source(
        tmp_path / "x_OP.xml",
        "http://example.org/OP/1.0",
        "OP",
        template,
        clock=lambda: NOW,
    )

    types = set(source.header.objects(source.header_subject, RDF_TYPE))
    assert types == {URIRef(header_type)}
    assert source.header_subject != template.header_subject
