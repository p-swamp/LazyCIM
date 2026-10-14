"""The simulator exporter base: registry, strict errors, the build contract."""

import copy
from typing import ClassVar

import pytest

from lazycim.sim import (
    Exporter,
    RowChange,
    SimExportError,
    SimModel,
    base,
    get_exporter,
    register,
)


class DemoExporter(Exporter):
    def convert(self):
        for mrid in self.options.get("bad", ()):
            self.fail(mrid, "has no rated power")

        return SimModel({"buses": [["name"], ["B1"]]}, {"buses": {"B1": "uuid-1"}})


@pytest.fixture(autouse=True)
def _isolated_registry(monkeypatch):
    monkeypatch.setattr(base, "_REGISTRY", {})
    register("demo")(DemoExporter)


def test_a_registered_exporter_is_found_by_name():
    repo = object()

    exporter = get_exporter("demo", repo)

    assert isinstance(exporter, DemoExporter)
    assert exporter.repo is repo


def test_options_reach_the_exporter():
    assert get_exporter("demo", object(), bad=()).options == {"bad": ()}


def test_an_unknown_exporter_lists_the_known_ones():
    register("other")(DemoExporter)

    with pytest.raises(
        KeyError, match=r"^'No exporter named \"nope\"; known: demo, other'$"
    ):
        get_exporter("nope", object())


def test_registering_twice_under_one_name_is_refused():
    with pytest.raises(ValueError, match=r"^An exporter named 'demo' already exists$"):
        register("demo")(Exporter)


def test_building_returns_the_model_and_its_id_map():
    sim = get_exporter("demo", object()).build()

    assert sim.model == {"buses": [["name"], ["B1"]]}
    assert sim.ids == {"buses": {"B1": "uuid-1"}}


def test_the_exporter_remembers_its_last_build():
    exporter = get_exporter("demo", object())

    assert exporter.sim is None
    sim = exporter.build()
    assert exporter.sim is sim


def test_every_problem_is_reported_in_one_error():
    exporter = get_exporter("demo", object(), bad=("G1", "G2"))

    with pytest.raises(SimExportError) as error:
        exporter.build()

    assert str(error.value) == (
        "2 problems building the demo model:\n"
        "  G1: has no rated power\n"
        "  G2: has no rated power"
    )
    assert error.value.problems == [
        ("G1", "has no rated power"),
        ("G2", "has no rated power"),
    ]


def test_a_single_problem_is_not_pluralised():
    with pytest.raises(SimExportError) as error:
        get_exporter("demo", object(), bad=("G1",)).build()

    assert str(error.value).startswith("1 problem building the demo model:\n")


def test_a_failed_build_leaves_no_model_and_no_stale_problems():
    exporter = get_exporter("demo", object(), bad=("G1",))
    with pytest.raises(SimExportError):
        exporter.build()
    assert exporter.sim is None

    exporter.options = {}

    assert exporter.build().ids == {"buses": {"B1": "uuid-1"}}


def test_a_target_must_implement_convert():
    with pytest.raises(NotImplementedError, match=r"^Exporter\.convert$"):
        Exporter(object()).build()


def test_a_row_name_is_the_name_or_else_the_mrid():
    assert base.unique_names(["a", "b"], ["Line 1", None]) == {
        "a": "Line 1",
        "b": "b",
    }


def test_objects_that_share_a_name_get_a_short_mrid_suffix():
    names = base.unique_names(["12345678-aaaa", "87654321-bbbb", "c"], ["X", "X", "Y"])

    assert names == {
        "12345678-aaaa": "X [12345678]",
        "87654321-bbbb": "X [87654321]",
        "c": "Y",
    }


# ======================================================
# Refreshing
# ======================================================


class Drifting(Exporter):
    """A target whose graph can change between two conversions."""

    loads: ClassVar[list[list]] = []
    slack: ClassVar[str] = "B1"
    bad: ClassVar[bool] = False

    def convert(self):
        if self.bad:
            self.fail("L1", "has no p")
        model = {
            "slack_bus": self.slack,
            "loads": [["name", "P", "Q"], *(list(row) for row in self.loads)],
        }
        ids = {"loads": {row[0]: f"uuid-{row[0]}" for row in self.loads}}
        return SimModel(model, ids)


@pytest.fixture
def drifting(monkeypatch):
    register("drifting")(Drifting)
    monkeypatch.setattr(Drifting, "loads", [["L1", 10.0, 1.0], ["L2", 5.0, 0.5]])
    monkeypatch.setattr(Drifting, "slack", "B1")
    monkeypatch.setattr(Drifting, "bad", False)
    exporter = get_exporter("drifting", object())
    exporter.build()
    return exporter


def test_a_refresh_needs_a_model_to_refresh():
    exporter = get_exporter("demo", object())

    with pytest.raises(RuntimeError, match=r"^call build\(\) before refresh\(\)$"):
        exporter.refresh()


def test_a_refresh_with_nothing_changed_reports_nothing(drifting):
    delta = drifting.refresh()

    assert not delta
    assert delta.changes == [] and delta.added == [] and delta.removed == []


def test_a_refresh_names_the_value_that_changed(drifting, monkeypatch):
    monkeypatch.setattr(Drifting, "loads", [["L1", 12.0, 1.0], ["L2", 5.0, 0.5]])

    delta = drifting.refresh()

    assert delta.changes == [
        RowChange("loads", "L1", "uuid-L1", "P", old=10.0, new=12.0)
    ]
    assert bool(delta)


def test_a_refresh_names_the_rows_that_came_and_went(drifting, monkeypatch):
    monkeypatch.setattr(Drifting, "loads", [["L2", 5.0, 0.5], ["L3", 1.0, 0.1]])

    delta = drifting.refresh()

    assert delta.added == [("loads", "L3")]
    assert delta.removed == [("loads", "L1")]
    assert delta.changes == []


def test_a_refresh_reports_a_setting_of_the_model_that_moved(drifting, monkeypatch):
    monkeypatch.setattr(Drifting, "slack", "B2")

    delta = drifting.refresh()

    assert delta.changes == [
        RowChange("model", "", None, "slack_bus", old="B1", new="B2")
    ]


def test_a_refresh_updates_the_model_in_place(drifting, monkeypatch):
    sim, model, ids = drifting.sim, drifting.sim.model, drifting.sim.ids
    monkeypatch.setattr(Drifting, "loads", [["L1", 12.0, 1.0], ["L3", 1.0, 0.1]])

    drifting.refresh()

    assert drifting.sim is sim
    assert sim.model is model and sim.ids is ids
    assert model["loads"] == [["name", "P", "Q"], ["L1", 12.0, 1.0], ["L3", 1.0, 0.1]]
    assert ids == {"loads": {"L1": "uuid-L1", "L3": "uuid-L3"}}


def test_a_default_refresh_says_it_rebuilt_the_model(drifting):
    delta = drifting.refresh()

    assert delta.rebuilt is True
    assert delta.reason == "the exporter rebuilds the model to refresh it"


def test_a_refresh_that_hits_a_problem_leaves_the_model_as_it_was(
    drifting, monkeypatch
):
    before = copy.deepcopy(drifting.sim.model)
    monkeypatch.setattr(Drifting, "bad", True)

    with pytest.raises(SimExportError):
        drifting.refresh()

    assert drifting.sim.model == before
