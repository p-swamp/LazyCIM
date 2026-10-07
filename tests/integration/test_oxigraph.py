"""Nordic44 in Oxigraph, one named graph per profile: query, edit, export.

The embedded store runs wherever pyoxigraph is installed. The server flows need
one running: set ``OXIGRAPH_URL`` (CI starts the pinned image as a service) and
they run against it, otherwise they skip.
"""

from __future__ import annotations

import os
import uuid

import pytest
from rdflib import Literal, URIRef

from lazycim import CIMRepository, L
from lazycim.demo import CIM100, load_nordic44

from ..fixtures.corpora import CorpusUnavailable, nordic44_files

pytestmark = pytest.mark.integration

pytest.importorskip("pyoxigraph", reason="needs the 'oxigraph' extra")

NAMES = {
    "Nordic44-HV_DL.xml",
    "Nordic44-HV_EQ.xml",
    "Nordic44-HV_GL.xml",
    "Nordic44-HV_SSH.xml",
    "Nordic44-HV_SV.xml",
    "Nordic44-HV_TP.xml",
}
OPEN = URIRef(f"{CIM100}Switch.open")


def as_written(graph) -> set:
    """Statements as CIM/XML carries them: literals without datatypes."""
    return {
        (s, p, Literal(str(o)) if isinstance(o, Literal) else o) for s, p, o in graph
    }


@pytest.fixture(scope="module")
def corpus():
    try:
        return nordic44_files()
    except CorpusUnavailable as error:
        pytest.skip(f"Nordic44 unavailable: {error}")


@pytest.fixture
def repo(corpus) -> CIMRepository:
    try:
        return load_nordic44(backend="oxigraph")
    except CorpusUnavailable as error:
        pytest.skip(f"corpus unavailable: {error}")


def test_every_profile_of_nordic44_has_a_graph_of_its_own(repo):
    names = repo.db.graph_names()

    for keyword in ("EQ", "GL", "SSH", "SV", "TP"):
        assert f"cgmes:model:{keyword}" in names
        assert f"cgmes:schema:{keyword}" in names


def test_the_whole_network_is_read_through_the_layout(repo):
    assert repo.query(L.ACLineSegments).count() == 68
    assert len(repo.query(L.ACLineSegments).all()) == 68
    assert len(repo.query(L.Breakers).all()) == 29


def test_a_breaker_flipped_stays_one_value_in_its_ssh_graph(repo):
    breaker = repo.query(L.Breakers).first()
    before = breaker.open

    breaker.open = not before
    repo.commit()

    graph = repo.db.execute(
        f"SELECT ?g ?o WHERE {{ GRAPH ?g {{ <{breaker.uri}> <{OPEN}> ?o }} }}"
    )["results"]["bindings"]
    assert [row["g"]["value"] for row in graph] == ["cgmes:model:SSH"]
    assert [row["o"]["value"] for row in graph] == [str(not before).lower()]


def test_an_exported_model_is_the_exchange_that_was_loaded_but_for_the_edit(
    repo, corpus, tmp_path
):
    pytest.importorskip("kgraphpy", reason="export writes through kgraphpy")
    breaker = repo.query(L.Breakers).first()
    breaker.open = not breaker.open
    repo.commit()

    report = repo.export(tmp_path)

    assert {path.name for path in tmp_path.iterdir()} == NAMES
    assert [changed.source.name for changed in report.changed] == [
        "Nordic44-HV_SSH.xml"
    ]
    for original in corpus:
        if original.name == "Nordic44-HV_SSH.xml":
            continue
        assert (tmp_path / original.name).read_bytes() == original.read_bytes()


def test_a_store_that_remembers_no_file_still_exports_every_profile(
    repo, corpus, tmp_path
):
    pytest.importorskip("kgraphpy", reason="export writes through kgraphpy")
    from kgraphpy.utilities import load_cimxml_graph

    repo.db.forget_loaded_files()

    repo.export(tmp_path)

    written = {path.name.rsplit("_", 1)[-1]: path for path in tmp_path.iterdir()}
    assert set(written) == {"DL.xml", "EQ.xml", "GL.xml", "SSH.xml", "SV.xml", "TP.xml"}
    for original in corpus:
        keyword = original.stem.rsplit("_", 1)[-1]
        assert as_written(load_cimxml_graph(written[f"{keyword}.xml"])) == as_written(
            load_cimxml_graph(original)
        ), keyword


# ======================================================
# Against a running server
# ======================================================


@pytest.fixture
def server(corpus):
    url = os.environ.get("OXIGRAPH_URL")
    if not url:
        pytest.skip("set OXIGRAPH_URL to a running Oxigraph server")
    from lazycim.backends.oxigraph_server import OxigraphServerBackend
    from lazycim.demo import cgmes_profile_files

    backend = OxigraphServerBackend(url, name=f"nordic44-{uuid.uuid4().hex[:8]}")
    backend.update("CLEAR ALL")
    backend.load_cgmes(corpus, cgmes_profile_files())
    yield backend
    backend.update("CLEAR ALL")


def test_the_server_holds_the_same_network_as_the_embedded_store(server):
    repo = CIMRepository(server, default_namespace=CIM100, graphs="discover")

    assert repo.query(L.ACLineSegments).count() == 68
    assert len(repo.query(L.Breakers).all()) == 29


def test_a_commit_to_the_server_is_one_update_that_lands_in_the_right_graph(server):
    repo = CIMRepository(server, default_namespace=CIM100, graphs="discover")
    breaker = repo.query(L.Breakers).first()
    before = breaker.open

    breaker.open = not before
    repo.commit()

    graphs = server.execute(
        f"SELECT ?g WHERE {{ GRAPH ?g {{ <{breaker.uri}> <{OPEN}> ?o }} }}"
    )["results"]["bindings"]
    assert [row["g"]["value"] for row in graphs] == ["cgmes:model:SSH"]


def test_the_server_exports_one_file_per_profile(server, corpus, tmp_path):
    pytest.importorskip("kgraphpy", reason="export writes through kgraphpy")
    from kgraphpy.utilities import load_cimxml_graph

    repo = CIMRepository(server, default_namespace=CIM100, graphs="discover")
    server.forget_loaded_files()

    repo.export(tmp_path)

    for original in corpus:
        keyword = original.stem.rsplit("_", 1)[-1]
        [written] = [
            p for p in tmp_path.iterdir() if p.name.endswith(f"_{keyword}.xml")
        ]
        assert as_written(load_cimxml_graph(written)) == as_written(
            load_cimxml_graph(original)
        ), keyword
