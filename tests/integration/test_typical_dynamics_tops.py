"""The typical data is still what TOPS ships.

The exporter copies these numbers rather than import them, so this is what
notices a TOPS release that changes its models.
"""

from __future__ import annotations

import importlib

import pytest

from lazycim._typical_dynamics import _COLUMNS, PRESETS

pytestmark = pytest.mark.integration

pytest.importorskip("tops")


def _model(name):
    return importlib.import_module(f"tops.ps_models.{name}").load()


def _rows(table):
    header, *rows = table
    return [dict(zip(header, row, strict=True)) for row in rows]


def _controllers(model):
    """Each controller model of ``model`` as its rows, without name and machine."""
    return {
        name: [
            {k: v for k, v in row.items() if k not in ("name", "gen")}
            for row in _rows(table)
        ]
        for group in ("gov", "avr", "pss")
        for name, table in model[group].items()
    }


@pytest.mark.parametrize(
    ("preset", "module"), [("kundur", "k2a"), ("ieee39", "ieee39_all_ctrl")]
)
def test_the_controllers_are_those_of_the_tops_model(preset, module):
    model = _model(module)

    controllers = _controllers(model)

    assert controllers.keys() == PRESETS[preset].controllers.keys()
    for name, rows in controllers.items():
        # Every machine of the model has the same controller.
        assert rows == [PRESETS[preset].controllers[name]] * len(rows)


def test_kundurs_machine_is_the_k2a_machine():
    machines = _rows(_model("k2a")["generators"]["GEN"])
    typical = PRESETS["kundur"].machine(900.0)

    assert len(machines) == 4
    for machine in machines:
        assert machine["S_n"] == 900
        # G3 and G4 differ in their inertia alone.
        assert {c: machine[c] for c in _COLUMNS if c != "H"} == {
            c: typical[c] for c in _COLUMNS if c != "H"
        }
        assert machine["H"] in (typical["H"], 6.175)


def test_the_ieee39_machines_are_those_of_the_tops_model():
    machines = _rows(_model("ieee39_all_ctrl")["generators"]["GEN"])

    wanted = sorted((m["S_n"], *(m[c] for c in _COLUMNS)) for m in machines)
    assert sorted(PRESETS["ieee39"].machines) == wanted
