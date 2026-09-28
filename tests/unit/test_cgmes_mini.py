"""Guards for the mini CGMES exchange the profile export tests are built on.

If these fail, the fixture changed, not the library: every byte-level export
assertion depends on the layout checked here.
"""

import pytest
from rdflib import Graph
from rdflib.compare import isomorphic

pytest.importorskip("kgraphpy", reason="the mini exchange loads through kgraphpy")

from kgraphpy.utilities import load_cimxml_graph

from lazycim import F, L

from ..fixtures.cgmes_mini import (
    EQ_FILE,
    INSTANCE_FILES,
    LINE,
    NODE_1,
    SSH_FILE,
    TERMINAL_1,
    VOCABULARY_FILES,
    crlf_variant,
    mini_repository,
    multiline_variant,
    urn_variant,
)


@pytest.mark.parametrize(
    "path", INSTANCE_FILES + VOCABULARY_FILES, ids=lambda p: p.name
)
def test_the_files_are_committed_with_lf_line_endings(path):
    assert b"\r\n" not in path.read_bytes()


@pytest.mark.parametrize("path", INSTANCE_FILES, ids=lambda p: p.name)
def test_instance_files_are_tab_indented_like_nordic44(path):
    body = path.read_text(encoding="utf-8").splitlines()[1:-1]

    indented = [line for line in body if line.startswith((" ", "\t"))]

    assert indented
    assert all(line.lstrip(" ").startswith("\t") for line in indented)


def test_the_exchange_loads_into_one_repository():
    repo = mini_repository()

    line = repo.from_uri(LINE)
    assert line.r == pytest.approx(7.056)
    assert line.inService is True

    assert repo.from_uri(TERMINAL_1).ConnectivityNode.uri == NODE_1
    assert repo.query(L.TopologicalNodes).where(F.name == "TN-1").count() == 1


def test_the_crlf_variant_changes_only_line_endings(tmp_path):
    variant = crlf_variant(SSH_FILE, tmp_path / "SSH.xml")

    assert variant.read_bytes().count(b"\r\n") == SSH_FILE.read_bytes().count(b"\n")
    assert isomorphic(load_cimxml_graph(variant), load_cimxml_graph(SSH_FILE))


def test_the_urn_variant_names_the_same_resources(tmp_path):
    variant = urn_variant(EQ_FILE, tmp_path / "EQ.xml")

    text = variant.read_text(encoding="utf-8")
    assert "rdf:ID" not in text
    assert '"#_' not in text
    assert isomorphic(load_cimxml_graph(variant), load_cimxml_graph(EQ_FILE))


def test_the_multiline_variant_breaks_one_literal(tmp_path):
    variant = multiline_variant(EQ_FILE, tmp_path / "EQ.xml")

    graph: Graph = load_cimxml_graph(variant)
    names = {str(name) for name in graph.objects(None, None) if "\n" in str(name)}
    assert names == {"LINE-1\nsecond line"}
