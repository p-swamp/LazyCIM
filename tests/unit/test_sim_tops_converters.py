"""Wind, solar and other converter-connected units, and what has no TOPS row.

The grid is ``tests/fixtures/sim_grid.py``'s, with ``PV1`` at C making 40 MW and
5 Mvar: in the graph that is ``p = -40``, ``q = -5``, the sign of a load.
"""

import warnings
from pathlib import Path

import pytest
from rdflib import Literal, URIRef

import lazycim
from lazycim import CachePolicy, L
from lazycim.constants import RDFS_SUBCLASS_OF
from lazycim.sim import (
    SimExportError,
    UnexportedEquipmentWarning,
    UnknownDefaultWarning,
    get_exporter,
)
from lazycim.sim.tops import drop_unreachable

from ..fixtures.sim_grid import CIM, tiny_grid, uri

VSC_HEADER = [
    "name",
    "bus",
    "P_setp",
    "Q_setp",
    "T_pll",
    "T_i",
    "P_K_p",
    "P_K_i",
    "Q_K_p",
    "Q_K_i",
]


def _rows(table):
    header, *rows = table
    return [dict(zip(header, row, strict=True)) for row in rows]


def write(repo, mrid: str, predicate: str, value) -> None:
    """Change a value in the store, as another writer would."""
    repo.db.graph.set((URIRef(uri(mrid)), URIRef(f"{CIM}{predicate}"), Literal(value)))


def _outside_lazycim(filename: str) -> bool:
    """Whether a warning points out of the package, at the code that called it.

    Not at this file exactly: under mutmut a trampoline frame of its own sits
    between the test and lazycim, and the warning lands there.
    """
    package = Path(lazycim.__file__).parent.resolve()
    return not Path(filename).resolve().is_relative_to(package)


def _build(**options):
    grid = {k: options.pop(k) for k in ("solar", "unexported", "extra") if k in options}
    return get_exporter("tops", tiny_grid(**grid), **options).build()


def test_a_converter_is_a_vsc_that_injects_what_the_graph_dispatches():
    sim = _build(solar=True)

    assert sim.model["vsc"]["VSC"] == [
        VSC_HEADER,
        ["PV1", "C", 40.0, 5.0, 0.1, 1.0, 0.1, 0.1, 0.1, 0.1],
    ]
    assert sim.ids["vsc"] == {"PV1": "PV1"}
    assert [row["name"] for row in _rows(sim.model["loads"])] == ["LD1"]


def test_a_model_with_no_converter_has_no_vsc_table():
    sim = _build()

    assert "vsc" not in sim.model
    assert sim.ids["vsc"] == {}


def test_defaults_give_the_vsc_its_controller():
    sim = _build(solar=True, defaults={"VSC": {"T_pll": 0.05, "P_K_i": 2.0}})

    (row,) = _rows(sim.model["vsc"]["VSC"])
    assert (row["T_pll"], row["P_K_i"], row["T_i"]) == (0.05, 2.0, 1.0)


def test_defaults_can_give_each_converter_its_own_controller():
    sim = _build(
        solar=True,
        defaults=lambda name: {"VSC": {"T_i": 0.2}} if name == "PV1" else {},
    )

    (row,) = _rows(sim.model["vsc"]["VSC"])
    assert row["T_i"] == 0.2


def test_a_vsc_parameter_defaults_take_away_is_an_error():
    with pytest.raises(SimExportError, match="PV1: has no value for T_pll"):
        _build(solar=True, defaults={"VSC": {"T_pll": None}})


def test_converters_can_be_negative_loads_instead():
    sim = _build(solar=True, converters="loads")

    assert _rows(sim.model["loads"])[1] == {
        "name": "PV1",
        "bus": "C",
        "P": -40.0,
        "Q": -5.0,
        "model": "Z",
    }
    assert sim.ids["loads"]["PV1"] == "PV1"
    assert "vsc" not in sim.model


def test_an_unknown_converters_option_is_an_error():
    with pytest.raises(ValueError, match="converters must be one of"):
        _build(converters="gen")


def test_a_converter_with_no_p_is_an_error():
    repo = tiny_grid(solar=True)
    repo.db.graph.remove(
        (URIRef(uri("PV1")), URIRef(f"{CIM}PowerElectronicsConnection.p"), None)
    )

    with pytest.raises(SimExportError, match="PV1: has no p or q"):
        get_exporter("tops", repo).build()


def test_a_converter_with_a_disconnected_terminal_is_left_out():
    repo = tiny_grid(solar=True)
    write(repo, "T-PV1-1", "ACDCTerminal.connected", False)

    sim = get_exporter("tops", repo).build()

    assert "vsc" not in sim.model


def test_a_converter_on_a_dead_bus_is_dropped_with_it():
    sim = _build(solar=True, unreachable="keep")

    gone = drop_unreachable(sim.model, {"C"})

    assert gone["vsc"] == {"PV1"}
    assert "vsc" not in sim.model


def test_a_converter_that_changes_power_is_a_value_that_changed(clock):
    policy = CachePolicy({L.PowerElectronicsConnection: 10})
    repo = tiny_grid(solar=True, cache_policy=policy, clock=clock)
    exporter = get_exporter("tops", repo)
    exporter.build()

    write(repo, "PV1", "PowerElectronicsConnection.p", -25.0)
    clock.advance(10)
    delta = exporter.refresh()

    assert not delta.rebuilt
    assert [(c.component, c.name, c.column, c.new) for c in delta.changes] == [
        ("vsc/VSC", "PV1", "P_setp", 25.0)
    ]


# ======================================================
# What has no row
# ======================================================


def test_equipment_with_no_row_is_listed_and_warned_of():
    with pytest.warns(UnexportedEquipmentWarning, match="1 ExternalNetworkInjection"):
        sim = _build(unexported=True)

    assert sim.ids["not_exported"] == {"X1": "ExternalNetworkInjection"}


def test_a_busbar_section_needs_no_row():
    with pytest.warns(UnexportedEquipmentWarning) as caught:
        sim = _build(unexported=True)

    assert "BB1" not in sim.ids["not_exported"]
    assert "BusbarSection" not in str(caught[0].message)


@pytest.mark.parametrize("topology", ["node_breaker", "bus_branch"])
def test_a_grid_the_exporter_reads_all_of_warns_of_nothing(topology):
    with warnings.catch_warnings():
        warnings.simplefilter("error", UnexportedEquipmentWarning)
        sim = _build(solar=True, topology=topology)

    assert sim.ids["not_exported"] == {}


def test_converters_are_not_left_out_whichever_way_they_are_exported():
    with warnings.catch_warnings():
        warnings.simplefilter("error", UnexportedEquipmentWarning)
        _build(solar=True, converters="loads")


def test_the_class_of_what_has_no_row_is_read_once(monkeypatch):
    repo = tiny_grid(unexported=True)
    exporter = get_exporter("tops", repo)
    looked_up = []
    found = repo.from_mRID
    monkeypatch.setattr(repo, "from_mRID", lambda m: looked_up.append(m) or found(m))

    for _ in range(2):
        with pytest.warns(UnexportedEquipmentWarning):
            exporter.build()

    assert looked_up == ["X1"]


def test_the_warning_points_at_the_code_that_built_the_model():
    with pytest.warns(UnexportedEquipmentWarning) as caught:
        _build(unexported=True)

    assert _outside_lazycim(caught[0].filename)


def test_one_piece_of_equipment_with_no_row_is_counted_in_the_singular():
    with pytest.warns(UnexportedEquipmentWarning) as caught:
        _build(unexported=True)

    assert str(caught[0].message).startswith("1 piece of equipment has no TOPS row")


def test_each_class_with_no_row_is_counted():
    svc = ("StaticVarCompensator", "SVC1", {})

    with pytest.warns(UnexportedEquipmentWarning) as caught:
        sim = _build(unexported=True, extra=(svc,))

    assert str(caught[0].message) == (
        "2 pieces of equipment have no TOPS row and are left out of the model: "
        "1 ExternalNetworkInjection, 1 StaticVarCompensator. "
        "sim.ids['not_exported'] lists them."
    )
    assert sim.ids["not_exported"] == {
        "SVC1": "StaticVarCompensator",
        "X1": "ExternalNetworkInjection",
    }


def test_what_has_no_row_and_no_class_the_repository_knows_is_of_an_unknown_class(
    monkeypatch,
):
    repo = tiny_grid(unexported=True)

    def unknown(mrid):
        raise ValueError(mrid)

    monkeypatch.setattr(repo, "from_mRID", unknown)

    with pytest.warns(UnexportedEquipmentWarning, match="1 an unknown class"):
        sim = get_exporter("tops", repo).build()

    assert sim.ids["not_exported"] == {"X1": "an unknown class"}


@pytest.mark.parametrize(
    "kind", ["BusbarSection", "Junction", "Ground", "GroundDisconnector"]
)
def test_what_carries_no_power_of_its_own_needs_no_row(kind):
    with warnings.catch_warnings():
        warnings.simplefilter("error", UnexportedEquipmentWarning)
        sim = _build(extra=((kind, "N1", {}),))

    assert sim.ids["not_exported"] == {}


# ======================================================
# More than one converter
# ======================================================

PV2 = (
    "PowerElectronicsConnection",
    "PV2",
    {
        "node": "CN-B",
        "PowerElectronicsConnection_p": -10.0,
        "PowerElectronicsConnection_q": 0.0,
    },
)


@pytest.mark.parametrize(("off", "on"), [("PV1", "PV2"), ("PV2", "PV1")])
def test_a_converter_left_out_leaves_the_others_in(off, on):
    repo = tiny_grid(solar=True, extra=(PV2,))
    write(repo, f"T-{off}-1", "ACDCTerminal.connected", False)

    sim = get_exporter("tops", repo).build()

    assert sim.ids["vsc"] == {on: on}


def test_every_converter_with_no_p_is_reported():
    no_p = (PV2[0], "PV2", {"node": "CN-B", "PowerElectronicsConnection_q": 0.0})
    repo = tiny_grid(solar=True, extra=(no_p,))
    repo.db.graph.remove(
        (URIRef(uri("PV1")), URIRef(f"{CIM}PowerElectronicsConnection.p"), None)
    )

    with pytest.raises(SimExportError) as caught:
        get_exporter("tops", repo).build()

    assert sorted(caught.value.problems) == [
        ("PV1", "has no p or q"),
        ("PV2", "has no p or q"),
    ]


def test_every_converter_short_of_vsc_parameters_is_reported_with_them_all():
    with pytest.raises(SimExportError) as caught:
        _build(solar=True, extra=(PV2,), defaults={"VSC": {"T_pll": None, "T_i": None}})

    why = "has no value for T_pll, T_i; pass them in defaults"
    assert sorted(caught.value.problems) == [("PV1", why), ("PV2", why)]


def test_a_preset_leaves_a_converter_the_built_in_vsc_parameters():
    sim = _build(solar=True, defaults="kundur")

    (row,) = _rows(sim.model["vsc"]["VSC"])
    assert [row[c] for c in VSC_HEADER[4:]] == [0.1, 1.0, 0.1, 0.1, 0.1, 0.1]


# ======================================================
# A VSC parameter defaults do not know
# ======================================================


def test_a_vsc_parameter_tops_does_not_have_is_warned_of_and_left_out():
    with pytest.warns(UnknownDefaultWarning) as caught:
        sim = _build(solar=True, defaults={"VSC": {"T_PLL": 0.05, "K": 1.0}})

    assert str(caught[0].message) == (
        "defaults gives VSC no parameter K, T_PLL; TOPS's VSC has "
        "T_pll, T_i, P_K_p, P_K_i, Q_K_p, Q_K_i"
    )
    assert _outside_lazycim(caught[0].filename)
    (row,) = _rows(sim.model["vsc"]["VSC"])
    assert row["T_pll"] == 0.1


def test_a_vsc_parameter_tops_does_not_have_is_warned_of_once_for_all_converters():
    with pytest.warns(UnknownDefaultWarning) as caught:
        _build(solar=True, extra=(PV2,), defaults={"VSC": {"T_PLL": 0.05}})

    assert len(caught) == 1


def test_vsc_parameters_tops_has_are_not_warned_of():
    with warnings.catch_warnings():
        warnings.simplefilter("error", UnknownDefaultWarning)
        _build(solar=True, defaults={"VSC": {"T_pll": 0.05}})


def test_a_function_of_defaults_is_called_with_each_converter_name():
    called = []

    def by_name(name):
        called.append(name)
        return {}

    _build(solar=True, defaults=by_name)

    assert "PV1" in called


def test_a_converter_with_no_p_is_an_error_as_a_load_too():
    repo = tiny_grid(solar=True)
    repo.db.graph.remove(
        (URIRef(uri("PV1")), URIRef(f"{CIM}PowerElectronicsConnection.p"), None)
    )

    with pytest.raises(SimExportError) as caught:
        get_exporter("tops", repo, converters="loads").build()

    assert caught.value.problems == [("PV1", "has no p or q")]


def test_a_kind_of_energy_consumer_no_table_names_has_no_row():
    supply = (
        "StationSupply",
        "SS1",
        {"EnergyConsumer_p": 2.0, "EnergyConsumer_q": 0.5},
    )
    repo = tiny_grid(extra=(supply,))
    repo.db.graph.add(
        (
            URIRef(f"{CIM}StationSupply"),
            URIRef(RDFS_SUBCLASS_OF),
            URIRef(f"{CIM}EnergyConsumer"),
        )
    )

    with pytest.warns(UnexportedEquipmentWarning, match="1 StationSupply"):
        sim = get_exporter("tops", repo).build()

    assert [row["name"] for row in _rows(sim.model["loads"])] == ["LD1"]
    assert sim.ids["not_exported"] == {"SS1": "StationSupply"}
