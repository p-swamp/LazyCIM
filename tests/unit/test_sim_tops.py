"""The TOPS exporter on the three-bus grid of ``tests/fixtures/sim_grid.py``."""

from copy import deepcopy

import pytest
from rdflib import Literal, URIRef

from lazycim import CachePolicy, L
from lazycim.constants import RDFS_SUBCLASS_OF
from lazycim.sim import RowChange, SimExportError, get_exporter
from lazycim.sim.tops import TopsExporter, drop_unreachable

from ..fixtures.sim_grid import CIM, ID, NAME, RDF_TYPE, tiny_grid, uri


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


def test_a_breaker_typed_as_switch_and_breaker_is_exported_once():
    # A breaker read both as a Switch and as a Breaker must not become two
    # parallel rows: opening one would leave the other closed.
    repo = tiny_grid()
    repo.db.graph.add((URIRef(uri("B1")), URIRef(RDF_TYPE), URIRef(f"{CIM}Switch")))
    repo.refresh_all()

    sim = get_exporter("tops", repo).build()

    assert [row["name"] for row in _rows(sim.model["switches"]["Switch"])] == ["B1"]
    assert sim.ids["switches"] == {"B1": "B1"}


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


def test_buses_are_the_nodes_merged_through_closed_switches_in_bus_branch():
    sim = get_exporter("tops", tiny_grid(), topology="bus_branch").build()

    assert sim.model["buses"] == [["name", "V_n"], ["A1", 400], ["B", 400], ["C", 132]]
    assert sim.ids["buses"] == {"A1": "CN-A1", "B": "CN-B", "C": "CN-C"}


def test_every_node_maps_to_the_bus_it_was_merged_into():
    sim = get_exporter("tops", tiny_grid(), topology="bus_branch").build()
    # A1 and A2 are joined by the closed breaker B1; ids["buses"] only names A1.
    assert sim.ids["node_to_bus"] == {
        "CN-A1": "A1",
        "CN-A2": "A1",
        "CN-B": "B",
        "CN-C": "C",
    }


def test_a_line_is_in_ohm_between_the_buses_of_its_terminals(sim):
    assert sim.model["lines"] == [
        ["name", "from_bus", "to_bus", "unit", "R", "X", "B", "connected"],
        ["L1", "A2", "B", "Ohm", 1.6, 16.0, 0.0001, True],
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
        "connected": True,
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


def test_a_line_must_have_two_terminals():
    repo = tiny_grid()
    repo.delete(repo.from_mRID("T-L1-2"))
    repo.commit()

    with pytest.raises(SimExportError) as error:
        get_exporter("tops", repo).build()

    assert error.value.problems == [("L1", "has 1 terminals, expected 2")]


def test_a_line_with_no_impedance_is_absorbed_into_its_bus_in_bus_branch():
    sim = get_exporter(
        "tops", tiny_grid(line_z=(0.0, 0.0)), topology="bus_branch"
    ).build()

    assert [row[0] for row in sim.model["buses"][1:]] == ["A1", "C"]
    assert sim.model["lines"] == [
        ["name", "from_bus", "to_bus", "unit", "R", "X", "B", "connected"]
    ]
    assert sim.model["transformers"][1][1] == "A1"


def test_a_line_with_impedance_cannot_join_a_bus_to_itself():
    repo = tiny_grid(line_ends=("CN-A1", "CN-A2"))

    with pytest.raises(SimExportError) as error:
        get_exporter("tops", repo, topology="bus_branch").build()

    assert error.value.problems == [("L1", "joins a bus to itself")]


# ----------------------------------------------------------------------
# topology and switches
# ----------------------------------------------------------------------

SWITCH_HEADER = ["name", "from_bus", "to_bus", "closed", "y"]

#: What a closed switch is by default: a series reactance of 1e-4 per unit.
INDUCTIVE = -1e4j


def _topology(**options):
    return get_exporter("tops", tiny_grid(**options.pop("grid", {})), **options).build()


def _switches(sim):
    """The rows of the ``Switch`` table as ``{column: value}`` dicts, by name,
    without their admittance."""
    rows = _rows(sim.model["switches"]["Switch"])
    return sorted(
        ({k: v for k, v in row.items() if k != "y"} for row in rows),
        key=lambda row: row["name"],
    )


def test_by_default_every_node_is_a_bus():
    sim = _topology()

    assert sim.ids["buses"] == {
        "A1": "CN-A1",
        "A2": "CN-A2",
        "B": "CN-B",
        "C": "CN-C",
    }
    assert sim.ids["node_to_bus"] == {f"CN-{n}": n for n in ("A1", "A2", "B", "C")}


def test_bus_branch_merges_the_nodes_a_closed_switch_joins():
    sim = _topology(topology="bus_branch")

    assert sim.ids["buses"] == {"A1": "CN-A1", "B": "CN-B", "C": "CN-C"}
    assert sim.ids["node_to_bus"]["CN-A2"] == "A1"


def test_bus_branch_exports_no_switch_at_all():
    sim = _topology(topology="bus_branch")

    assert "switches" not in sim.model
    assert sim.ids["switches"] == {}


def test_an_unknown_topology_is_an_error():
    with pytest.raises(
        ValueError,
        match=r"^topology must be one of \('node_breaker', 'bus_branch'\), not 'bus'$",
    ):
        _topology(topology="bus")


def test_a_closed_switch_is_a_switch_row_with_its_mrid_in_ids():
    sim = _topology()

    assert sim.model["switches"] == {
        "Switch": [SWITCH_HEADER, ["B1", "A1", "A2", True, INDUCTIVE]]
    }
    assert sim.ids["switches"] == {"B1": "B1"}
    assert "B1" not in sim.ids["lines"]


def test_an_open_switch_is_a_switch_that_is_not_closed():
    sim = _topology(grid={"breaker_open": True, "parallel_breaker": True})

    assert _switches(sim) == [
        {"name": "B1", "from_bus": "A1", "to_bus": "A2", "closed": False},
        {"name": "B1b", "from_bus": "A1", "to_bus": "A2", "closed": True},
    ]


def test_a_switch_with_a_disconnected_terminal_is_not_closed():
    repo = tiny_grid(parallel_breaker=True)
    write(repo, "http://grid/T-B1-2", "ACDCTerminal.connected", False)

    sim = get_exporter("tops", repo).build()

    assert {row["name"]: row["closed"] for row in _switches(sim)} == {
        "B1": False,
        "B1b": True,
    }


def test_a_switch_with_one_terminal_is_not_exported():
    repo = tiny_grid()
    repo.delete(repo.from_mRID("T-B1-2"))
    repo.commit()

    sim = get_exporter("tops", repo).build()

    assert "switches" not in sim.model
    assert sim.ids["switches"] == {}


def test_a_closed_switch_is_a_series_reactance_unless_told_otherwise():
    """A conductance alone leaves the load flow of a grid with a chain of
    switches between its machines singular, whatever its size."""
    (row,) = _rows(_topology().model["switches"]["Switch"])

    assert row["y"] == INDUCTIVE


def test_a_positive_switch_admittance_is_the_reactive_admittance_of_that_size():
    sim = _topology(switch_admittance=1e3)

    assert _rows(sim.model["switches"]["Switch"])[0]["y"] == -1000j


def test_a_complex_switch_admittance_is_taken_as_it_is():
    sim = _topology(switch_admittance=1e4 - 1e4j)

    assert _rows(sim.model["switches"]["Switch"])[0]["y"] == 1e4 - 1e4j


@pytest.mark.parametrize("value", [0, -1.0])
def test_a_switch_admittance_must_be_positive(value):
    with pytest.raises(ValueError, match=r"^switch_admittance must be positive$"):
        _topology(switch_admittance=value)


def test_a_switch_admittance_cannot_be_zero():
    with pytest.raises(ValueError, match=r"^switch_admittance must not be zero$"):
        _topology(switch_admittance=0j)


def test_a_line_with_no_impedance_is_a_switch_that_points_at_the_line():
    sim = _topology(grid={"line_z": (0.0, 0.0)})

    assert sim.model["lines"] == [
        ["name", "from_bus", "to_bus", "unit", "R", "X", "B", "connected"]
    ]
    assert _switches(sim) == [
        {"name": "B1", "from_bus": "A1", "to_bus": "A2", "closed": True},
        {"name": "L1", "from_bus": "A2", "to_bus": "B", "closed": True},
    ]
    assert sim.ids["switches"] == {"B1": "B1", "L1": "L1"}
    assert sim.ids["lines"] == {}


def test_a_line_with_no_impedance_and_a_disconnected_terminal_is_not_closed():
    sim = _topology(
        grid={"line_z": (0.0, 0.0), "line_connected": False, "parallel_line": True}
    )

    assert [(r["name"], r["closed"]) for r in _switches(sim)] == [
        ("B1", True),
        ("L1", False),
        ("L1b", True),
    ]


def test_a_line_with_no_impedance_must_have_two_terminals():
    repo = tiny_grid(line_z=(0.0, 0.0))
    repo.delete(repo.from_mRID("T-L1-2"))
    repo.commit()

    with pytest.raises(SimExportError) as error:
        get_exporter("tops", repo).build()

    assert error.value.problems == [("L1", "has 1 terminals, expected 2")]


def test_a_switch_named_like_a_line_gets_a_suffix():
    sim = _topology(grid={"line_name": "B1"})

    assert sim.ids["lines"] == {"B1": "L1"}
    assert sim.ids["switches"] == {"B1 [B1]": "B1"}


@pytest.mark.parametrize(
    ("option", "value", "instead"),
    [
        (
            "switches_as_branches",
            True,
            'switches are Switch rows by default; topology="bus_branch" merges them',
        ),
        ("open_switches", "post_init", "an open switch is a Switch with closed=False"),
        ("open_impedance", 1e3, "an open switch is a Switch with closed=False"),
        (
            "switch_impedance",
            1e-3,
            "a closed switch has the admittance switch_admittance",
        ),
    ],
)
def test_a_removed_option_is_an_error_that_says_what_replaced_it(
    option, value, instead
):
    with pytest.raises(ValueError) as error:
        _topology(**{option: value})

    assert str(error.value) == f"{option} was removed: {instead}"


# ----------------------------------------------------------------------
# out of service
# ----------------------------------------------------------------------


def _out(**options):
    return get_exporter("tops", tiny_grid(**options.pop("grid", {})), **options).build()


def _disconnect(repo, terminal: str):
    write(repo, f"http://grid/{terminal}", "ACDCTerminal.connected", False)


def add_stub_line(repo, *, connected: bool) -> None:
    """Commit a line ``L9`` from B to a node ``D`` that nothing else reaches."""
    graph = repo.db.graph
    node, line = URIRef("http://grid/CN-D"), URIRef("http://grid/L9")
    for subject, predicate, value in (
        (node, RDF_TYPE, URIRef(f"{CIM}ConnectivityNode")),
        (node, ID, Literal("CN-D")),
        (node, NAME, Literal("D")),
        (
            node,
            f"{CIM}ConnectivityNode.ConnectivityNodeContainer",
            URIRef("http://grid/VL-400"),
        ),
        (line, RDF_TYPE, URIRef(f"{CIM}ACLineSegment")),
        (line, ID, Literal("L9")),
        (line, NAME, Literal("L9")),
        (line, f"{CIM}ACLineSegment.r", Literal(1.0)),
        (line, f"{CIM}ACLineSegment.x", Literal(10.0)),
        (line, f"{CIM}ACLineSegment.bch", Literal(0.0001)),
    ):
        graph.add((subject, URIRef(predicate), value))
    for number, at, on in ((1, "CN-B", True), (2, "CN-D", connected)):
        terminal = URIRef(f"http://grid/T-L9-{number}")
        for predicate, value in (
            (RDF_TYPE, URIRef(f"{CIM}Terminal")),
            (ID, Literal(f"T-L9-{number}")),
            (f"{CIM}Terminal.ConductingEquipment", line),
            (f"{CIM}Terminal.ConnectivityNode", URIRef(f"http://grid/{at}")),
            (f"{CIM}Terminal.sequenceNumber", Literal(number)),
            (f"{CIM}ACDCTerminal.connected", Literal(on)),
        ):
            graph.add((terminal, URIRef(predicate), value))


def test_a_branch_is_in_service_while_its_terminals_are_connected(sim):
    assert [row["connected"] for row in _rows(sim.model["lines"])] == [True]
    assert [row["connected"] for row in _rows(sim.model["transformers"])] == [True]
    assert sim.ids["out_of_service"] == {}


def test_a_line_with_a_disconnected_terminal_stays_as_a_row_out_of_service():
    sim = _out(grid={"line_connected": False, "parallel_line": True})

    rows = {row["name"]: row for row in _rows(sim.model["lines"])}
    assert (rows["L1"]["from_bus"], rows["L1"]["to_bus"], rows["L1"]["connected"]) == (
        "A2",
        "B",
        False,
    )
    assert rows["L1b"]["connected"] is True
    assert sim.ids["lines"] == {"L1": "L1", "L1b": "L1b"}


def test_a_transformer_with_a_disconnected_terminal_stays_as_a_row_out_of_service():
    repo = tiny_grid(parallel_transformer=True)
    _disconnect(repo, "T-T1-2")

    rows = _rows(get_exporter("tops", repo).build().model["transformers"])
    (row,) = (row for row in rows if row["name"] == "T1")

    assert row["connected"] is False
    # Its values stay set, so that connecting it has something to stamp.
    assert row["ratio_from"] == pytest.approx(1.0125)


def test_a_bus_that_only_an_out_of_service_line_reaches_is_de_energised():
    repo = tiny_grid()
    add_stub_line(repo, connected=False)

    sim = get_exporter("tops", repo).build()

    assert "D" not in _bus_names(sim)
    assert sim.ids["de_energised"] == {"D": "CN-D"}
    assert [row["name"] for row in _rows(sim.model["lines"])] == ["L1"]
    assert sim.ids["out_of_service"] == {}


def test_loads_shunts_and_machines_with_a_disconnected_terminal_are_left_out():
    repo = tiny_grid()
    _disconnect(repo, "T-SH1-1")
    _disconnect(repo, "T-G1-1")

    sim = get_exporter("tops", repo, slack_bus="B").build()

    assert [row["name"] for row in _rows(sim.model["loads"])] == ["LD1"]
    assert _rows(sim.model["shunts"]) == []
    assert _rows(sim.model["generators"]["GEN"]) == []


def test_every_branch_that_carries_no_current_is_listed_by_mrid_with_its_table():
    repo = tiny_grid(
        breaker_open=True,
        line_connected=False,
        parallel_breaker=True,
        parallel_line=True,
        parallel_transformer=True,
    )
    _disconnect(repo, "T-T1-1")

    sim = get_exporter("tops", repo).build()

    assert sim.ids["out_of_service"] == {
        "L1": "lines",
        "T1": "transformers",
        "B1": "switches",
    }


def test_a_line_with_no_impedance_that_is_out_of_service_is_listed_as_a_switch():
    sim = _out(
        grid={"line_z": (0.0, 0.0), "line_connected": False, "parallel_line": True}
    )

    assert sim.ids["out_of_service"] == {"L1": "switches"}


def test_in_bus_branch_an_out_of_service_line_with_no_impedance_has_no_row():
    """It is no branch, and it joined nothing, so there is nothing to keep."""
    sim = _out(
        grid={"line_z": (0.0, 0.0), "line_connected": False}, topology="bus_branch"
    )

    assert _rows(sim.model["lines"]) == []
    assert sim.ids["out_of_service"] == {}


def test_in_bus_branch_an_out_of_service_line_inside_one_bus_has_no_row():
    """A closed switch merges its ends, and TOPS has no branch from a bus to itself."""
    sim = _out(
        grid={"line_ends": ("CN-A1", "CN-A2"), "line_connected": False},
        topology="bus_branch",
    )

    assert _rows(sim.model["lines"]) == []


def test_an_out_of_service_line_with_no_impedance_data_is_an_error_like_any_other():
    repo = tiny_grid(line_connected=False)
    repo.db.graph.remove(
        (URIRef("http://grid/L1"), URIRef(f"{CIM}ACLineSegment.r"), None)
    )

    with pytest.raises(SimExportError) as error:
        get_exporter("tops", repo).build()

    assert error.value.problems == [("L1", "has no r, x or bch")]


# ----------------------------------------------------------------------
# de-energised
# ----------------------------------------------------------------------

GOVERNOR = (
    "GovSteam0",
    {
        "r": 0.05,
        "t1": 0.5,
        "t2": 2.0,
        "t3": 7.0,
        "vmax": 1.0,
        "vmin": 0.0,
        "dt": 0.1,
        "mwbase": 500.0,
    },
)


def add_bay(repo, *, first_open: bool, second_open: bool) -> None:
    """Commit a node ``X`` between two breakers: ``BX1`` from A2, ``BX2`` to B."""
    graph = repo.db.graph
    node = URIRef("http://grid/CN-X")
    for predicate, value in (
        (RDF_TYPE, URIRef(f"{CIM}ConnectivityNode")),
        (ID, Literal("CN-X")),
        (NAME, Literal("X")),
        (
            f"{CIM}ConnectivityNode.ConnectivityNodeContainer",
            URIRef("http://grid/VL-400"),
        ),
    ):
        graph.add((node, URIRef(predicate), value))
    for name, ends, is_open in (
        ("BX1", ("CN-A2", "CN-X"), first_open),
        ("BX2", ("CN-X", "CN-B"), second_open),
    ):
        breaker = URIRef(f"http://grid/{name}")
        for predicate, value in (
            (RDF_TYPE, URIRef(f"{CIM}Breaker")),
            (ID, Literal(name)),
            (NAME, Literal(name)),
            (f"{CIM}Switch.open", Literal(is_open)),
        ):
            graph.add((breaker, URIRef(predicate), value))
        for number, at in enumerate(ends, start=1):
            terminal = URIRef(f"http://grid/T-{name}-{number}")
            for predicate, value in (
                (RDF_TYPE, URIRef(f"{CIM}Terminal")),
                (ID, Literal(f"T-{name}-{number}")),
                (f"{CIM}Terminal.ConductingEquipment", breaker),
                (f"{CIM}Terminal.ConnectivityNode", URIRef(f"http://grid/{at}")),
                (f"{CIM}Terminal.sequenceNumber", Literal(number)),
                (f"{CIM}ACDCTerminal.connected", Literal(True)),
            ):
                graph.add((terminal, URIRef(predicate), value))


def _bus_names(sim):
    return [row[0] for row in sim.model["buses"][1:]]


def test_nothing_is_de_energised_when_the_slack_bus_reaches_everything(sim):
    assert sim.ids["de_energised"] == {}


def test_a_substation_cut_off_by_its_only_line_is_left_out_with_all_that_is_on_it():
    sim = _out(grid={"line_connected": False})

    assert _bus_names(sim) == ["A1", "A2"]
    assert sim.ids["de_energised"] == {"B": "CN-B", "C": "CN-C"}
    # The line has one end de-energised, and TOPS has no row for half a branch.
    for table in ("lines", "transformers", "loads", "shunts"):
        assert _rows(sim.model[table]) == []
        assert sim.ids[table] == {}
    assert [row["name"] for row in _switches(sim)] == ["B1"]
    assert sim.ids["out_of_service"] == {}


def test_a_bus_branch_model_leaves_out_a_cut_off_substation_too():
    sim = _out(grid={"line_connected": False}, topology="bus_branch")

    assert _bus_names(sim) == ["A1"]
    assert sim.ids["de_energised"] == {"B": "CN-B", "C": "CN-C"}
    assert _rows(sim.model["transformers"]) == []


def test_a_bay_between_two_open_breakers_is_left_out_with_both():
    repo = tiny_grid()
    add_bay(repo, first_open=True, second_open=True)

    sim = get_exporter("tops", repo).build()

    assert _bus_names(sim) == ["A1", "A2", "B", "C"]
    assert sim.ids["de_energised"] == {"X": "CN-X"}
    assert [row["name"] for row in _switches(sim)] == ["B1"]
    assert sim.ids["switches"] == {"B1": "B1"}
    assert sim.ids["out_of_service"] == {}


def test_a_bay_with_one_closed_end_is_energised_and_keeps_its_open_breaker():
    repo = tiny_grid()
    add_bay(repo, first_open=False, second_open=True)

    sim = get_exporter("tops", repo).build()

    assert "X" in _bus_names(sim)
    assert sim.ids["de_energised"] == {}
    assert {row["name"]: row["closed"] for row in _switches(sim)} == {
        "B1": True,
        "BX1": True,
        "BX2": False,
    }
    assert sim.ids["out_of_service"] == {"BX2": "switches"}


def test_the_nodes_of_a_de_energised_bus_still_map_to_it():
    sim = _out(grid={"line_connected": False})

    assert sim.ids["node_to_bus"] == {f"CN-{n}": n for n in ("A1", "A2", "B", "C")}


def test_machines_their_controllers_and_plls_on_a_de_energised_bus_are_left_out():
    # The slack at C leaves the side of G1, A1 and A2, cut off from it.
    sim = _out(
        grid={"line_connected": False, "governor": GOVERNOR}, slack_bus="C", plls=True
    )

    assert sim.model["slack_bus"] == "C"
    assert sim.ids["de_energised"] == {"A1": "CN-A1", "A2": "CN-A2"}
    assert _rows(sim.model["generators"]["GEN"]) == []
    assert sim.ids["generators"] == {}
    assert "gov" not in sim.model
    assert sim.ids["gov"] == {}
    assert [row[0] for row in sim.model["pll"]["PLL1"][1:]] == ["B", "C"]
    assert sim.ids["plls"] == {"B": "CN-B", "C": "CN-C"}


# unreachable="keep": the same grids, every row kept


def _kept(**options):
    return _out(unreachable="keep", **options)


def test_an_unknown_unreachable_is_an_error():
    with pytest.raises(ValueError) as error:
        _out(unreachable="ignore")

    assert (
        str(error.value) == "unreachable must be one of ('drop', 'keep'), not 'ignore'"
    )


def test_drop_is_what_unreachable_does_by_default():
    assert _out(grid={"line_connected": False}, unreachable="drop") == _out(
        grid={"line_connected": False}
    )


def test_a_kept_bus_that_only_an_out_of_service_line_reaches_is_de_energised():
    repo = tiny_grid()
    add_stub_line(repo, connected=False)

    sim = get_exporter("tops", repo, unreachable="keep").build()

    assert "D" in _bus_names(sim)
    assert sim.ids["buses"]["D"] == "CN-D"
    assert sim.ids["de_energised"] == {"D": "CN-D"}
    assert {row["name"]: row["connected"] for row in _rows(sim.model["lines"])} == {
        "L1": True,
        "L9": False,
    }
    assert sim.ids["out_of_service"] == {"L9": "lines"}


def test_a_kept_substation_cut_off_by_its_only_line_keeps_all_that_is_on_it():
    sim = _kept(grid={"line_connected": False})

    assert _bus_names(sim) == ["A1", "A2", "B", "C"]
    assert sim.ids["de_energised"] == {"B": "CN-B", "C": "CN-C"}
    assert [row["connected"] for row in _rows(sim.model["lines"])] == [False]
    for table, name in (("transformers", "T1"), ("loads", "LD1"), ("shunts", "SH1")):
        assert [row["name"] for row in _rows(sim.model[table])] == [name]
        assert sim.ids[table] == {name: name}
    assert sim.ids["lines"] == {"L1": "L1"}
    assert sim.ids["out_of_service"] == {"L1": "lines"}
    assert sim.ids["node_to_bus"] == {f"CN-{n}": n for n in ("A1", "A2", "B", "C")}


def test_a_kept_bay_between_two_open_breakers_keeps_both():
    repo = tiny_grid()
    add_bay(repo, first_open=True, second_open=True)

    sim = get_exporter("tops", repo, unreachable="keep").build()

    assert _bus_names(sim) == ["A1", "A2", "B", "C", "X"]
    assert sim.ids["de_energised"] == {"X": "CN-X"}
    assert {row["name"]: row["closed"] for row in _switches(sim)} == {
        "B1": True,
        "BX1": False,
        "BX2": False,
    }
    assert sim.ids["out_of_service"] == {"BX1": "switches", "BX2": "switches"}


def test_kept_machines_their_controllers_and_plls_stay_on_a_de_energised_bus():
    sim = _kept(
        grid={"line_connected": False, "governor": GOVERNOR}, slack_bus="C", plls=True
    )

    assert sim.ids["de_energised"] == {"A1": "CN-A1", "A2": "CN-A2"}
    assert [row["name"] for row in _rows(sim.model["generators"]["GEN"])] == ["G1"]
    assert sim.ids["generators"] == {"G1": "G1"}
    assert [row[0] for row in sim.model["gov"]["TGOV1"][1:]] == ["G1"]
    assert sim.ids["gov"] == {"G1": "GOV-G1"}
    assert [row[0] for row in sim.model["pll"]["PLL1"][1:]] == ["A1", "A2", "B", "C"]


def test_a_kept_part_cut_off_by_a_terminal_that_opens_is_a_value_that_changed(clock):
    repo = tiny_grid(cache_policy=CachePolicy({L.Terminal: 10}), clock=clock)
    exporter = get_exporter("tops", repo, unreachable="keep")
    sim = exporter.build()
    write(repo, "http://grid/T-L1-2", "ACDCTerminal.connected", False)
    clock.advance(10)

    delta = exporter.refresh()

    assert delta.changes == [
        RowChange("lines", "L1", "L1", "connected", old=True, new=False)
    ]
    assert delta.added == [] and delta.removed == []
    assert not delta.rebuilt
    assert sim.ids["de_energised"] == {"B": "CN-B", "C": "CN-C"}


def test_a_kept_part_a_terminal_reconnects_is_a_value_that_changed_too(clock):
    repo = tiny_grid(
        line_connected=False, cache_policy=CachePolicy({L.Terminal: 10}), clock=clock
    )
    exporter = get_exporter("tops", repo, unreachable="keep")
    sim = exporter.build()
    write(repo, "http://grid/T-L1-2", "ACDCTerminal.connected", True)
    clock.advance(10)

    delta = exporter.refresh()

    assert delta.changes == [
        RowChange("lines", "L1", "L1", "connected", old=False, new=True)
    ]
    assert not delta.rebuilt
    assert sim.ids["de_energised"] == {}


def test_drop_unreachable_leaves_out_of_a_model_what_is_on_dead_buses():
    model = _kept(
        grid={"line_connected": False, "governor": GOVERNOR}, slack_bus="C", plls=True
    ).model

    gone = drop_unreachable(model, {"A1", "A2"})

    assert gone == {
        "buses": {"A1", "A2"},
        "lines": {"L1"},
        "switches": {"B1"},
        "generators": {"G1"},
        "gov": {"G1"},
        "plls": {"A1", "A2"},
    }
    assert model["buses"] == [["name", "V_n"], ["B", 400], ["C", 132]]
    assert _rows(model["lines"]) == []
    assert "switches" not in model and "gov" not in model
    assert _rows(model["generators"]["GEN"]) == []
    assert [row[0] for row in model["pll"]["PLL1"][1:]] == ["B", "C"]


def test_drop_unreachable_with_no_dead_bus_changes_nothing():
    model = _kept().model
    before = deepcopy(model)

    assert drop_unreachable(model, set()) == {}
    assert model == before


def test_a_slack_bus_the_model_does_not_have_is_an_error():
    with pytest.raises(SimExportError) as error:
        _out(slack_bus="nowhere")

    assert error.value.problems == [("slack_bus", "nowhere is not a bus of the model")]


def test_a_terminal_that_closes_energises_what_it_reaches_and_says_to_start_over(
    clock,
):
    repo = tiny_grid(
        line_connected=False, cache_policy=CachePolicy({L.Terminal: 10}), clock=clock
    )
    exporter = get_exporter("tops", repo)
    sim = exporter.build()
    write(repo, "http://grid/T-L1-2", "ACDCTerminal.connected", True)
    clock.advance(10)

    delta = exporter.refresh()

    assert set(delta.added) == {
        ("buses", "B"),
        ("buses", "C"),
        ("lines", "L1"),
        ("transformers", "T1"),
        ("loads", "LD1"),
        ("shunts", "SH1"),
    }
    assert delta.rebuilt
    assert delta.reason == "rows were added or removed"
    assert sim.ids["de_energised"] == {}


def test_a_terminal_that_opens_de_energises_what_it_cuts_off_and_says_to_start_over(
    clock,
):
    repo = tiny_grid(cache_policy=CachePolicy({L.Terminal: 10}), clock=clock)
    exporter = get_exporter("tops", repo)
    sim = exporter.build()
    write(repo, "http://grid/T-L1-2", "ACDCTerminal.connected", False)
    clock.advance(10)

    delta = exporter.refresh()

    assert ("lines", "L1") in delta.removed and ("loads", "LD1") in delta.removed
    assert delta.rebuilt
    assert sim.ids["de_energised"] == {"B": "CN-B", "C": "CN-C"}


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
            ["A2", 0.1, "A2"],
            ["B", 0.1, "B"],
            ["C", 0.1, "C"],
        ]
    }
    assert sim.ids["plls"] == {
        "A1": "CN-A1",
        "A2": "CN-A2",
        "B": "CN-B",
        "C": "CN-C",
    }


def test_there_are_no_plls_by_default(sim):
    assert "pll" not in sim.model
    assert "plls" not in sim.ids


def test_the_pll_parameters_can_be_given_as_a_dict():
    sim = get_exporter("tops", tiny_grid(), plls={"T_filter": 0.05}).build()

    assert {row[1] for row in sim.model["pll"]["PLL1"][1:]} == {0.05}


def test_an_unknown_pll_parameter_is_an_error():
    with pytest.raises(ValueError, match="plls"):
        get_exporter("tops", tiny_grid(), plls={"K_p": 1}).build()


def test_plls_follow_the_buses_of_a_bus_branch_model():
    sim = get_exporter("tops", tiny_grid(), plls=True, topology="bus_branch").build()

    assert [row[0] for row in sim.model["pll"]["PLL1"][1:]] == ["A1", "B", "C"]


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


def test_a_terminal_that_opens_takes_its_line_out_of_service_without_a_rebuild(clock):
    repo = tiny_grid(
        parallel_line=True, cache_policy=CachePolicy({L.Terminal: 10}), clock=clock
    )
    exporter = get_exporter("tops", repo)
    sim = exporter.build()
    write(repo, "http://grid/T-L1-2", "ACDCTerminal.connected", False)
    clock.advance(10)

    delta = exporter.refresh()

    assert delta.changes == [
        RowChange("lines", "L1", "L1", "connected", old=True, new=False)
    ]
    assert delta.added == [] and delta.removed == []
    assert not delta.rebuilt
    assert {row[0]: row[-1] for row in sim.model["lines"][1:]} == {
        "L1": False,
        "L1b": True,
    }
    assert sim.ids["out_of_service"] == {"L1": "lines"}


def test_a_terminal_that_opens_takes_its_transformer_out_of_service_too(clock):
    repo = tiny_grid(
        parallel_transformer=True,
        cache_policy=CachePolicy({L.Terminal: 10}),
        clock=clock,
    )
    exporter = get_exporter("tops", repo)
    exporter.build()
    write(repo, "http://grid/T-T1-1", "ACDCTerminal.connected", False)
    clock.advance(10)

    delta = exporter.refresh()

    assert delta.changes == [
        RowChange("transformers", "T1", "T1", "connected", old=True, new=False)
    ]
    assert not delta.rebuilt


def test_a_terminal_that_closes_brings_the_line_back_without_a_rebuild(clock):
    repo = tiny_grid(
        line_connected=False,
        parallel_line=True,
        cache_policy=CachePolicy({L.Terminal: 10}),
        clock=clock,
    )
    exporter = get_exporter("tops", repo)
    sim = exporter.build()
    write(repo, "http://grid/T-L1-2", "ACDCTerminal.connected", True)
    clock.advance(10)

    delta = exporter.refresh()

    assert delta.changes == [
        RowChange("lines", "L1", "L1", "connected", old=False, new=True)
    ]
    assert not delta.rebuilt
    assert sim.ids["out_of_service"] == {}


def test_a_breaker_that_opens_is_a_value_that_changed_and_nothing_to_rebuild(clock):
    repo = tiny_grid(
        parallel_breaker=True, cache_policy=CachePolicy({L.Breaker: 10}), clock=clock
    )
    exporter = get_exporter("tops", repo)
    sim = exporter.build()
    write(repo, "http://grid/B1", "Switch.open", True)
    clock.advance(10)

    delta = exporter.refresh()

    assert delta.changes == [
        RowChange("switches/Switch", "B1", "B1", "closed", old=True, new=False)
    ]
    assert not delta.rebuilt
    assert {row[0]: row[3] for row in sim.model["switches"]["Switch"][1:]} == {
        "B1": False,
        "B1b": True,
    }


def test_a_terminal_of_a_breaker_that_opens_is_a_value_that_changed_too(clock):
    repo = tiny_grid(
        parallel_breaker=True, cache_policy=CachePolicy({L.Terminal: 10}), clock=clock
    )
    exporter = get_exporter("tops", repo)
    exporter.build()
    write(repo, "http://grid/T-B1-2", "ACDCTerminal.connected", False)
    clock.advance(10)

    delta = exporter.refresh()

    assert delta.changes == [
        RowChange("switches/Switch", "B1", "B1", "closed", old=True, new=False)
    ]
    assert not delta.rebuilt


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
