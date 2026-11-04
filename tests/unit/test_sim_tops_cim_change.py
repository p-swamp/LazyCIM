"""What a switch or branch event says about the graph: ``cim_change``."""

from lazycim.sim.tops_live import Event, cim_change

IDS = {
    "switches": {"B1": "mrid-b1"},
    "lines": {"L1": "mrid-l1"},
    "transformers": {"T1": "mrid-t1"},
    "loads": {"LD1": "mrid-ld1"},
}


def test_opening_a_switch_is_switch_open_true():
    event = Event(1.5, "mrid-b1", "open")

    assert cim_change(IDS, event) == ("mrid-b1", "Switch.open", True, 1.5)


def test_closing_a_switch_is_switch_open_false():
    event = Event(2.0, "mrid-b1", "close")

    assert cim_change(IDS, event) == ("mrid-b1", "Switch.open", False, 2.0)


def test_disconnecting_a_line_or_transformer_is_connected_false():
    assert cim_change(IDS, Event(1.0, "mrid-l1", "disconnect")) == (
        "mrid-l1",
        "ACDCTerminal.connected",
        False,
        1.0,
    )
    assert cim_change(IDS, Event(1.0, "mrid-t1", "connect")) == (
        "mrid-t1",
        "ACDCTerminal.connected",
        True,
        1.0,
    )


def test_a_load_step_is_no_change_of_the_graph():
    assert cim_change(IDS, Event(1.0, "mrid-ld1", "set_power", {"P": 5.0})) is None
