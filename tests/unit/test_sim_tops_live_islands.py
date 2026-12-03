"""What ``LiveTops`` builds of a model that keeps the parts the slack bus cannot reach.

``buildable`` reads a model dict only, so these need no ``tops`` extra; the
system TOPS builds from it is in ``tests/integration/test_live_tops_islands.py``.
"""

import pickle
from copy import deepcopy

from lazycim.sim import get_exporter
from lazycim.sim.tops_live import Built, buildable

from ..fixtures.sim_grid import add_bay, add_stub_line, tiny_grid


def kept(repo=None, **grid):
    return get_exporter("tops", repo or tiny_grid(**grid), unreachable="keep").build()


def build(sim):
    return buildable(sim.model, sim.ids["de_energised"])


def rows(table):
    header, *body = table
    return {row[0]: dict(zip(header, row, strict=True)) for row in body}


def test_a_grid_the_slack_bus_reaches_everywhere_is_built_as_it_is():
    sim = kept()

    built, left_out = build(sim)

    assert built == Built(sim.model, [])
    assert built.model is not sim.model
    assert left_out == {}


def test_a_bay_between_two_open_breakers_is_built_through_one_and_opened_at_once():
    repo = tiny_grid()
    add_bay(repo, first_open=True, second_open=True)
    sim = kept(repo)
    before = deepcopy(sim.model)

    built, left_out = build(sim)

    # One breaker is enough to reach the bay; closing both would put the bay
    # in parallel with the line, and opening them would shake the grid.
    switches = rows(built.model["switches"]["Switch"])
    assert {name: row["closed"] for name, row in switches.items()} == {
        "B1": True,
        "BX1": True,
        "BX2": False,
    }
    assert built.events == [("switches", "Switch", "BX1", "open")]
    assert left_out == {}
    assert sim.model == before


def test_a_stub_line_is_built_connected_and_disconnected_at_once():
    repo = tiny_grid()
    add_stub_line(repo, connected=False)

    built, left_out = build(kept(repo))

    assert rows(built.model["lines"])["L9"]["connected"] is True
    assert built.events == [("lines", "Line", "L9", "disconnect")]
    assert left_out == {}


def test_a_part_with_a_load_is_left_out():
    sim = kept(line_connected=False)

    built, left_out = build(sim)

    assert left_out == {
        "buses": {"B", "C"},
        "lines": {"L1"},
        "transformers": {"T1"},
        "loads": {"LD1"},
        "shunts": {"SH1"},
    }
    assert [row[0] for row in built.model["buses"][1:]] == ["A1", "A2"]
    assert built.events == []
    assert rows(sim.model["loads"]) != {}


def test_a_part_without_a_load_beside_one_with_a_load_goes_with_it():
    # D hangs off B by an out-of-service line, and B off the slack side by L1:
    # one part, with LD1 in it.
    repo = tiny_grid(line_connected=False)
    add_stub_line(repo, connected=False)

    _, left_out = build(kept(repo))

    assert left_out["buses"] == {"B", "C", "D"}
    assert left_out["lines"] == {"L1", "L9"}


def test_a_dead_bus_the_model_does_not_hold_is_nothing_to_build():
    sim = get_exporter("tops", tiny_grid(line_connected=False)).build()

    built, left_out = build(sim)

    assert sim.ids["de_energised"] == {"B": "CN-B", "C": "CN-C"}
    assert built == Built(sim.model, [])
    assert left_out == {}


def test_what_was_built_can_be_sent_to_another_process():
    repo = tiny_grid()
    add_bay(repo, first_open=True, second_open=True)
    built, _ = build(kept(repo))

    assert pickle.loads(pickle.dumps(built)) == built


def test_a_part_with_a_converter_is_left_out():
    pv = (
        "PowerElectronicsConnection",
        "PV9",
        {
            "node": "CN-D",
            "PowerElectronicsConnection_p": -1.0,
            "PowerElectronicsConnection_q": 0.0,
        },
    )
    repo = tiny_grid(extra=(pv,))
    add_stub_line(repo, connected=False)

    built, left_out = build(kept(repo))

    assert left_out == {"buses": {"D"}, "lines": {"L9"}, "vsc": {"PV9"}}
    assert built.events == []
    assert "vsc" not in built.model
