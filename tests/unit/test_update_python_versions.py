"""The script that keeps the tested Python versions in one file.

It lives in ``scripts/`` rather than in the package, so it is loaded by path.
"""

import importlib.util
import json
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
