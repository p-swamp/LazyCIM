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

    root = tmp_path / "repo"
    root.mkdir()
    _tree(root)

    script.main(
        [
            "update",
            "--state",
            str(state_file),
            "--cycles",
            str(cycles_file),
            "--root",
            str(root),
            "--today",
            "2026-10-26",
        ]
    )

    assert json.loads(state_file.read_text()) == _state(("3.13", "supported"))
    assert 'requires-python = ">=3.13"' in (root / "pyproject.toml").read_text()
    summary = capsys.readouterr().out
    assert "add 3.13 (supported)" in summary
    assert "drop 3.12" in summary
    assert "sync pyproject.toml" in summary


def test_the_update_command_is_quiet_when_nothing_changes(tmp_path, capsys):
    state_file = tmp_path / "python-versions.json"
    text = json.dumps(_state(("3.12", "supported"), ("3.13", "supported")))
    state_file.write_text(text)
    cycles_file = tmp_path / "cycles.json"
    cycles_file.write_text(
        json.dumps(
            [
                _cycle("3.12", "2023-10-02", "2028-10-31"),
                _cycle("3.13", "2024-10-07", "2029-10-31"),
            ]
        )
    )
    root = tmp_path / "repo"
    root.mkdir()
    _tree(root)

    script.main(
        [
            "update",
            "--state",
            str(state_file),
            "--cycles",
            str(cycles_file),
            "--root",
            str(root),
            "--today",
            "2026-10-26",
        ]
    )

    assert capsys.readouterr().out == ""
    assert state_file.read_text() == text


# --- keeping the other files that name Python versions in step ------------------

PYPROJECT = """\
[project]
requires-python = ">=3.12"
classifiers = [
    "Development Status :: 3 - Alpha",
    "Programming Language :: Python :: 3.12",
    "Programming Language :: Python :: 3.13",
    "Topic :: Scientific/Engineering",
]

[tool.ruff]
target-version = "py312"

[tool.mypy]
python_version = "3.12"
"""


def _tree(root):
    (root / "docs" / "start").mkdir(parents=True)
    (root / "docs" / "project").mkdir(parents=True)
    (root / "scripts").mkdir()
    (root / "pyproject.toml").write_text(PYPROJECT, newline="")
    (root / ".python-version").write_text("3.12\n", newline="")
    (root / "docs" / "start" / "install.md").write_text(
        "LazyCIM needs **Python 3.12 or newer**.\n", newline=""
    )
    (root / "docs" / "project" / "contributing.md").write_text(
        "extras, plus Jupyter. Python 3.12 or newer.\n", newline=""
    )
    (root / "scripts" / "mutmut.ps1").write_text(
        "    ghcr.io/astral-sh/uv:python3.12-bookworm `\n", newline=""
    )


def test_dropping_the_oldest_version_moves_every_floor_up(tmp_path):
    _tree(tmp_path)
    state = _state(("3.13", "supported"), ("3.14", "supported"))

    changed = script.sync_files(tmp_path, state)

    pyproject = (tmp_path / "pyproject.toml").read_text()
    assert 'requires-python = ">=3.13"' in pyproject
    assert 'target-version = "py313"' in pyproject
    assert 'python_version = "3.13"' in pyproject
    assert (tmp_path / ".python-version").read_text() == "3.13\n"
    assert (
        "**Python 3.13 or newer**"
        in (tmp_path / "docs" / "start" / "install.md").read_text()
    )
    assert (
        "Python 3.13 or newer."
        in (tmp_path / "docs" / "project" / "contributing.md").read_text()
    )
    assert "python3.13-bookworm" in (tmp_path / "scripts" / "mutmut.ps1").read_text()
    assert sorted(path.name for path in changed) == [
        ".python-version",
        "contributing.md",
        "install.md",
        "mutmut.ps1",
        "pyproject.toml",
    ]


def test_the_classifiers_list_exactly_the_supported_versions(tmp_path):
    _tree(tmp_path)
    state = _state(
        ("3.12", "supported"), ("3.13", "supported"), ("3.14", "experimental")
    )

    script.sync_files(tmp_path, _state(("3.13", "supported"), ("3.14", "supported")))
    script.sync_files(tmp_path, state)

    classifiers = [
        line.strip()
        for line in (tmp_path / "pyproject.toml").read_text().splitlines()
        if "Programming Language" in line
    ]
    assert classifiers == [
        '"Programming Language :: Python :: 3.12",',
        '"Programming Language :: Python :: 3.13",',
    ]


def test_an_experimental_version_is_not_advertised_in_the_classifiers(tmp_path):
    _tree(tmp_path)
    state = _state(("3.12", "supported"), ("3.13", "experimental"))

    script.sync_files(tmp_path, state)

    pyproject = (tmp_path / "pyproject.toml").read_text()
    assert "Python :: 3.13" not in pyproject
    assert "Python :: 3.12" in pyproject


def test_nothing_is_rewritten_when_the_files_already_agree(tmp_path):
    _tree(tmp_path)
    state = _state(("3.12", "supported"), ("3.13", "supported"))

    assert script.sync_files(tmp_path, state) == []


def test_windows_line_endings_are_kept(tmp_path):
    _tree(tmp_path)
    crlf = PYPROJECT.replace("\n", "\r\n")
    (tmp_path / "pyproject.toml").write_text(crlf, newline="")

    script.sync_files(tmp_path, _state(("3.13", "supported"), ("3.14", "supported")))

    raw = (tmp_path / "pyproject.toml").read_bytes()
    assert b"\r\n" in raw
    assert b"\n" not in raw.replace(b"\r\n", b"")


def test_a_file_that_no_longer_has_the_expected_text_is_an_error(tmp_path):
    _tree(tmp_path)
    (tmp_path / ".python-version").write_text("", newline="")
    (tmp_path / "scripts" / "mutmut.ps1").write_text("no image here\n", newline="")

    with pytest.raises(ValueError, match=r"mutmut.ps1"):
        script.sync_files(tmp_path, _state(("3.13", "supported")))


def test_the_repository_files_agree_with_the_committed_state():
    state = script.load_state(ROOT / ".github" / "python-versions.json")

    stale = script.sync_files(ROOT, state, write=False)

    assert [path.name for path in stale] == []


# --- the pull request the workflow opens ------------------------------------------


def test_dropping_a_version_is_a_breaking_change():
    old = _state(("3.12", "supported"), ("3.13", "supported"))
    new = _state(("3.13", "supported"))

    assert script.pr_title(old, new) == "feat!: drop support for Python 3.12"


def test_promoting_a_version_is_a_feature():
    old = _state(("3.14", "supported"), ("3.15", "experimental"))
    new = _state(("3.14", "supported"), ("3.15", "supported"))

    assert script.pr_title(old, new) == "feat: support Python 3.15"


def test_a_version_added_straight_as_supported_is_a_feature():
    old = _state(("3.13", "supported"))
    new = _state(("3.13", "supported"), ("3.14", "supported"))

    assert script.pr_title(old, new) == "feat: support Python 3.14"


def test_adding_an_experimental_version_is_only_a_ci_change():
    old = _state(("3.14", "supported"))
    new = _state(("3.14", "supported"), ("3.15", "experimental"))

    assert script.pr_title(old, new) == "ci: test on Python 3.15 (experimental)"


def test_a_drop_wins_over_a_promotion_in_the_title():
    old = _state(("3.12", "supported"), ("3.14", "experimental"))
    new = _state(("3.14", "supported"))

    assert script.pr_title(old, new) == "feat!: drop support for Python 3.12"


def test_files_that_drifted_with_an_unchanged_state_are_only_a_ci_change():
    state = _state(("3.12", "supported"))

    assert script.pr_title(state, state) == "ci: bring the Python version files in step"


def test_the_body_lists_the_changes_and_warns_about_a_drop():
    old = _state(("3.12", "supported"), ("3.13", "supported"))
    new = _state(("3.13", "supported"))

    body = script.pr_body(old, new, ["sync pyproject.toml"])

    assert "- drop 3.12" in body
    assert "- sync pyproject.toml" in body
    assert "breaking change" in body
    assert "endoflife.date" in body


def test_the_body_has_no_warning_when_nothing_is_dropped():
    old = _state(("3.14", "supported"))
    new = _state(("3.14", "supported"), ("3.15", "experimental"))

    assert "breaking change" not in script.pr_body(old, new, [])


def test_the_output_option_writes_the_title_and_body_for_the_workflow(tmp_path):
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
    root = tmp_path / "repo"
    root.mkdir()
    _tree(root)
    output = tmp_path / "pull-request.json"

    script.main(
        [
            "update",
            "--state",
            str(state_file),
            "--cycles",
            str(cycles_file),
            "--root",
            str(root),
            "--today",
            "2026-10-26",
            "--output",
            str(output),
        ]
    )

    written = json.loads(output.read_text())
    assert written["title"] == "feat!: drop support for Python 3.12"
    assert "- add 3.13 (supported)" in written["body"]


def test_the_output_option_writes_nothing_when_nothing_changes(tmp_path):
    state_file = tmp_path / "python-versions.json"
    state_file.write_text(json.dumps(_state(("3.12", "supported"))))
    cycles_file = tmp_path / "cycles.json"
    cycles_file.write_text(json.dumps([_cycle("3.12", "2023-10-02", "2028-10-31")]))
    root = tmp_path / "repo"
    root.mkdir()
    _tree(root)
    # _tree also lists 3.13 in the classifiers, so bring it in step first.
    script.sync_files(root, _state(("3.12", "supported")))
    output = tmp_path / "pull-request.json"

    script.main(
        [
            "update",
            "--state",
            str(state_file),
            "--cycles",
            str(cycles_file),
            "--root",
            str(root),
            "--today",
            "2026-10-26",
            "--output",
            str(output),
        ]
    )

    assert not output.exists()
