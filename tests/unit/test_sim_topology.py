"""Buses from ConnectivityNodes merged through the switches that conduct."""

from lazycim import CIMRepository
from lazycim.backends.memory import InMemoryGraphBackend
from lazycim.sim.topology import connectivity_buses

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
