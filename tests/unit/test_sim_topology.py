"""Buses from ConnectivityNodes merged through the switches that conduct."""

import pytest
from rdflib import URIRef

from lazycim import CIMRepository
from lazycim.backends.memory import InMemoryGraphBackend
from lazycim.constants import RDFS_SUBCLASS_OF
from lazycim.sim.topology import (
    breakers_isolating,
    connectivity_buses,
    out_of_service_branches,
    reachable,
)

from ..fixtures.graphs import CIM, RDF_TYPE, graph_from_triples

ID = f"{CIM}IdentifiedObject.mRID"


def _repo(*equipment):
    """Each item is ``(class, mRID, switch state, [(node, connected), ...])``."""
    triples, nodes = [], set()
    for kind, mrid, state, ends in equipment:
        uri = f"http://grid/{mrid}"
        triples += [(uri, RDF_TYPE, f"{CIM}{kind}"), (uri, ID, mrid)]
        for name, value in state.items():
            owner = name if "." in name else f"Switch.{name}"
            triples.append((uri, f"{CIM}{owner}", value))
        for number, (node, connected) in enumerate(ends, 1):
            terminal = f"http://grid/{mrid}-T{number}"
            nodes.add(node)
            triples += [
                (terminal, RDF_TYPE, f"{CIM}Terminal"),
                (terminal, ID, f"{mrid}-T{number}"),
                (terminal, f"{CIM}Terminal.ConductingEquipment", uri),
                (terminal, f"{CIM}Terminal.ConnectivityNode", f"http://grid/{node}"),
                (terminal, f"{CIM}Terminal.sequenceNumber", number),
            ]
            if connected is not None:
                triples.append((terminal, f"{CIM}ACDCTerminal.connected", connected))
    for node in nodes:
        triples += [(f"http://grid/{node}", RDF_TYPE, f"{CIM}ConnectivityNode")]
        triples += [(f"http://grid/{node}", ID, node)]

    backend = InMemoryGraphBackend("topology", graph=graph_from_triples(triples))
    return CIMRepository(backend, default_namespace=CIM)


def line(mrid, a, b):
    return ("ACLineSegment", mrid, {}, [(a, True), (b, True)])


def switch(kind, mrid, a, b, **state):
    return (kind, mrid, state, [(a, True), (b, True)])


def test_a_closed_switch_merges_its_two_nodes():
    repo = _repo(
        line("L1", "CN1", "CN2"), switch("Breaker", "B1", "CN2", "CN3", open=False)
    )

    assert connectivity_buses(repo) == {"CN1": "CN1", "CN2": "CN2", "CN3": "CN2"}


def test_an_open_switch_keeps_its_nodes_apart():
    repo = _repo(switch("Breaker", "B1", "CN1", "CN2", open=True))

    assert connectivity_buses(repo) == {"CN1": "CN1", "CN2": "CN2"}


def test_a_bus_is_named_by_its_smallest_node():
    repo = _repo(
        switch("Disconnector", "D1", "CN9", "CN4", open=False),
        switch("Disconnector", "D2", "CN4", "CN7", open=False),
    )

    assert set(connectivity_buses(repo).values()) == {"CN4"}


def test_merging_follows_chains_of_switches():
    repo = _repo(
        switch("Breaker", "B1", "CN1", "CN2", open=False),
        switch("Disconnector", "D1", "CN2", "CN3", open=False),
        switch("Jumper", "J1", "CN3", "CN4", open=False),
    )

    assert set(connectivity_buses(repo).values()) == {"CN1"}


def test_the_normal_state_is_used_when_there_is_no_present_state():
    repo = _repo(
        switch("Breaker", "B1", "CN1", "CN2", normalOpen=True),
        switch("Breaker", "B2", "CN3", "CN4", normalOpen=False),
    )

    assert connectivity_buses(repo) == {
        "CN1": "CN1",
        "CN2": "CN2",
        "CN3": "CN3",
        "CN4": "CN3",
    }


def test_the_present_state_wins_over_the_normal_one():
    repo = _repo(switch("Breaker", "B1", "CN1", "CN2", open=False, normalOpen=True))

    assert set(connectivity_buses(repo).values()) == {"CN1"}


def test_a_switch_with_no_state_is_closed():
    repo = _repo(switch("Breaker", "B1", "CN1", "CN2"))

    assert set(connectivity_buses(repo).values()) == {"CN1"}


def test_a_switch_with_a_disconnected_terminal_does_not_conduct():
    repo = _repo(("Breaker", "B1", {"open": False}, [("CN1", True), ("CN2", False)]))

    assert connectivity_buses(repo) == {"CN1": "CN1", "CN2": "CN2"}


def test_a_terminal_with_no_connected_flag_counts_as_connected():
    repo = _repo(("Breaker", "B1", {"open": False}, [("CN1", None), ("CN2", None)]))

    assert set(connectivity_buses(repo).values()) == {"CN1"}


def test_equipment_that_is_not_a_switch_never_merges_nodes():
    repo = _repo(line("L1", "CN1", "CN2"))

    assert connectivity_buses(repo) == {"CN1": "CN1", "CN2": "CN2"}


def test_a_switch_with_one_terminal_is_ignored():
    repo = _repo(("Breaker", "B1", {"open": False}, [("CN1", True)]))

    assert connectivity_buses(repo) == {"CN1": "CN1"}


def test_a_grounding_switch_does_not_merge_anything():
    repo = _repo(switch("GroundDisconnector", "G1", "CN1", "CN2", open=False))

    assert connectivity_buses(repo) == {"CN1": "CN1", "CN2": "CN2"}


@pytest.mark.parametrize("kind", ["Switch", "ProtectedSwitch"])
def test_a_plain_switch_class_merges_its_two_nodes(kind):
    repo = _repo(switch(kind, "S1", "CN1", "CN2", open=False))

    assert connectivity_buses(repo) == {"CN1": "CN1", "CN2": "CN1"}


def test_a_grounding_switch_does_not_merge_anything_when_it_is_a_kind_of_switch():
    # The CGMES vocabulary makes GroundDisconnector a Switch; reading the
    # Switch class must still mean that class itself, not every kind of switch.
    repo = _repo(switch("GroundDisconnector", "G1", "CN1", "CN2", open=False))
    repo.db.graph.add(
        (
            URIRef(f"{CIM}GroundDisconnector"),
            URIRef(RDFS_SUBCLASS_OF),
            URIRef(f"{CIM}Switch"),
        )
    )

    assert connectivity_buses(repo) == {"CN1": "CN1", "CN2": "CN2"}


def _line_with(r, x, **kwargs):
    state = {"ACLineSegment.r": r, "ACLineSegment.x": x}
    return (
        "ACLineSegment",
        "L1",
        state,
        [("CN1", kwargs.get("a", True)), ("CN2", True)],
    )


def test_a_line_with_no_impedance_joins_its_nodes():
    repo = _repo(_line_with(0.0, 0.0))

    assert connectivity_buses(repo) == {"CN1": "CN1", "CN2": "CN1"}


def test_a_line_with_any_impedance_keeps_its_nodes_apart():
    for r, x in ((0.0, 0.1), (0.1, 0.0), (0.1, 0.1)):
        assert connectivity_buses(_repo(_line_with(r, x))) == {
            "CN1": "CN1",
            "CN2": "CN2",
        }


def test_a_disconnected_line_with_no_impedance_does_not_join_anything():
    repo = _repo(_line_with(0.0, 0.0, a=False))

    assert connectivity_buses(repo) == {"CN1": "CN1", "CN2": "CN2"}


def test_an_open_switch_is_out_of_service():
    repo = _repo(
        switch("Breaker", "B1", "CN1", "CN2", open=True),
        switch("Breaker", "B2", "CN2", "CN3", open=False),
    )

    assert out_of_service_branches(repo) == ["B1"]


def test_the_normal_state_decides_out_of_service_when_there_is_no_present_one():
    repo = _repo(switch("Breaker", "B1", "CN1", "CN2", normalOpen=True))

    assert out_of_service_branches(repo) == ["B1"]


def test_a_line_or_transformer_with_a_disconnected_terminal_is_out_of_service():
    repo = _repo(
        ("ACLineSegment", "L1", {}, [("CN1", True), ("CN2", False)]),
        ("PowerTransformer", "T1", {}, [("CN2", False), ("CN3", True)]),
        line("L2", "CN3", "CN4"),
    )

    assert out_of_service_branches(repo) == ["L1", "T1"]


def test_nothing_is_out_of_service_when_everything_conducts():
    repo = _repo(line("L1", "CN1", "CN2"), switch("Breaker", "B1", "CN2", "CN3"))

    assert out_of_service_branches(repo) == []


def test_a_breaker_on_the_line_end_node_isolates_that_end():
    repo = _repo(line("L1", "CN1", "CN2"), switch("Breaker", "B1", "CN2", "CN3"))

    assert breakers_isolating(repo, "L1", 2) == ["B1"]
    assert breakers_isolating(repo, "L1", 1) == []


def test_a_breaker_is_found_through_a_closed_disconnector():
    repo = _repo(
        line("L1", "CN1", "CN2"),
        switch("Disconnector", "D1", "CN2", "CN3", open=False),
        switch("Breaker", "B1", "CN3", "CN4"),
    )

    assert breakers_isolating(repo, "L1", 2) == ["B1"]


def test_an_open_disconnector_already_isolates_so_the_search_stops_there():
    repo = _repo(
        line("L1", "CN1", "CN2"),
        switch("Disconnector", "D1", "CN2", "CN3", open=True),
        switch("Breaker", "B1", "CN3", "CN4"),
    )

    assert breakers_isolating(repo, "L1", 2) == []


def test_the_search_does_not_go_past_a_breaker():
    repo = _repo(
        line("L1", "CN1", "CN2"),
        switch("Breaker", "B1", "CN2", "CN3"),
        switch("Breaker", "B2", "CN3", "CN4"),
    )

    assert breakers_isolating(repo, "L1", 2) == ["B1"]


def test_every_breaker_at_the_node_is_returned_sorted():
    repo = _repo(
        line("L1", "CN1", "CN2"),
        switch("Breaker", "B2", "CN2", "CN3"),
        switch("Breaker", "B1", "CN2", "CN4"),
    )

    assert breakers_isolating(repo, "L1", 2) == ["B1", "B2"]


def test_an_end_on_a_busbar_with_other_feeders_has_no_isolating_breaker():
    # Opening the breaker would take L2 out too, and leave L1 in service.
    repo = _repo(
        line("L1", "CN1", "CN2"),
        line("L2", "CN2", "CN4"),
        switch("Breaker", "B1", "CN2", "CN3"),
    )

    assert breakers_isolating(repo, "L1", 2) == []


def test_each_end_is_judged_on_its_own():
    repo = _repo(
        line("L1", "CN1", "CN2"),
        line("L2", "CN1", "CN4"),
        switch("Breaker", "B1", "CN2", "CN3"),
    )

    assert breakers_isolating(repo, "L1", 1) == []
    assert breakers_isolating(repo, "L1", 2) == ["B1"]


def test_equipment_behind_a_closed_disconnector_is_still_on_the_end():
    repo = _repo(
        line("L1", "CN1", "CN2"),
        switch("Disconnector", "D1", "CN2", "CN3", open=False),
        ("ConformLoad", "LD1", {}, [("CN3", True)]),
        switch("Breaker", "B1", "CN3", "CN4"),
    )

    assert breakers_isolating(repo, "L1", 2) == []


def test_equipment_behind_an_open_disconnector_is_not():
    repo = _repo(
        line("L1", "CN1", "CN2"),
        switch("Disconnector", "D1", "CN2", "CN3", open=True),
        ("ConformLoad", "LD1", {}, [("CN3", True)]),
        switch("Breaker", "B1", "CN2", "CN4"),
    )

    assert breakers_isolating(repo, "L1", 2) == ["B1"]


def test_equipment_with_its_terminal_disconnected_carries_nothing_so_does_not_block():
    repo = _repo(
        line("L1", "CN1", "CN2"),
        ("ConformLoad", "LD1", {}, [("CN2", False)]),
        switch("Breaker", "B1", "CN2", "CN3"),
    )

    assert breakers_isolating(repo, "L1", 2) == ["B1"]


def test_a_grounding_switch_on_the_end_is_other_equipment():
    repo = _repo(
        line("L1", "CN1", "CN2"),
        ("GroundDisconnector", "G1", {"open": False}, [("CN2", True)]),
        switch("Breaker", "B1", "CN2", "CN3"),
    )

    assert breakers_isolating(repo, "L1", 2) == []


def test_asking_for_an_end_the_equipment_does_not_have_is_an_error():
    repo = _repo(line("L1", "CN1", "CN2"))

    with pytest.raises(ValueError, match="L1 has no terminal 3"):
        breakers_isolating(repo, "L1", 3)


def test_switches_can_be_told_not_to_join_nodes():
    repo = _repo(
        switch("Breaker", "B1", "CN1", "CN2", open=False), _line_with(0.0, 0.0)
    )

    # The impedance-free line still joins CN1 and CN2; a switch alone would not.
    assert set(connectivity_buses(repo, switches=False).values()) == {"CN1"}
    repo = _repo(switch("Breaker", "B1", "CN1", "CN2", open=False))
    assert connectivity_buses(repo, switches=False) == {"CN1": "CN1", "CN2": "CN2"}


def test_a_line_with_no_impedance_can_be_told_not_to_join_nodes():
    repo = _repo(_line_with(0.0, 0.0))

    assert connectivity_buses(repo, zero_impedance_lines=False) == {
        "CN1": "CN1",
        "CN2": "CN2",
    }


def test_nodes_stay_apart_when_neither_switches_nor_lines_join_them():
    repo = _repo(
        switch("Breaker", "B1", "CN1", "CN2", open=False),
        _line_with(0.0, 0.0),
        line("L2", "CN2", "CN3"),
    )

    assert connectivity_buses(repo, switches=False, zero_impedance_lines=False) == {
        "CN1": "CN1",
        "CN2": "CN2",
        "CN3": "CN3",
    }


def test_a_chain_of_links_is_reached_from_either_end():
    links = [("A", "B"), ("B", "C")]

    assert reachable("A", links) == {"A", "B", "C"}
    assert reachable("C", links) == {"A", "B", "C"}


def test_a_link_has_no_direction():
    assert reachable("B", [("A", "B")]) == {"A", "B"}


def test_what_no_link_joins_to_the_start_is_not_reached():
    links = [("A", "B"), ("C", "D")]

    assert reachable("A", links) == {"A", "B"}


def test_a_branch_that_loops_back_is_reached_once():
    links = [("A", "B"), ("B", "C"), ("C", "A"), ("C", "D")]

    assert reachable("A", links) == {"A", "B", "C", "D"}


def test_a_start_that_nothing_links_reaches_only_itself():
    assert reachable("A", [("B", "C")]) == {"A"}
    assert reachable("A", []) == {"A"}
