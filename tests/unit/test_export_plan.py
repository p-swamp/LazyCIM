"""Deciding which file every statement of an edited graph belongs in.

Each test loads the mini exchange, edits the merged graph the way a commit
would, and checks what ``plan_export`` says each file should now contain.
"""

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.compare import isomorphic

pytest.importorskip("kgraphpy", reason="the mini exchange loads through kgraphpy")

from lazycim.export import DEFAULT_PRECEDENCE, ProfileIndex, plan_export

from ..fixtures.cgmes_mini import (
    BREAKER,
    CIM,
    LINE,
    NODE_1,
    NODE_2,
    TERMINAL_2,
    TOPOLOGICAL_NODE,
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


def replace(graph: Graph, subject: str, predicate: URIRef, value) -> None:
    """What a commit does for obj.field = value: remove every value, add one."""
    graph.remove((URIRef(subject), predicate, None))
    graph.add((URIRef(subject), predicate, value))


def test_a_changed_value_goes_back_to_the_file_that_stated_it(exchange):
    resistance = cim("ACLineSegment.r")
    replace(exchange.live, LINE, resistance, Literal(0.123))

    planned = exchange.plan()

    added, removed = changes(exchange.original("mini_EQ.xml"), planned["mini_EQ.xml"])
    assert added == {(URIRef(LINE), resistance, Literal(0.123))}
    assert removed == {(URIRef(LINE), resistance, Literal("7.056"))}
    for name in ("mini_SSH.xml", "mini_TP.xml"):
        assert isomorphic(planned[name], exchange.original(name)), name


def test_a_value_stated_in_two_files_changes_in_both(exchange):
    name = cim("IdentifiedObject.name")
    stated_twice = (URIRef(LINE), name, Literal("LINE-1"))
    exchange.files["mini_TP.xml"].triples.add(stated_twice)
    replace(exchange.live, LINE, name, Literal("RENAMED"))

    planned = exchange.plan()

    for file in ("mini_EQ.xml", "mini_TP.xml"):
        added, removed = changes(exchange.original(file), planned[file])
        assert added == {(URIRef(LINE), name, Literal("RENAMED"))}, file
        assert removed == {stated_twice}, file
    assert isomorphic(planned["mini_SSH.xml"], exchange.original("mini_SSH.xml"))


def absent_from(exchange: Exchange, file: str, subject: str) -> None:
    """Make ``file`` never have described ``subject``, as if loaded that way."""
    for triple in list(
        exchange.files[file].triples.triples((URIRef(subject), None, None))
    ):
        exchange.files[file].triples.remove(triple)
        if not any(
            triple in other.triples
            for name, other in exchange.files.items()
            if name != file
        ):
            exchange.live.remove(triple)


def test_a_new_statement_goes_to_the_file_whose_profile_declares_it(exchange):
    absent_from(exchange, "mini_SSH.xml", BREAKER)
    opened = (URIRef(BREAKER), cim("Switch.open"), Literal(True))
    exchange.live.add(opened)

    planned = exchange.plan()

    added, removed = changes(exchange.original("mini_SSH.xml"), planned["mini_SSH.xml"])
    assert added == {opened, (URIRef(BREAKER), RDF_TYPE, cim("Breaker"))}
    assert removed == set()
    for name in ("mini_EQ.xml", "mini_TP.xml"):
        assert isomorphic(planned[name], exchange.original(name)), name


def test_the_type_a_file_gains_is_the_one_its_profile_can_state(exchange):
    # SSH declares neither ACLineSegment nor Conductor, and ConductingEquipment
    # is abstract there: a line is typed cim:Equipment, as Nordic44 does.
    absent_from(exchange, "mini_SSH.xml", LINE)
    in_service = (URIRef(LINE), cim("Equipment.inService"), Literal(False))
    exchange.live.add(in_service)

    planned = exchange.plan()

    added, _removed = changes(
        exchange.original("mini_SSH.xml"), planned["mini_SSH.xml"]
    )
    assert added == {in_service, (URIRef(LINE), RDF_TYPE, cim("Equipment"))}


def drop(exchange: Exchange, file: str, triple) -> None:
    """Make ``file`` never have stated ``triple``, as if loaded that way."""
    exchange.files[file].triples.remove(triple)
    exchange.live.remove(triple)


def test_a_file_already_describing_the_subject_wins_a_tie(exchange):
    # IdentifiedObject.name is declared by EQ and TP, and both can type a
    # ConnectivityNode; only TP still describes this one.
    absent_from(exchange, "mini_EQ.xml", NODE_1)
    named = (URIRef(NODE_1), cim("IdentifiedObject.name"), Literal("NEW"))
    exchange.live.add(named)

    planned = exchange.plan()

    tp_added, _ = changes(exchange.original("mini_TP.xml"), planned["mini_TP.xml"])
    eq_added, _ = changes(exchange.original("mini_EQ.xml"), planned["mini_EQ.xml"])
    assert tp_added == {named}
    assert eq_added == set()


def test_precedence_breaks_a_tie_between_files_describing_the_subject(exchange):
    name = cim("IdentifiedObject.name")
    drop(exchange, "mini_EQ.xml", (URIRef(NODE_1), name, Literal("CN-1")))
    named = (URIRef(NODE_1), name, Literal("NEW"))
    exchange.live.add(named)

    planned = exchange.plan()

    eq_added, _ = changes(exchange.original("mini_EQ.xml"), planned["mini_EQ.xml"])
    tp_added, _ = changes(exchange.original("mini_TP.xml"), planned["mini_TP.xml"])
    assert eq_added == {named}
    assert tp_added == set()


def test_a_custom_precedence_is_honoured(exchange):
    name = cim("IdentifiedObject.name")
    drop(exchange, "mini_EQ.xml", (URIRef(NODE_1), name, Literal("CN-1")))
    named = (URIRef(NODE_1), name, Literal("NEW"))
    exchange.live.add(named)

    planned = exchange.plan(precedence=("TP", "EQ"))

    tp_added, _ = changes(exchange.original("mini_TP.xml"), planned["mini_TP.xml"])
    assert tp_added == {named}


def test_the_default_precedence_puts_equipment_first():
    assert DEFAULT_PRECEDENCE == ("EQ", "TP", "SSH", "SV", "GL", "OP")


NEW_TERMINAL = URIRef("urn:uuid:2a000000-0000-4000-8000-000000000003")


def test_a_created_object_is_spread_across_the_profiles_declaring_it(exchange):
    created = {
        (NEW_TERMINAL, RDF_TYPE, cim("Terminal")),
        (NEW_TERMINAL, cim("IdentifiedObject.mRID"), Literal(str(NEW_TERMINAL)[9:])),
        (NEW_TERMINAL, cim("IdentifiedObject.name"), Literal("LINE-1 T3")),
        (NEW_TERMINAL, cim("Terminal.ConductingEquipment"), URIRef(LINE)),
        (NEW_TERMINAL, cim("ACDCTerminal.connected"), Literal(True)),
        (NEW_TERMINAL, cim("Terminal.TopologicalNode"), URIRef(TOPOLOGICAL_NODE)),
    }
    for triple in created:
        exchange.live.add(triple)

    planned = exchange.plan()

    added = {
        name: changes(exchange.original(name), planned[name])[0] for name in planned
    }
    typed = (NEW_TERMINAL, RDF_TYPE, cim("Terminal"))
    assert added["mini_EQ.xml"] == {
        typed,
        (NEW_TERMINAL, cim("IdentifiedObject.mRID"), Literal(str(NEW_TERMINAL)[9:])),
        (NEW_TERMINAL, cim("IdentifiedObject.name"), Literal("LINE-1 T3")),
        (NEW_TERMINAL, cim("Terminal.ConductingEquipment"), URIRef(LINE)),
    }
    assert added["mini_SSH.xml"] == {
        typed,
        (NEW_TERMINAL, cim("ACDCTerminal.connected"), Literal(True)),
    }
    assert added["mini_TP.xml"] == {
        typed,
        (NEW_TERMINAL, cim("Terminal.TopologicalNode"), URIRef(TOPOLOGICAL_NODE)),
    }


def test_an_object_created_with_nothing_but_its_type_still_lands(exchange):
    typed = (NEW_TERMINAL, RDF_TYPE, cim("Terminal"))
    exchange.live.add(typed)

    planned = exchange.plan()

    added = {
        name: changes(exchange.original(name), planned[name])[0] for name in planned
    }
    assert added == {
        "mini_EQ.xml": {typed},
        "mini_SSH.xml": set(),
        "mini_TP.xml": set(),
    }
