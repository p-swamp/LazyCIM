"""Deciding which file every statement of an edited graph belongs in.

Each test loads the mini exchange, edits the merged graph the way a commit
would, and checks what ``plan_export`` says each file should now contain.
"""

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.compare import isomorphic

pytest.importorskip("kgraphpy", reason="the mini exchange loads through kgraphpy")

from lazycim.export import ProfileIndex, plan_export

from ..fixtures.cgmes_mini import (
    CIM,
    LINE,
    NODE_2,
    TERMINAL_2,
    mini_backend,
)

RDF_TYPE = URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")


def cim(name: str) -> URIRef:
    return URIRef(f"{CIM}{name}")


class Exchange:
    """The mini exchange, split into what export needs."""

    def __init__(self) -> None:
        backend = mini_backend()
        self.live: Graph = backend.graph
        self.sources = backend.sources
        self.index = ProfileIndex.from_sources(self.sources)
        self.files = {
            source.path.name: source
            for source in self.sources
            if source.kind == "instance"
        }

    def plan(self, **options) -> dict[str, Graph]:
        planned = plan_export(self.live, self.sources, self.index, **options)
        return {source.path.name: graph for source, graph in planned.items()}

    def original(self, name: str) -> Graph:
        return self.files[name].triples


def changes(original: Graph, planned: Graph) -> tuple[set, set]:
    """(added, removed) between a file as loaded and as planned."""
    before, after = set(original), set(planned)
    return after - before, before - after


@pytest.fixture
def exchange() -> Exchange:
    return Exchange()


def test_an_unchanged_graph_plans_every_file_as_it_was(exchange):
    planned = exchange.plan()

    assert set(planned) == {"mini_EQ.xml", "mini_SSH.xml", "mini_TP.xml"}
    for name, graph in planned.items():
        assert isomorphic(graph, exchange.original(name)), name


def test_a_cleared_field_leaves_its_file(exchange):
    shortname = URIRef(
        "http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#IdentifiedObject.shortName"
    )
    exchange.live.remove((URIRef(LINE), shortname, None))

    planned = exchange.plan()

    added, removed = changes(exchange.original("mini_EQ.xml"), planned["mini_EQ.xml"])
    assert added == set()
    assert removed == {(URIRef(LINE), shortname, Literal("L1"))}


def test_a_deleted_object_leaves_every_file_with_its_references(exchange):
    # What a commit does for obj.delete(): (uri, *, *) and (*, *, uri).
    node = URIRef(NODE_2)
    exchange.live.remove((node, None, None))
    exchange.live.remove((None, None, node))

    planned = exchange.plan()

    eq_added, eq_removed = changes(
        exchange.original("mini_EQ.xml"), planned["mini_EQ.xml"]
    )
    tp_added, tp_removed = changes(
        exchange.original("mini_TP.xml"), planned["mini_TP.xml"]
    )
    assert eq_added == tp_added == set()
    assert {s for s, _p, _o in eq_removed} == {node, URIRef(TERMINAL_2)}
    assert (URIRef(TERMINAL_2), cim("Terminal.ConnectivityNode"), node) in eq_removed
    assert {s for s, _p, _o in tp_removed} == {node}
    assert isomorphic(planned["mini_SSH.xml"], exchange.original("mini_SSH.xml"))
