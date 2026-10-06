"""Unit tests for debug_object's exact output.

It is a diagnostic people read, so the whole of it is pinned: the columns,
each state and each provenance label, rather than a few substrings.
"""

import pytest

from lazycim import CIMRepository, debug_object
from lazycim.lazy import LazyList, LazyObject

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import (
    CIM,
    RDF_TYPE,
    XSD_STRING,
    add_property,
    add_subclass_chain,
    graph_from_triples,
)

LINE = "http://grid/line"
LOCATION = "http://grid/loc"
TERMINALS = ["http://grid/t1", "http://grid/t2"]


@pytest.fixture
def repo() -> CIMRepository:
    """A line with an ontology field, a discovered one and both kinds of link."""
    graph = graph_from_triples(
        [
            (LINE, RDF_TYPE, f"{CIM}ACLineSegment"),
            (LINE, f"{CIM}IdentifiedObject.mRID", "LINE-1"),
            (LINE, f"{CIM}IdentifiedObject.name", "Line 1"),
            (LINE, f"{CIM}Conductor.r", "0.5"),
            (LINE, f"{CIM}PowerSystemResource.Location", LOCATION),
            (LOCATION, RDF_TYPE, f"{CIM}Location"),
            *(
                triple
                for terminal in TERMINALS
                for triple in [
                    (terminal, RDF_TYPE, f"{CIM}Terminal"),
                    (terminal, f"{CIM}Terminal.ConductingEquipment", LINE),
                ]
            ),
        ]
    )
    add_subclass_chain(graph, [f"{CIM}ACLineSegment", f"{CIM}IdentifiedObject"])
    add_property(
        graph, f"{CIM}IdentifiedObject.name", f"{CIM}IdentifiedObject", XSD_STRING
    )
    return CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)


def lines(*rows: str) -> str:
    return "\n".join(rows) + "\n"


TERMINAL = (
    "",
    "Terminal",
    "mRID                           LOADED       ONTOLOGY   None",
    f"ConductingEquipment            LAZY         TRAVERSAL  <LazyObject uri={LINE}>",
)
LOCATION_FIELDS = (
    "",
    "Location",
    "mRID                           LOADED       ONTOLOGY   None",
    "PowerSystemResources           LAZY_LIST (0/1) TRAVERSAL  <LazyList count=1>",
)


def test_an_object_lists_each_field_with_its_state_and_provenance(repo, capsys):
    line = repo.from_uri(LINE)
    line.Terminals[0]

    debug_object(line)

    assert capsys.readouterr().out == lines(
        "",
        "ACLineSegment",
        "mRID                           LOADED       ONTOLOGY   LINE-1",
        "name                           LOADED       ONTOLOGY   Line 1",
        "r                              LOADED       DISCOVERED 0.5",
        f"Location                       LAZY         TRAVERSAL  <LazyObject uri={LOCATION}>",
        "Terminals                      LAZY_LIST (1/2) TRAVERSAL  <LazyList count=2>",
    )


def test_loaded_links_show_their_targets(repo, capsys):
    line = repo.from_uri(LINE)
    line.Terminals.load()
    line.Location.load()

    debug_object(line)

    assert capsys.readouterr().out == lines(
        "",
        "ACLineSegment",
        "mRID                           LOADED       ONTOLOGY   LINE-1",
        "name                           LOADED       ONTOLOGY   Line 1",
        "r                              LOADED       DISCOVERED 0.5",
        "Location                       LOADED       TRAVERSAL  "
        "mRID=None PowerSystemResources=<LazyList count=1>",
        "Terminals                      LOADED (2/2) TRAVERSAL  <LazyList count=2>",
        f"    [0] mRID=None ConductingEquipment=<LazyObject uri={LINE}>",
        f"    [1] mRID=None ConductingEquipment=<LazyObject uri={LINE}>",
    )


@pytest.mark.parametrize("loaded", [False, True])
def test_a_lazy_object_is_shown_with_its_state_then_its_target(repo, capsys, loaded):
    proxy = LazyObject(repo, LOCATION)
    if loaded:
        proxy.load()

    debug_object(proxy)

    state = "LOADED" if loaded else "LAZY"
    assert capsys.readouterr().out == lines(
        "", f"<LazyObject uri={LOCATION}> [{state}]", *LOCATION_FIELDS
    )


@pytest.mark.parametrize("loaded", [False, True])
def test_a_lazy_list_is_shown_with_its_state_then_each_element(repo, capsys, loaded):
    terminals = LazyList(repo, TERMINALS)
    if loaded:
        terminals.load()

    debug_object(terminals)

    state = "LOADED (2/2)" if loaded else "LAZY_LIST (0/2)"
    assert capsys.readouterr().out == lines(
        "",
        f"<LazyList count=2> [{state}]",
        "[0]",
        *TERMINAL,
        "[1]",
        *TERMINAL,
    )


def test_without_a_namespace_every_field_is_of_unknown_provenance(capsys):
    graph = graph_from_triples(
        [
            (LINE, RDF_TYPE, f"{CIM}ACLineSegment"),
            (LINE, f"{CIM}IdentifiedObject.name", "Line 1"),
        ]
    )
    repo = CIMRepository(RecordingRDFStore(graph))

    debug_object(repo.from_uri(LINE))

    assert capsys.readouterr().out == lines(
        "",
        "ACLineSegment",
        "mRID                           LOADED       UNKNOWN    None",
        "name                           LOADED       UNKNOWN    Line 1",
    )


def test_debug_object_is_still_importable_from_the_repository_module():
    from lazycim import debug
    from lazycim.repository import debug_object as old_import

    assert old_import is debug.debug_object
