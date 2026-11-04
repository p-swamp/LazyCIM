"""The TOPS calls in the tests, notebooks and docs use the TOPS 0.6 API.

TOPS 0.4 made ``v0`` the fifth positional argument of the DAE solvers, after
``x0``. A call written for 0.3, ``ModifiedEulerDAE(f, g, 0, x0, t_end)``, still
runs: ``t_end`` becomes the voltage guess and the run has no end time. Nothing
fails, so nothing but a look at the call notices, and the notebooks are only
executed by a CI job that needs the ``tops`` extra. Reading the code does not.

``Line.event`` is kept by TOPS for backwards compatibility; ``ps.apply_event``
is its API, and covers transformers and switches as well.
"""

from __future__ import annotations

import ast
import json
import re
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]

_SOLVERS = {"EulerDAE", "ModifiedEulerDAE", "RungeKuttaDAE"}

_LEGACY_EVENT = re.compile(r'Line\.event|\["Line"\]\.event')
_SOLVER_CALL = re.compile(rf"\b(?:{'|'.join(sorted(_SOLVERS))})\(")


def _notebooks() -> list[Path]:
    return sorted((ROOT / "examples").glob("*TOPS*.ipynb"))


def _pages() -> list[Path]:
    return [*sorted((ROOT / "docs").rglob("*.md")), ROOT / "README.md"]


def _code_cells(notebook: Path) -> list[str]:
    cells = json.loads(notebook.read_text(encoding="utf-8"))["cells"]
    return ["".join(cell["source"]) for cell in cells if cell["cell_type"] == "code"]


def _calls_to(source: str, names: set[str]) -> list[ast.Call]:
    """Every call of one of ``names``, through a module or not."""
    found = []
    for node in ast.walk(ast.parse(source)):
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        name = func.attr if isinstance(func, ast.Attribute) else getattr(func, "id", "")
        if name in names:
            found.append(node)
    return found


def _is_legacy_event(call: ast.Call) -> bool:
    """``<anything>.lines["Line"].event(...)``."""
    func = call.func
    return (
        isinstance(func, ast.Attribute)
        and func.attr == "event"
        and isinstance(func.value, ast.Subscript)
        and isinstance(func.value.slice, ast.Constant)
        and func.value.slice.value == "Line"
    )


def _sources() -> list[tuple[str, str]]:
    """Every piece of Python that calls TOPS, with a name to report it by."""
    sources = [
        (f"{notebook.name}, cell {number}", code)
        for notebook in _notebooks()
        for number, code in enumerate(_code_cells(notebook), start=1)
    ]
    helper = ROOT / "tests" / "integration" / "test_sim_tops.py"
    sources.append((helper.name, helper.read_text(encoding="utf-8")))
    return sources


def test_there_is_something_to_check():
    """Guard against the scan quietly matching nothing."""
    assert len(_notebooks()) == 3
    assert any(_calls_to(code, _SOLVERS) for _, code in _sources())


@pytest.mark.parametrize(("where", "code"), _sources())
def test_a_solver_is_given_its_initial_voltages_and_end_time_by_name(where, code):
    """``v0`` and ``t_end`` are keywords, so neither can take the other's place."""
    for call in _calls_to(code, _SOLVERS):
        keywords = {keyword.arg for keyword in call.keywords}

        assert {"v0", "t_end"} <= keywords, f"{where}, line {call.lineno}"
        assert len(call.args) == 4, f"{where}, line {call.lineno}"


@pytest.mark.parametrize(("where", "code"), _sources())
def test_a_line_is_tripped_through_apply_event(where, code):
    for call in _calls_to(code, {"event"}):
        assert not _is_legacy_event(call), f"{where}, line {call.lineno}"


@pytest.mark.parametrize("page", _pages(), ids=lambda page: page.name)
def test_the_docs_use_the_current_api(page):
    text = page.read_text(encoding="utf-8")

    assert _LEGACY_EVENT.search(text) is None
    assert _SOLVER_CALL.search(text) is None
