import pytest
from rdflib import Literal, URIRef

from lazycim import GraphLayout, UnownedPredicateError
from lazycim.constants import RDF_TYPE
from lazycim.history import (
    DEFAULT_GRAPH,
    ChangeSet,
    ProfileDelta,
    quad,
)

CIM = "http://iec.ch/TC57/CIM100#"
EQ, SSH, EXT = "cgmes:model:EQ", "cgmes:model:SSH", "cgmes:model:EXT"
LAYOUT = GraphLayout(model={"EQ": EQ, "SSH": SSH}, unowned=EXT)
NAME, OPEN = f"{CIM}IdentifiedObject.name", f"{CIM}Switch.open"
A = "urn:uuid:a"
EQ_NAME = quad(A, NAME, Literal("A"), EQ)
SSH_OPEN = quad(A, OPEN, Literal("true"), SSH)
SSH_CLOSED = quad(A, OPEN, Literal("false"), SSH)


def test_quad_normalizes_the_object_to_the_term_the_backend_writes():
    assert quad(A, RDF_TYPE, f"{CIM}Breaker", EQ)[2] == URIRef(f"{CIM}Breaker")
    assert quad(A, OPEN, "false", SSH)[2] == Literal("false")
    assert quad(A, OPEN, True, SSH)[2] == Literal(True)


def test_from_quads_groups_by_profile():
    cs = ChangeSet.from_quads([EQ_NAME, SSH_OPEN], [SSH_CLOSED], LAYOUT)

    assert cs.profiles() == ("EQ", "SSH")
    assert cs.deltas["SSH"] == ProfileDelta(
        "SSH", SSH, frozenset({SSH_OPEN}), frozenset({SSH_CLOSED})
    )
    assert cs.deltas["EQ"].removed == frozenset()


def test_the_unowned_graph_is_the_unowned_profile():
    cs = ChangeSet.from_quads([quad(A, NAME, Literal("x"), EXT)], [], LAYOUT)

    assert cs.deltas["UNOWNED"].graph == EXT


@pytest.mark.parametrize("graph", ["cgmes:model:TP", DEFAULT_GRAPH])
def test_a_graph_outside_the_layout_is_refused(graph):
    with pytest.raises(UnownedPredicateError, match=r"Switch\.open"):
        ChangeSet.from_quads([quad(A, OPEN, Literal("x"), graph)], [], LAYOUT)


def test_without_a_layout_every_quad_is_in_the_default_profile():
    added = quad(A, OPEN, Literal("true"), DEFAULT_GRAPH)

    cs = ChangeSet.from_quads([added], [], None)

    assert cs.deltas == {
        "DEFAULT": ProfileDelta("DEFAULT", "", frozenset({added}), frozenset())
    }


def test_profiles_sharing_a_graph_resolve_to_the_first_keyword():
    shared = GraphLayout(model={"SV": "g", "SSH": "g"})

    cs = ChangeSet.from_quads([quad(A, OPEN, Literal("x"), "g")], [], shared)

    assert cs.profiles() == ("SSH",)


def test_a_quad_both_added_and_removed_is_refused():
    with pytest.raises(ValueError, match="both added and removed"):
        ChangeSet.from_quads([SSH_OPEN], [SSH_OPEN], LAYOUT)


def test_empty_deltas_are_dropped_and_an_empty_change_set_is_empty():
    cs = ChangeSet({"SSH": ProfileDelta("SSH", SSH, frozenset(), frozenset())})

    assert cs.deltas == {}
    assert cs.is_empty()
    assert cs.profiles() == ()


def test_inverse_swaps_added_and_removed_and_undoes_itself():
    cs = ChangeSet.from_quads([SSH_OPEN], [SSH_CLOSED], LAYOUT)

    assert cs.inverse().deltas["SSH"].added == frozenset({SSH_CLOSED})
    assert cs.inverse().deltas["SSH"].removed == frozenset({SSH_OPEN})
    assert cs.inverse().inverse() == cs


SSH_X = quad(A, NAME, Literal("x"), SSH)


def test_then_nets_two_change_sets():
    first = ChangeSet.from_quads([SSH_OPEN], [SSH_CLOSED], LAYOUT)
    second = ChangeSet.from_quads([SSH_X], [SSH_OPEN], LAYOUT)

    assert first.then(second) == ChangeSet.from_quads([SSH_X], [SSH_CLOSED], LAYOUT)


def test_a_change_then_its_inverse_is_nothing_either_way_round():
    cs = ChangeSet.from_quads([EQ_NAME, SSH_OPEN], [SSH_CLOSED], LAYOUT)

    assert cs.then(cs.inverse()).is_empty()
    assert cs.inverse().then(cs).is_empty()


def test_the_empty_change_set_is_neutral():
    cs = ChangeSet.from_quads([EQ_NAME], [SSH_CLOSED], LAYOUT)

    assert ChangeSet({}).then(cs) == cs == cs.then(ChangeSet({}))


def test_then_refuses_one_profile_in_two_graphs():
    other = ChangeSet(
        {"SSH": ProfileDelta("SSH", "elsewhere", frozenset({SSH_X}), frozenset())}
    )

    with pytest.raises(ValueError, match="SSH"):
        ChangeSet.from_quads([SSH_OPEN], [], LAYOUT).then(other)
