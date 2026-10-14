"""The TOPS exporter on the three-bus grid of ``tests/fixtures/sim_grid.py``."""

import pytest
from rdflib import Literal, URIRef

from lazycim import CachePolicy, L
from lazycim.constants import RDFS_SUBCLASS_OF
from lazycim.sim import RowChange, SimExportError, get_exporter
from lazycim.sim.tops import TopsExporter, disconnect_open_switches

from ..fixtures.sim_grid import CIM, ID, NAME, RDF_TYPE, tiny_grid


@pytest.fixture
def sim():
    return get_exporter("tops", tiny_grid()).build()


def _rows(table):
    """A TOPS table as a list of ``{column: value}`` dicts."""
    header, *rows = table
    return [dict(zip(header, row, strict=True)) for row in rows]


def test_a_load_whose_class_is_a_kind_of_energy_consumer_is_exported_once():
    # The CGMES vocabulary makes ConformLoad an EnergyConsumer; reading both
    # classes must not export the same load twice.
    repo = tiny_grid()
    repo.db.graph.add(
        (
            URIRef(f"{CIM}ConformLoad"),
            URIRef(RDFS_SUBCLASS_OF),
            URIRef(f"{CIM}EnergyConsumer"),
        )
    )

    sim = get_exporter("tops", repo).build()

    assert [row["name"] for row in _rows(sim.model["loads"])] == ["LD1"]


def test_tops_is_registered():
    assert isinstance(get_exporter("tops", tiny_grid()), TopsExporter)


def test_the_system_scalars_are_options_with_the_slack_at_the_largest_machine(sim):
    assert sim.model["base_mva"] == 1000
    assert sim.model["f"] == 50
    assert sim.model["slack_bus"] == "A1"


def test_the_scalars_can_be_set():
    sim = get_exporter("tops", tiny_grid(), base_mva=100, f=60, slack_bus="C").build()

    assert (sim.model["base_mva"], sim.model["f"], sim.model["slack_bus"]) == (
        100,
        60,
        "C",
    )


def test_buses_are_the_nodes_merged_through_closed_switches(sim):
    assert sim.model["buses"] == [["name", "V_n"], ["A1", 400], ["B", 400], ["C", 132]]
    assert sim.ids["buses"] == {"A1": "CN-A1", "B": "CN-B", "C": "CN-C"}


def test_every_node_maps_to_the_bus_it_was_merged_into(sim):
    # A1 and A2 are joined by the closed breaker B1; ids["buses"] only names A1.
    assert sim.ids["node_to_bus"] == {
        "CN-A1": "A1",
        "CN-A2": "A1",
        "CN-B": "B",
        "CN-C": "C",
    }


def test_a_line_is_in_ohm_between_the_buses_of_its_terminals(sim):
    assert sim.model["lines"] == [
        ["name", "from_bus", "to_bus", "unit", "R", "X", "B"],
        ["L1", "A1", "B", "Ohm", 1.6, 16.0, 0.0001],
    ]
    assert sim.ids["lines"] == {"L1": "L1"}


def test_a_transformer_is_per_unit_on_its_first_winding(sim):
    (row,) = _rows(sim.model["transformers"])

    assert row == {
        "name": "T1",
        "from_bus": "B",
        "to_bus": "C",
        "S_n": 300.0,
        "V_n_from": 400,
        "V_n_to": 132,
        "N_par": 1,
        "R": pytest.approx(0.4 * 300 / 400**2),
        "X": pytest.approx(24 * 300 / 400**2),
        "ratio_from": pytest.approx(1.0125),
        "ratio_to": 1,
    }
    assert sim.ids["transformers"] == {"T1": "T1"}


def test_without_a_tap_changer_the_ratio_follows_the_rated_voltages():
    repo = tiny_grid()
    tap = repo.from_mRID("T1-TAP")
    repo.delete(tap)
    repo.commit()

    (row,) = _rows(get_exporter("tops", repo).build().model["transformers"])

    assert row["ratio_from"] == pytest.approx(1.0)


# ======================================================
# Loads and shunts
# ======================================================


def test_a_load_is_its_consumption_at_its_bus(sim):
    assert sim.model["loads"] == [
        ["name", "bus", "P", "Q", "model"],
        ["LD1", "C", 50.0, 10.0, "Z"],
    ]
    assert sim.ids["loads"] == {"LD1": "LD1"}


def test_the_load_model_is_an_option():
    sim = get_exporter("tops", tiny_grid(), load_model="P").build()

    assert sim.model["loads"][1][-1] == "P"


def test_a_shunt_is_its_susceptance_in_mvar_at_nominal_voltage(sim):
    assert sim.model["shunts"] == [
        ["name", "bus", "V_n", "Q", "model"],
        ["SH1", "B", 400, pytest.approx(0.001 * 2 * 400**2), "Z"],
    ]
    assert sim.ids["shunts"] == {"SH1": "SH1"}


# ======================================================
# Generators
# ======================================================

GEN_HEADER = [
    "name",
    "bus",
    "S_n",
    "V_n",
    "P",
    "V",
    "H",
    "D",
    "X_d",
    "X_q",
    "X_d_t",
    "X_q_t",
    "X_d_st",
    "X_q_st",
    "T_d0_t",
    "T_q0_t",
    "T_d0_st",
    "T_q0_st",
]
DEFAULTS = dict(
    zip(
        GEN_HEADER[6:],
        [5.0, 0.0, 2.0, 1.9, 0.4, 0.8, 0.3, 0.3, 7.0, 0.7, 0.05, 0.035],
        strict=True,
    )
)


def test_a_machine_generates_what_the_graph_dispatches_at_its_voltage_target(sim):
    (row,) = sim.model["generators"]["GEN"][1:]

    assert sim.model["generators"]["GEN"][0] == GEN_HEADER
    assert row[:6] == ["G1", "A1", 500.0, 400, 300.0, pytest.approx(404 / 400)]
    assert sim.ids["generators"] == {"G1": "G1"}


def test_the_dynamics_of_a_machine_come_from_the_graph(sim):
    (row,) = sim.model["generators"]["GEN"][1:]

    assert row[6:] == [4.5, 0.0, 1.8, 1.7, 0.3, 0.55, 0.2, 0.25, 8.0, 0.4, 0.03, 0.05]


def test_defaults_give_dynamics_to_a_machine_that_has_none():
    sim = get_exporter(
        "tops", tiny_grid(with_dynamics=False), defaults=DEFAULTS
    ).build()

    (row,) = sim.model["generators"]["GEN"][1:]
    assert row[6:] == list(DEFAULTS.values())


def test_the_graph_wins_over_the_defaults():
    sim = get_exporter("tops", tiny_grid(), defaults={**DEFAULTS, "H": 99.0}).build()

    (row,) = sim.model["generators"]["GEN"][1:]
    assert row[6] == 4.5


def test_defaults_can_depend_on_the_machine():
    seen = []

    def defaults(name):
        seen.append(name)
        return DEFAULTS

    get_exporter("tops", tiny_grid(with_dynamics=False), defaults=defaults).build()

    assert seen == ["G1"]


def test_a_machine_with_no_dynamics_and_no_defaults_is_an_error():
    exporter = get_exporter("tops", tiny_grid(with_dynamics=False))

    with pytest.raises(SimExportError) as error:
        exporter.build()

    assert error.value.problems == [
        (
            "G1",
            "has no value for " + ", ".join(GEN_HEADER[6:]) + "; "
            "add dynamics to the graph or pass defaults",
        )
    ]


def test_a_machine_with_no_voltage_target_is_an_error():
    repo = tiny_grid()
    repo.delete(repo.from_mRID("RC-G1"))
    repo.commit()

    with pytest.raises(SimExportError) as error:
        get_exporter("tops", repo).build()

    assert error.value.problems == [("G1", "has no voltage target to regulate to")]


def test_a_model_with_no_machine_needs_a_slack_bus():
    repo = tiny_grid()
    repo.delete(repo.from_mRID("T-G1-1"))
    repo.delete(repo.from_mRID("G1"))
    repo.commit()

    with pytest.raises(SimExportError) as error:
        get_exporter("tops", repo).build()

    assert error.value.problems == [
        ("slack_bus", "no machine to take it from; pass one")
    ]
    assert get_exporter("tops", repo, slack_bus="B").build().model["slack_bus"] == "B"


def test_equipment_with_a_disconnected_terminal_is_left_out():
    sim = get_exporter("tops", tiny_grid(line_connected=False)).build()

    assert sim.model["lines"] == [["name", "from_bus", "to_bus", "unit", "R", "X", "B"]]
    assert sim.ids["lines"] == {}


def test_a_line_must_have_two_terminals():
    repo = tiny_grid()
    repo.delete(repo.from_mRID("T-L1-2"))
    repo.commit()

    with pytest.raises(SimExportError) as error:
        get_exporter("tops", repo).build()

    assert error.value.problems == [("L1", "has 1 terminals, expected 2")]


def test_a_line_with_no_impedance_is_absorbed_into_its_bus():
    sim = get_exporter("tops", tiny_grid(line_z=(0.0, 0.0))).build()

    assert [row[0] for row in sim.model["buses"][1:]] == ["A1", "C"]
    assert sim.model["lines"] == [["name", "from_bus", "to_bus", "unit", "R", "X", "B"]]
    assert sim.model["transformers"][1][1] == "A1"


def test_a_line_with_impedance_cannot_join_a_bus_to_itself():
    repo = tiny_grid(line_ends=("CN-A1", "CN-A2"))

    with pytest.raises(SimExportError) as error:
        get_exporter("tops", repo).build()

    assert error.value.problems == [("L1", "joins a bus to itself")]


# ----------------------------------------------------------------------
# switches_as_branches
# ----------------------------------------------------------------------


def _branches(**options):
    return get_exporter(
        "tops",
        tiny_grid(**options.pop("grid", {})),
        switches_as_branches=True,
        **options,
    ).build()


def _x(sim, name):
    return {row[0]: row[5] for row in sim.model["lines"][1:]}[name]


def test_with_switches_as_branches_every_node_is_a_bus():
    sim = _branches()

    assert sim.ids["buses"] == {
        "A1": "CN-A1",
        "A2": "CN-A2",
        "B": "CN-B",
        "C": "CN-C",
    }
    assert sim.ids["node_to_bus"] == {f"CN-{n}": n for n in ("A1", "A2", "B", "C")}


def test_a_closed_switch_is_a_near_zero_impedance_line_with_its_mrid_in_ids():
    sim = _branches()

    lines = {row[0]: row for row in sim.model["lines"][1:]}
    assert lines["B1"] == ["B1", "A1", "A2", "pu", 0.0, 1e-4, 0.0]
    assert sim.ids["lines"]["B1"] == "B1"
    assert sim.ids["lines"]["L1"] == "L1"


def test_the_switch_impedance_is_an_option():
    sim = _branches(switch_impedance=5e-3)

    assert _x(sim, "B1") == 5e-3


def test_an_open_switch_gets_a_huge_impedance_by_default():
    sim = _branches(grid={"breaker_open": True})

    lines = {row[0]: row for row in sim.model["lines"][1:]}
    assert lines["B1"][5] == 1e6
    assert sim.ids["open_switches"] == {"B1": "B1"}


def test_the_open_impedance_is_an_option():
    sim = _branches(grid={"breaker_open": True}, open_impedance=1e3)

    assert _x(sim, "B1") == 1e3


def test_post_init_keeps_an_open_switch_at_the_closed_impedance():
    sim = _branches(grid={"breaker_open": True}, open_switches="post_init")

    lines = {row[0]: row for row in sim.model["lines"][1:]}
    assert lines["B1"][5] == 1e-4
    assert sim.ids["open_switches"] == {"B1": "B1"}


def test_a_closed_switch_is_not_listed_as_open():
    assert _branches().ids["open_switches"] == {}


def test_an_unknown_open_switches_mode_is_an_error():
    with pytest.raises(ValueError, match="open_switches"):
        _branches(open_switches="later")


def test_disconnect_open_switches_trips_each_of_them_on_the_simulator():
    sim = _branches(grid={"breaker_open": True}, open_switches="post_init")
    calls = []

    class Line:
        def event(self, ps, name, event):
            calls.append((ps, name, event))

    ps = type("PS", (), {"lines": {"Line": Line()}})()
    disconnect_open_switches(ps, sim)

    assert calls == [(ps, "B1", "disconnect")]


def test_without_the_option_switches_stay_merged_and_are_not_lines(sim):
    assert "B1" not in sim.ids["lines"]
    assert "open_switches" not in sim.ids


def test_a_switch_named_like_a_line_gets_a_suffix():
    sim = get_exporter(
        "tops", tiny_grid(line_name="B1"), switches_as_branches=True
    ).build()

    assert sim.ids["lines"] == {"B1": "L1", "B1 [B1]": "B1"}


# ----------------------------------------------------------------------
# voltage_fallback
# ----------------------------------------------------------------------


def _without_target(**grid):
    repo = tiny_grid(**grid)
    repo.delete(repo.from_mRID("RC-G1"))
    repo.commit()
    return repo


def _v(sim):
    return _rows(sim.model["generators"]["GEN"])[0]["V"]


def test_the_nominal_fallback_regulates_to_one_per_unit():
    sim = get_exporter("tops", _without_target(), voltage_fallback="nominal").build()

    assert _v(sim) == 1.0


def test_the_sv_fallback_regulates_to_the_solved_voltage():
    repo = _without_target(sv_voltage=410.0)

    sim = get_exporter("tops", repo, voltage_fallback="sv").build()

    assert _v(sim) == 410.0 / 400


def test_the_sv_fallback_uses_the_nominal_voltage_when_the_graph_has_no_state():
    sim = get_exporter("tops", _without_target(), voltage_fallback="sv").build()

    assert _v(sim) == 1.0


def test_a_voltage_target_wins_over_the_fallback():
    sim = get_exporter(
        "tops", tiny_grid(sv_voltage=410.0), voltage_fallback="sv"
    ).build()

    assert _v(sim) == 404.0 / 400


def test_an_unknown_voltage_fallback_is_an_error():
    with pytest.raises(ValueError, match="voltage_fallback"):
        get_exporter("tops", tiny_grid(), voltage_fallback="guess").build()


def test_a_zero_solved_voltage_is_no_state_at_all():
    # A dead node is stored with v = 0; regulating a machine to it would be absurd.
    repo = _without_target(sv_voltage=0.0)

    sim = get_exporter("tops", repo, voltage_fallback="sv").build()

    assert _v(sim) == 1.0


# ----------------------------------------------------------------------
# plls
# ----------------------------------------------------------------------


def test_plls_adds_one_pll_per_bus_named_after_it():
    sim = get_exporter("tops", tiny_grid(), plls=True).build()

    assert sim.model["pll"] == {
        "PLL1": [
            ["name", "T_filter", "bus"],
            ["A1", 0.1, "A1"],
            ["B", 0.1, "B"],
            ["C", 0.1, "C"],
        ]
    }
    assert sim.ids["plls"] == {"A1": "CN-A1", "B": "CN-B", "C": "CN-C"}


def test_there_are_no_plls_by_default(sim):
    assert "pll" not in sim.model
    assert "plls" not in sim.ids


def test_the_pll_parameters_can_be_given_as_a_dict():
    sim = get_exporter("tops", tiny_grid(), plls={"T_filter": 0.05}).build()

    assert {row[1] for row in sim.model["pll"]["PLL1"][1:]} == {0.05}


def test_an_unknown_pll_parameter_is_an_error():
    with pytest.raises(ValueError, match="plls"):
        get_exporter("tops", tiny_grid(), plls={"K_p": 1}).build()


def test_plls_follow_the_buses_of_switches_as_branches():
    sim = get_exporter(
        "tops", tiny_grid(), plls=True, switches_as_branches=True
    ).build()

    assert [row[0] for row in sim.model["pll"]["PLL1"][1:]] == ["A1", "A2", "B", "C"]


def test_plls_false_adds_none():
    sim = get_exporter("tops", tiny_grid(), plls=False).build()

    assert "pll" not in sim.model


# ======================================================
# Refreshing
# ======================================================

LOAD = "http://grid/LD1"


@pytest.fixture
def watched(clock):
    """A grid whose loads expire after ten seconds and nothing else does."""
    repo = tiny_grid(cache_policy=CachePolicy({L.ConformLoad: 10}), clock=clock)
    exporter = get_exporter("tops", repo)
    return repo, exporter, exporter.build()


def write(repo, uri: str, predicate: str, value) -> None:
    """Change a value in the store, as another writer would."""
    repo.db.graph.set((URIRef(uri), URIRef(f"{CIM}{predicate}"), Literal(value)))


def test_a_refresh_with_nothing_expired_costs_no_query(watched):
    repo, exporter, _ = watched

    with repo.measure() as work:
        delta = exporter.refresh()

    assert work.queries == 0
    assert not delta


def test_a_refresh_reports_the_load_that_changed_in_the_store(watched, clock):
    repo, exporter, sim = watched
    write(repo, LOAD, "EnergyConsumer.p", 60.0)
    clock.advance(10)

    delta = exporter.refresh()

    assert delta.changes == [RowChange("loads", "LD1", "LD1", "P", old=50.0, new=60.0)]
    assert sim.model["loads"][1][2] == 60.0
    assert not delta.rebuilt


def test_a_refresh_reads_only_what_the_policy_expired(watched, clock):
    repo, exporter, _ = watched
    write(repo, LOAD, "EnergyConsumer.p", 60.0)
    clock.advance(10)

    with repo.measure() as work:
        exporter.refresh()

    assert work.queries == 2


def test_a_refresh_does_not_see_what_the_policy_keeps(watched, clock):
    repo, exporter, sim = watched
    write(repo, "http://grid/L1", "ACLineSegment.r", 9.0)
    clock.advance(10)

    assert not exporter.refresh()
    assert sim.model["lines"][1][4] == 1.6


def test_a_terminal_that_opens_takes_its_line_out_and_says_to_start_over(clock):
    repo = tiny_grid(cache_policy=CachePolicy({L.Terminal: 10}), clock=clock)
    exporter = get_exporter("tops", repo)
    sim = exporter.build()
    write(repo, "http://grid/T-L1-2", "ACDCTerminal.connected", False)
    clock.advance(10)

    delta = exporter.refresh()

    assert delta.removed == [("lines", "L1")]
    assert sim.model["lines"] == [sim.model["lines"][0]]
    assert delta.rebuilt
    assert delta.reason == "rows were added or removed"


def add_load(repo, mrid: str, node: str, p: float, q: float) -> None:
    """Commit a load with one terminal behind the repository's back."""
    graph = repo.db.graph
    load, terminal = URIRef(f"http://grid/{mrid}"), URIRef(f"http://grid/T-{mrid}-1")
    for subject, predicate, value in (
        (load, RDF_TYPE, URIRef(f"{CIM}ConformLoad")),
        (load, ID, Literal(mrid)),
        (load, NAME, Literal(mrid)),
        (load, f"{CIM}EnergyConsumer.p", Literal(p)),
        (load, f"{CIM}EnergyConsumer.q", Literal(q)),
        (terminal, RDF_TYPE, URIRef(f"{CIM}Terminal")),
        (terminal, ID, Literal(f"T-{mrid}-1")),
        (terminal, f"{CIM}Terminal.ConductingEquipment", load),
        (terminal, f"{CIM}Terminal.ConnectivityNode", URIRef(f"http://grid/{node}")),
        (terminal, f"{CIM}Terminal.sequenceNumber", Literal(1)),
        (terminal, f"{CIM}ACDCTerminal.connected", Literal(True)),
    ):
        graph.add((subject, URIRef(predicate), value))


def test_a_refresh_can_look_for_equipment_the_store_gained(watched):
    repo, exporter, sim = watched
    add_load(repo, "LD9", "CN-C", p=5.0, q=1.0)

    assert not exporter.refresh()
    delta = exporter.refresh(members=True)

    assert ("loads", "LD9") in delta.added
    assert delta.rebuilt
    assert [row[0] for row in sim.model["loads"][1:]] == ["LD1", "LD9"]
