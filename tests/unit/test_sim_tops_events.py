"""Events that name CIM objects, turned into what TOPS's event schedule takes."""

import pandas as pd
import pytest

from lazycim.sim.tops_live import Event, resolve_events, target

IDS = {
    "lines": {"L1": "m-line"},
    "transformers": {"T1": "m-trafo"},
    "switches": {"B1": "m-switch"},
    "loads": {"LD1": "m-load"},
    "generators": {"G1": "m-gen"},
}
HEADER = ["t", "object", "action"]


@pytest.mark.parametrize(
    ("mrid", "expected"),
    [
        ("m-line", ("lines", "Line", "L1")),
        ("m-trafo", ("trafos", "Trafo", "T1")),
        ("m-switch", ("switches", "Switch", "B1")),
        ("m-load", ("loads", "Load", "LD1")),
    ],
)
def test_an_object_is_the_unit_of_a_tops_model(mrid, expected):
    assert target(IDS, mrid) == expected


def test_an_object_the_simulation_does_not_hold_has_no_target():
    assert target(IDS, "m-gen") is None
    assert target(IDS, "m-nothing") is None


@pytest.mark.parametrize("name", ["L1", "m-line"])
def test_an_event_names_its_object_by_name_or_by_mrid(name):
    (event,) = resolve_events(IDS, [HEADER, [1.5, name, "disconnect"]])

    assert event == Event(1.5, "m-line", "disconnect", {})


@pytest.mark.parametrize(
    ("name", "action", "kwargs"),
    [
        ("T1", "connect", {}),
        ("B1", "open", {}),
        ("B1", "close", {}),
        ("LD1", "set_power", {"P": 60.0}),
    ],
)
def test_each_kind_of_object_takes_the_actions_tops_has_for_it(name, action, kwargs):
    table = [[*HEADER, "kwargs"], [0.0, name, action, kwargs or None]]

    (event,) = resolve_events(IDS, table)

    assert (event.action, event.kwargs) == (action, kwargs)


@pytest.mark.parametrize(
    ("name", "action", "kind"),
    [
        ("L1", "open", "line"),
        ("B1", "disconnect", "switch"),
        ("LD1", "close", "load"),
        ("T1", "set_power", "transformer"),
    ],
)
def test_an_action_the_object_has_no_event_for_is_refused(name, action, kind):
    with pytest.raises(ValueError, match=rf"^{kind} {name} has no event {action!r}$"):
        resolve_events(IDS, [HEADER, [0.0, name, action]])


def test_an_object_that_is_not_in_the_simulation_is_refused():
    with pytest.raises(ValueError, match=r"^no object 'G1' that an event can act on$"):
        resolve_events(IDS, [HEADER, [0.0, "G1", "open"]])


def test_a_name_two_objects_share_is_refused():
    ids = {"lines": {"X": "m-line"}, "switches": {"X": "m-switch"}}

    with pytest.raises(
        ValueError, match=r"^'X' names a line and a switch: give its mRID$"
    ):
        resolve_events(ids, [HEADER, [0.0, "X", "open"]])


def test_events_come_out_in_the_order_of_their_time():
    table = [
        HEADER,
        [2.0, "B1", "close"],
        [1.0, "L1", "disconnect"],
        [1.0, "T1", "disconnect"],
    ]

    events = resolve_events(IDS, table)

    assert [(e.t, e.mrid) for e in events] == [
        (1.0, "m-line"),
        (1.0, "m-trafo"),
        (2.0, "m-switch"),
    ]


@pytest.mark.parametrize("header", [["t", "object"], ["t", "unit", "action"], []])
def test_a_table_needs_a_time_an_object_and_an_action(header):
    with pytest.raises(
        ValueError, match=r"^an event table needs t, object and action$"
    ):
        resolve_events(IDS, [header])


def test_a_data_frame_is_as_good_as_a_list():
    frame = pd.DataFrame(
        {"t": [1.0], "object": ["L1"], "action": ["connect"], "kwargs": [None]}
    )

    assert resolve_events(IDS, frame) == [Event(1.0, "m-line", "connect", {})]


def test_no_table_is_no_events():
    assert resolve_events(IDS, None) == []
    assert resolve_events(IDS, [HEADER]) == []
