"""The script that keeps the tested Python versions in one file.

It lives in ``scripts/`` rather than in the package, so it is loaded by path.
"""

import importlib.util
import json
from datetime import date
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _load_script():
    path = ROOT / "scripts" / "update_python_versions.py"
    spec = importlib.util.spec_from_file_location("update_python_versions", path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


script = _load_script()


def _state(*pairs):
    return [{"version": v, "status": s} for v, s in pairs]


def test_linux_runs_every_version_and_flags_the_experimental_ones():
    state = _state(
        ("3.12", "supported"), ("3.13", "supported"), ("3.14", "experimental")
    )

    linux = [row for row in script.ci_matrix(state) if row["os"] == "ubuntu-latest"]

    assert linux == [
        {"os": "ubuntu-latest", "python": "3.12", "experimental": False},
        {"os": "ubuntu-latest", "python": "3.13", "experimental": False},
        {"os": "ubuntu-latest", "python": "3.14", "experimental": True},
    ]


def test_windows_and_macos_run_only_the_oldest_and_newest_supported_version():
    state = _state(
        ("3.12", "supported"),
        ("3.13", "supported"),
        ("3.14", "supported"),
        ("3.15", "experimental"),
    )

    rows = script.ci_matrix(state)

    for os_name in ("windows-latest", "macos-latest"):
        assert [r["python"] for r in rows if r["os"] == os_name] == ["3.12", "3.14"]
        assert not any(r["experimental"] for r in rows if r["os"] == os_name)


def test_versions_are_ordered_numerically_not_alphabetically():
    state = _state(("3.9", "supported"), ("3.10", "supported"), ("3.12", "supported"))

    rows = script.ci_matrix(state)

    windows = [r["python"] for r in rows if r["os"] == "windows-latest"]
    assert windows == ["3.9", "3.12"]


def test_a_single_supported_version_is_not_run_twice_per_os():
    rows = script.ci_matrix(_state(("3.12", "supported")))

    assert len(rows) == 3
    assert {r["os"] for r in rows} == {
        "ubuntu-latest",
        "windows-latest",
        "macos-latest",
    }


def test_the_matrix_command_prints_the_matrix_as_json(tmp_path, capsys):
    state_file = tmp_path / "python-versions.json"
    state_file.write_text(json.dumps(_state(("3.12", "supported"))))

    script.main(["matrix", "--state", str(state_file)])

    printed = json.loads(capsys.readouterr().out)
    assert printed == script.ci_matrix(_state(("3.12", "supported")))


def test_an_unknown_status_is_rejected(tmp_path):
    state_file = tmp_path / "python-versions.json"
    state_file.write_text(json.dumps(_state(("3.12", "beta"))))

    with pytest.raises(ValueError, match="beta"):
        script.load_state(state_file)


def test_the_committed_state_file_is_valid_and_has_a_supported_version():
    state = script.load_state(ROOT / ".github" / "python-versions.json")

    assert any(entry["status"] == "supported" for entry in state)


# --- lifecycle: what changes as Python releases and reaches end of life ---------


def _cycle(version, released, eol=False):
    """An entry of https://endoflife.date/api/python.json."""
    return {"cycle": version, "releaseDate": released, "eol": eol}


TODAY = date(2026, 10, 26)


def test_a_newer_cycle_close_to_its_release_is_added_as_experimental():
    state = _state(("3.14", "supported"))
    cycles = [_cycle("3.15", "2026-12-01")]

    new = script.plan(state, cycles, TODAY)

    assert new == _state(("3.14", "supported"), ("3.15", "experimental"))


def test_a_cycle_far_from_its_release_is_not_added_yet():
    state = _state(("3.14", "supported"))
    cycles = [_cycle("3.15", "2027-10-01")]

    assert script.plan(state, cycles, TODAY) == state


def test_a_cycle_older_than_every_listed_version_is_never_added_back():
    state = _state(("3.13", "supported"), ("3.14", "supported"))
    cycles = [_cycle("3.12", "2023-10-02", "2028-10-31")]

    assert script.plan(state, cycles, TODAY) == state


def test_an_experimental_version_is_promoted_once_it_has_been_out_for_a_while():
    state = _state(("3.14", "supported"), ("3.15", "experimental"))

    early = script.plan(state, [_cycle("3.15", "2026-10-09")], TODAY)
    later = script.plan(state, [_cycle("3.15", "2026-09-01")], TODAY)

    assert early == state
    assert later == _state(("3.14", "supported"), ("3.15", "supported"))


def test_a_cycle_released_long_ago_is_added_straight_as_supported():
    state = _state(("3.13", "supported"))
    cycles = [_cycle("3.14", "2025-10-07", "2030-10-31")]

    assert script.plan(state, cycles, TODAY) == _state(
        ("3.13", "supported"), ("3.14", "supported")
    )


def test_a_version_past_its_end_of_life_is_dropped():
    state = _state(("3.12", "supported"), ("3.13", "supported"))
    cycles = [
        _cycle("3.12", "2023-10-02", "2026-10-01"),
        _cycle("3.13", "2024-10-07", "2029-10-31"),
    ]

    assert script.plan(state, cycles, TODAY) == _state(("3.13", "supported"))


def test_a_version_not_yet_at_end_of_life_is_kept():
    state = _state(("3.12", "supported"))
    cycles = [_cycle("3.12", "2023-10-02", "2026-10-31")]

    assert script.plan(state, cycles, TODAY) == state


def test_planning_twice_changes_nothing_more():
    state = _state(("3.12", "supported"), ("3.14", "supported"))
    cycles = [
        _cycle("3.12", "2023-10-02", "2026-10-01"),
        _cycle("3.14", "2025-10-07", "2030-10-31"),
        _cycle("3.15", "2026-10-09", "2031-10-31"),
    ]

    once = script.plan(state, cycles, TODAY)

    assert script.plan(once, cycles, TODAY) == once


def test_the_update_command_rewrites_the_state_file_and_says_what_changed(
    tmp_path, capsys
):
    state_file = tmp_path / "python-versions.json"
    state_file.write_text(json.dumps(_state(("3.12", "supported"))))
    cycles_file = tmp_path / "cycles.json"
    cycles_file.write_text(
        json.dumps(
            [
                _cycle("3.12", "2023-10-02", "2026-10-01"),
                _cycle("3.13", "2024-10-07", "2029-10-31"),
            ]
        )
    )

    script.main(
        [
            "update",
            "--state",
            str(state_file),
            "--cycles",
            str(cycles_file),
            "--today",
            "2026-10-26",
        ]
    )

    assert json.loads(state_file.read_text()) == _state(("3.13", "supported"))
    summary = capsys.readouterr().out
    assert "add 3.13 (supported)" in summary
    assert "drop 3.12" in summary


def test_the_update_command_is_quiet_when_nothing_changes(tmp_path, capsys):
    state_file = tmp_path / "python-versions.json"
    text = json.dumps(_state(("3.14", "supported")))
    state_file.write_text(text)
    cycles_file = tmp_path / "cycles.json"
    cycles_file.write_text(json.dumps([_cycle("3.14", "2025-10-07", "2030-10-31")]))

    script.main(["update", "--state", str(state_file), "--cycles", str(cycles_file)])

    assert capsys.readouterr().out == ""
    assert state_file.read_text() == text
