"""Exporting a store that keeps each profile in a named graph.

A backend that loaded the exchange files itself remembers them, and its export
patches them, line by line, as KGraphPyBackend's does. A store the backend only
talks to -- a remote server, or a graph another process filled -- remembers no
file, so its export builds one file per profile graph, keeping the model header
the graph holds.
"""

import difflib

import pytest
from rdflib import Graph, Literal

pytest.importorskip("pyoxigraph", reason="needs the oxigraph extra")
pytest.importorskip("kgraphpy", reason="profile export writes through kgraphpy")

from kgraphpy.utilities import load_cimxml_graph

from lazycim import CIMRepository, L
from lazycim.backends.oxigraph import OxigraphBackend
from lazycim.export import SourceChangedError

from ..fixtures.cgmes_mini import (
    CIM,
    EQ_FILE,
    INSTANCE_FILES,
    SSH_FILE,
    TP_FILE,
    VOCABULARY_FILES,
    copy_mini,
)

NAMES = {"mini_EQ.xml", "mini_SSH.xml", "mini_TP.xml"}


def as_written(graph: Graph) -> set:
    return {
        (s, p, Literal(str(o)) if isinstance(o, Literal) else o) for s, p, o in graph
    }


def repository(backend: OxigraphBackend) -> CIMRepository:
    return CIMRepository(backend, default_namespace=CIM, graphs="discover")


@pytest.fixture
def exchange(tmp_path):
    """An Oxigraph store loaded from a private copy of the mini exchange."""
    instances, vocabularies = copy_mini(tmp_path / "source")
    backend = OxigraphBackend("mini")
    backend.load_cgmes(instances, vocabularies)
    return repository(backend), tmp_path / "out", instances


def lines_of(path) -> list[str]:
    return path.read_text(encoding="utf-8").splitlines(keepends=True)


# ======================================================
# A store that loaded the files itself
# ======================================================


def test_an_unedited_store_exports_the_files_it_loaded_byte_for_byte(exchange):
    repo, target, instances = exchange

    report = repo.export(target)

    assert {path.name for path in target.iterdir()} == NAMES
    assert not report.changed
    for original in instances:
        assert (target / original.name).read_bytes() == original.read_bytes()


def test_an_edit_changes_only_the_line_of_the_file_that_held_it(exchange):
    repo, target, _instances = exchange
    repo.query(L.Breakers).first().open = True
    repo.commit()

    report = repo.export(target)

    assert [changed.source.name for changed in report.changed] == ["mini_SSH.xml"]
    changed = [
        line
        for line in difflib.unified_diff(
            lines_of(SSH_FILE), lines_of(target / "mini_SSH.xml"), n=0
        )
        if line[0] in "+-" and line[:3] not in ("+++", "---")
    ]
    assert len(changed) == 2
    assert "Switch.open" in changed[0] and "Switch.open" in changed[1]
    assert (target / "mini_EQ.xml").read_bytes() == EQ_FILE.read_bytes()
    assert (target / "mini_TP.xml").read_bytes() == TP_FILE.read_bytes()


def test_a_new_object_goes_to_the_files_of_the_profiles_that_declare_it(exchange):
    repo, target, _instances = exchange
    breaker = repo.L.Breaker(name="BRK-2", open=True)
    repo.commit()

    repo.export(target)

    written = load_cimxml_graph(target / "mini_EQ.xml")
    names = {str(o) for o in written.objects(None, None) if isinstance(o, Literal)}
    assert "BRK-2" in names
    assert breaker.uri


def test_a_source_changed_on_disk_since_loading_is_refused(exchange):
    repo, target, instances = exchange
    instances[0].write_bytes(instances[0].read_bytes() + b"\n")

    with pytest.raises(SourceChangedError):
        repo.export(target)


# ======================================================
# A store that remembers no file
# ======================================================


@pytest.fixture
def remote(tmp_path):
    """The same store, as a client that never loaded a file would see it."""
    backend = OxigraphBackend("central")
    backend.load_cgmes(INSTANCE_FILES, VOCABULARY_FILES)
    backend.forget_loaded_files()
    return repository(backend), tmp_path / "out"


def test_an_untracked_store_exports_one_file_per_profile_graph(remote):
    repo, target = remote

    repo.export(target)

    assert {path.name for path in target.iterdir()} == {
        "central_EQ.xml",
        "central_SSH.xml",
        "central_TP.xml",
    }


def test_an_untracked_export_holds_what_the_original_files_held(remote):
    repo, target = remote

    repo.export(target)

    for original, written in (
        (EQ_FILE, "central_EQ.xml"),
        (SSH_FILE, "central_SSH.xml"),
        (TP_FILE, "central_TP.xml"),
    ):
        assert as_written(load_cimxml_graph(target / written)) == as_written(
            load_cimxml_graph(original)
        ), written


def test_an_untracked_export_carries_an_edit(remote):
    repo, target = remote
    repo.query(L.Breakers).first().open = True
    repo.commit()

    repo.export(target)

    written = load_cimxml_graph(target / "central_SSH.xml")
    assert Literal("true") in set(written.objects(None, None))


def test_a_store_with_no_model_graph_has_nothing_to_export(tmp_path):
    backend = OxigraphBackend("empty")
    backend.update("INSERT DATA { <urn:a> <urn:p> 1 }")

    with pytest.raises(TypeError, match="cgmes:model"):
        repository(backend).export(tmp_path / "out")
