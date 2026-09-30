"""Deciding which file every statement of an edited graph belongs in.

Each test loads the mini exchange, edits the merged graph the way a commit
would, and checks what ``plan_export`` says each file should now contain.
"""

from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef
from rdflib.compare import isomorphic

pytest.importorskip("kgraphpy", reason="the mini exchange loads through kgraphpy")

from lazycim.export import (
    DEFAULT_PRECEDENCE,
    ProfileIndex,
    SourceFile,
    UnroutableTriplesError,
    plan_export,
)

from ..fixtures.cgmes_mini import (
    BREAKER,
    CIM,
    EQ_FILE,
    EQ_HEADER,
    LINE,
    MD,
    NODE_1,
    NODE_2,
    SSH_FILE,
    TERMINAL_2,
    TOPOLOGICAL_NODE,
    TP_FILE,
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


# ======================================================
# Statements no file can take
# ======================================================

EXTENSION = URIRef(
    "http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#IdentifiedObject.note"
)


def test_a_statement_no_profile_declares_is_refused_not_lost(exchange):
    noted = (URIRef(LINE), EXTENSION, Literal("hello"))
    typed = (NEW_TERMINAL, RDF_TYPE, cim("Analog"))
    exchange.live.add(noted)
    exchange.live.add(typed)

    with pytest.raises(UnroutableTriplesError) as raised:
        exchange.plan()

    assert [triple for triple, _candidates in raised.value.unrouted] == sorted(
        [noted, typed]
    )
    assert "IdentifiedObject.note" in str(raised.value)
    assert "2 statements" in str(raised.value)


def test_a_route_hook_places_what_the_profiles_cannot(exchange):
    noted = (URIRef(LINE), EXTENSION, Literal("hello"))
    exchange.live.add(noted)
    asked = []

    def route(triple, candidates):
        asked.append((triple, candidates))
        return exchange.files["mini_EQ.xml"].path

    planned = exchange.plan(route=route)

    added, _ = changes(exchange.original("mini_EQ.xml"), planned["mini_EQ.xml"])
    assert added == {noted}
    assert asked == [(noted, ())]


def test_a_route_hook_may_drop_a_statement(exchange):
    exchange.live.add((URIRef(LINE), EXTENSION, Literal("hello")))

    planned = exchange.plan(route=lambda triple, candidates: None)

    for name, graph in planned.items():
        assert isomorphic(graph, exchange.original(name)), name


def test_a_route_hook_must_name_a_loaded_instance_file(exchange):
    exchange.live.add((URIRef(LINE), EXTENSION, Literal("hello")))

    with pytest.raises(ValueError, match="not a loaded instance file"):
        exchange.plan(route=lambda triple, candidates: "elsewhere.xml")


@pytest.fixture
def two_equipment_files(tmp_path) -> Exchange:
    """The mini exchange plus a second EQ file, as a boundary set would bring."""
    second = tmp_path / "second_EQ.xml"
    text = EQ_FILE.read_text(encoding="utf-8")
    text = text.replace(
        "0a000000-0000-4000-8000-000000000001", "0a000000-0000-4000-8000-000000000009"
    )
    text = text.replace("1a000000-", "1b000000-").replace("2a000000-", "2b000000-")
    text = text.replace("3a000000-", "3b000000-").replace("4a000000-", "4b000000-")
    second.write_bytes(text.encode("utf-8"))

    exchange = Exchange.__new__(Exchange)
    backend = mini_backend(files=[EQ_FILE, SSH_FILE, TP_FILE, second])
    exchange.live = backend.graph
    exchange.sources = backend.sources
    exchange.index = ProfileIndex.from_sources(exchange.sources)
    exchange.files = {s.path.name: s for s in exchange.sources if s.kind == "instance"}
    return exchange


def test_two_files_of_one_profile_tie_and_are_refused(two_equipment_files):
    created = URIRef("urn:uuid:3c000000-0000-4000-8000-000000000001")
    two_equipment_files.live.add((created, RDF_TYPE, cim("ConnectivityNode")))
    two_equipment_files.live.add(
        (created, cim("IdentifiedObject.name"), Literal("CN-9"))
    )

    with pytest.raises(UnroutableTriplesError) as raised:
        two_equipment_files.plan()

    candidates = {
        source.path.name for _triple, tied in raised.value.unrouted for source in tied
    }
    assert candidates == {"mini_EQ.xml", "second_EQ.xml"}


def test_a_route_hook_settles_a_tie(two_equipment_files):
    created = URIRef("urn:uuid:3c000000-0000-4000-8000-000000000001")
    named = (created, cim("IdentifiedObject.name"), Literal("CN-9"))
    two_equipment_files.live.add((created, RDF_TYPE, cim("ConnectivityNode")))
    two_equipment_files.live.add(named)

    planned = two_equipment_files.plan(
        route=lambda triple, candidates: candidates[-1].path
    )

    added, _ = changes(
        two_equipment_files.original("second_EQ.xml"), planned["second_EQ.xml"]
    )
    assert added == {named, (created, RDF_TYPE, cim("ConnectivityNode"))}


# ======================================================
# What is not instance data
# ======================================================


def test_header_and_vocabulary_statements_never_reach_a_file(exchange):
    header = URIRef(EQ_HEADER)
    exchange.live.remove((header, URIRef(f"{MD}Model.version"), None))
    exchange.live.add((header, URIRef(f"{MD}Model.version"), Literal("2")))
    comment = URIRef("http://www.w3.org/2000/01/rdf-schema#comment")
    exchange.live.add((cim("ACLineSegment"), comment, Literal("edited schema")))

    planned = exchange.plan()

    for name, graph in planned.items():
        assert isomorphic(graph, exchange.original(name)), name
        assert (header, None, None) not in graph
        assert (cim("ACLineSegment"), None, None) not in graph


def test_a_route_hook_may_answer_with_a_source(exchange):
    typed = (NEW_TERMINAL, RDF_TYPE, cim("Analog"))
    exchange.live.add(typed)
    tp = exchange.files["mini_TP.xml"]

    planned = exchange.plan(route=lambda triple, candidates: tp)

    added, _ = changes(exchange.original("mini_TP.xml"), planned["mini_TP.xml"])
    assert added == {typed}


def test_a_statement_about_an_object_no_loaded_file_can_type_is_refused():
    # Without the TP file, nothing loaded can state a TopologicalNode. EQ does
    # declare IdentifiedObject.name, but must not receive an object it cannot
    # say what it is.
    exchange = Exchange.__new__(Exchange)
    backend = mini_backend(files=[EQ_FILE, SSH_FILE])
    exchange.live = backend.graph
    exchange.sources = backend.sources
    exchange.index = ProfileIndex.from_sources(exchange.sources)
    exchange.files = {s.path.name: s for s in exchange.sources if s.kind == "instance"}
    node = URIRef("urn:uuid:5a000000-0000-4000-8000-000000000009")
    named = (node, cim("IdentifiedObject.name"), Literal("TN-9"))
    exchange.live.add((node, RDF_TYPE, cim("TopologicalNode")))
    exchange.live.add(named)

    with pytest.raises(UnroutableTriplesError) as raised:
        exchange.plan()

    assert named in [triple for triple, _candidates in raised.value.unrouted]


def test_an_object_a_hook_places_keeps_its_own_type(exchange):
    # No loaded profile can state an Analog; a hook that files one in EQ
    # anyway gets it typed as what it is, not left as an untyped subject.
    analog = URIRef("urn:uuid:6a000000-0000-4000-8000-000000000001")
    typed = (analog, RDF_TYPE, cim("Analog"))
    named = (analog, cim("IdentifiedObject.name"), Literal("PMU"))
    exchange.live.add(typed)
    exchange.live.add(named)
    eq = exchange.files["mini_EQ.xml"]

    planned = exchange.plan(route=lambda triple, candidates: eq.path)

    added, _ = changes(exchange.original("mini_EQ.xml"), planned["mini_EQ.xml"])
    assert added == {typed, named}


def test_a_listed_profile_beats_one_precedence_does_not_mention(exchange):
    name = cim("IdentifiedObject.name")
    drop(exchange, "mini_EQ.xml", (URIRef(NODE_1), name, Literal("CN-1")))
    named = (URIRef(NODE_1), name, Literal("NEW"))
    exchange.live.add(named)

    planned = exchange.plan(precedence=("TP",))

    tp_added, _ = changes(exchange.original("mini_TP.xml"), planned["mini_TP.xml"])
    assert tp_added == {named}


def test_every_new_object_is_placed_whatever_order_its_statements_sort_in(exchange):
    first, second, third = (
        URIRef(f"urn:uuid:2a000000-0000-4000-8000-00000000001{n}") for n in "345"
    )
    name = cim("IdentifiedObject.name")
    created = {
        (first, name, Literal("one")),
        (first, RDF_TYPE, cim("Terminal")),
        (second, name, Literal("two")),
        (second, RDF_TYPE, cim("Terminal")),
        (third, RDF_TYPE, cim("Terminal")),
    }
    for triple in created:
        exchange.live.add(triple)

    planned = exchange.plan()

    added = {
        file: changes(exchange.original(file), planned[file])[0] for file in planned
    }
    assert added == {
        "mini_EQ.xml": created,
        "mini_SSH.xml": set(),
        "mini_TP.xml": set(),
    }


# ======================================================
# The refusal says what it could not place
# ======================================================


def test_the_refusal_lists_each_statement_with_the_files_it_tied_between():
    first = SourceFile(path=Path("src/a.xml"), kind="instance", triples=Graph())
    second = SourceFile(path=Path("src/b.xml"), kind="instance", triples=Graph())
    tied = (URIRef("urn:x:s1"), URIRef("urn:x:p1"), Literal("v1"))
    orphan = (URIRef("urn:x:s2"), URIRef("urn:x:p2"), Literal("v2"))

    error = UnroutableTriplesError([(tied, (first, second)), (orphan, ())])

    assert str(error) == (
        "2 statements could not be placed in any file. Pass route=... to decide, "
        "or load the profile files they belong to:\n"
        f"  urn:x:s1 urn:x:p1 {Literal('v1')!r} (candidates: a.xml, b.xml)\n"
        f"  urn:x:s2 urn:x:p2 {Literal('v2')!r} (candidates: none)"
    )


# ======================================================
# Network Code files
#
# An NC file conforms to an application profile, not to its vocabulary's IRI;
# the DX-PROF descriptor loaded alongside is what ties the two together.
# ======================================================


def test_a_new_network_code_object_lands_in_the_file_of_its_profile():
    from ..fixtures.nc_mini import CU, nc_backend

    backend = nc_backend()
    sources = backend.sources
    index = ProfileIndex.from_sources(sources)
    created = URIRef("urn:uuid:7a000000-0000-4000-8000-000000000002")
    backend.graph.add((created, RDF_TYPE, URIRef(f"{CU}ContingencyEquipment")))
    backend.graph.add(
        (created, URIRef(f"{CU}IdentifiedObject.name"), Literal("LINE-1 again"))
    )
    backend.graph.add(
        (created, URIRef(f"{CU}ContingencyEquipment.Equipment"), URIRef(LINE))
    )

    planned = {
        source.path.name: graph
        for source, graph in plan_export(backend.graph, sources, index).items()
    }

    assert (created, URIRef(f"{CU}ContingencyEquipment.Equipment"), URIRef(LINE)) in (
        planned["mini_CO.xml"]
    )
    assert (created, RDF_TYPE, URIRef(f"{CU}ContingencyEquipment")) in planned[
        "mini_CO.xml"
    ]
    assert not any(
        (created, None, None) in planned[name]
        for name in planned
        if name != "mini_CO.xml"
    )
