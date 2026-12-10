import pytest
from rdflib import Literal, URIRef

from lazycim.history import HistoryDivergedError
from lazycim.history.replay import Step, forward, reverse

S, P = URIRef("urn:uuid:s"), URIRef("urn:p")
A, B, C = ((S, P, Literal(v)) for v in "abc")


def test_forward_applies_each_step_in_order():
    steps = [
        Step(1, frozenset({B}), frozenset({A})),
        Step(2, frozenset({C}), frozenset({B})),
    ]

    assert forward({A}, steps, profile="SSH") == {C}


def test_reverse_undoes_each_step_from_the_last():
    steps = [
        Step(2, frozenset({C}), frozenset({B})),
        Step(1, frozenset({B}), frozenset({A})),
    ]

    assert reverse({C}, steps, profile="SSH") == {A}


def test_forward_refuses_a_removed_triple_that_is_absent():
    with pytest.raises(HistoryDivergedError) as caught:
        forward({B}, [Step(1, frozenset({C}), frozenset({A}))], profile="SSH")

    assert (
        caught.value.profile,
        caught.value.seq,
        caught.value.missing,
        caught.value.unexpected,
    ) == ("SSH", 1, 1, 0)


def test_forward_refuses_an_added_triple_that_is_already_present():
    with pytest.raises(HistoryDivergedError) as caught:
        forward({A, B}, [Step(3, frozenset({B}), frozenset({A}))], profile="EQ")

    assert (caught.value.seq, caught.value.missing, caught.value.unexpected) == (
        3,
        0,
        1,
    )


def test_reverse_refuses_an_added_triple_that_is_absent():
    with pytest.raises(HistoryDivergedError) as caught:
        reverse({A}, [Step(5, frozenset({C}), frozenset({B}))], profile="SSH")

    assert (caught.value.seq, caught.value.missing) == (5, 1)


def test_steps_out_of_order_are_a_programming_error():
    steps = [Step(2, frozenset(), frozenset()), Step(1, frozenset(), frozenset())]

    with pytest.raises(
        ValueError, match=r"^forward replay needs ascending seq, got 1 after 2$"
    ):
        forward(set(), steps, profile="SSH")


def test_the_input_state_is_not_changed():
    state = {A}
    forward(state, [Step(1, frozenset({B}), frozenset({A}))], profile="SSH")

    assert state == {A}
