"""Keep the Python versions LazyCIM is tested on in one place.

`.github/python-versions.json` lists each version as `supported` (required in
CI, advertised in the package metadata) or `experimental` (run in CI but allowed
to fail, not advertised yet). CI reads it through the `matrix` command, so a
version is added, promoted or dropped by editing that one file.
"""

import argparse
import json
import re
import sys
import urllib.request
from datetime import UTC, date, datetime, timedelta
from pathlib import Path

CYCLES_URL = "https://endoflife.date/api/python.json"
STATUSES = ("supported", "experimental")
ROOT = Path(__file__).resolve().parents[1]
DEFAULT_STATE = ROOT / ".github" / "python-versions.json"

LINUX = "ubuntu-latest"
OTHER_SYSTEMS = ("windows-latest", "macos-latest")


def version_key(version):
    return tuple(int(part) for part in version.split("."))


def load_state(path):
    state = json.loads(Path(path).read_text(encoding="utf-8"))
    for entry in state:
        if entry["status"] not in STATUSES:
            raise ValueError(f"{entry['version']}: unknown status {entry['status']!r}")
    return state


def dump_state(state):
    """The state file's text: one entry per line, so a change is one diff line."""
    rows = ",\n".join(
        f'  {{ "version": "{e["version"]}", "status": "{e["status"]}" }}' for e in state
    )
    return f"[\n{rows}\n]\n"


def ci_matrix(state):
    """The unit-test jobs: every version on Linux, the two ends elsewhere.

    The other systems are there to catch platform bugs, which do not depend on
    the minor version, so the oldest and newest supported ones are enough.
    """
    ordered = sorted(state, key=lambda entry: version_key(entry["version"]))
    rows = [
        {
            "os": LINUX,
            "python": entry["version"],
            "experimental": entry["status"] == "experimental",
        }
        for entry in ordered
    ]
    supported = [e["version"] for e in ordered if e["status"] == "supported"]
    for system in OTHER_SYSTEMS:
        for version in dict.fromkeys([supported[0], supported[-1]]):
            rows.append({"os": system, "python": version, "experimental": False})
    return rows


def _released(cycle):
    return date.fromisoformat(cycle["releaseDate"])


def _end_of_life(cycle):
    """The end-of-life date, or None while the cycle is still supported."""
    eol = cycle["eol"]
    if eol is True:
        return date.min
    if not eol:
        return None
    return date.fromisoformat(eol)


def plan(state, cycles, today, lookahead_days=150, promote_after_days=30):
    """The state after one step of Python's release cycle.

    A cycle newer than every listed version is added as experimental once its
    release is `lookahead_days` away, about when the first beta ships and
    wheels start to appear. An experimental version becomes supported
    `promote_after_days` after the release, giving dependencies time to catch
    up. A version past its end of life is dropped.
    """
    by_version = {cycle["cycle"]: cycle for cycle in cycles}
    entries = {entry["version"]: dict(entry) for entry in state}

    newest = max(map(version_key, entries), default=())
    for version, cycle in by_version.items():
        close = _released(cycle) - timedelta(days=lookahead_days) <= today
        if version_key(version) > newest and close:
            entries[version] = {"version": version, "status": "experimental"}

    for version, entry in entries.items():
        cycle = by_version.get(version)
        if (
            entry["status"] == "experimental"
            and cycle
            and _released(cycle) + timedelta(days=promote_after_days) <= today
        ):
            entry["status"] = "supported"

    for version in list(entries):
        cycle = by_version.get(version)
        eol = _end_of_life(cycle) if cycle else None
        if eol is not None and eol < today:
            del entries[version]

    return sorted(entries.values(), key=lambda entry: version_key(entry["version"]))


def describe_changes(old, new):
    """One line per difference between two states, for a pull request body."""
    before = {entry["version"]: entry["status"] for entry in old}
    after = {entry["version"]: entry["status"] for entry in new}
    lines = []
    for version in sorted(after.keys() - before.keys(), key=version_key):
        lines.append(f"add {version} ({after[version]})")
    for version in sorted(before.keys() & after.keys(), key=version_key):
        if before[version] != after[version]:
            lines.append(f"promote {version} to {after[version]}")
    for version in sorted(before.keys() - after.keys(), key=version_key):
        lines.append(f"drop {version}")
    return lines


def pr_title(old, new):
    """A Conventional Commit title, so release-please reads the change correctly.

    Dropping a version raises `requires-python`, which breaks users still on
    it; a newly supported version is a feature; an experimental one is only a
    change to CI.
    """
    before = {entry["version"]: entry["status"] for entry in old}
    after = {entry["version"]: entry["status"] for entry in new}

    def versions(selected):
        return ", ".join(sorted(selected, key=version_key))

    dropped = before.keys() - after.keys()
    if dropped:
        return f"feat!: drop support for Python {versions(dropped)}"
    supported = {
        version
        for version, status in after.items()
        if status == "supported" and before.get(version) != "supported"
    }
    if supported:
        return f"feat: support Python {versions(supported)}"
    added = after.keys() - before.keys()
    if added:
        return f"ci: test on Python {versions(added)} (experimental)"
    return "ci: bring the Python version files in step"


def pr_body(old, new, synced):
    lines = [
        (
            "Opened by `.github/workflows/python-versions.yml` from the release "
            f"cycle at {CYCLES_URL}."
        ),
        "",
        *(f"- {change}" for change in describe_changes(old, new) + synced),
    ]
    dropped = {e["version"] for e in old} - {e["version"] for e in new}
    if dropped:
        lines += [
            "",
            (
                "Dropping a version raises `requires-python`, which is a breaking "
                "change for anyone still on it."
            ),
        ]
    return "\n".join(lines) + "\n"


def _substitute(path, text, pattern, replacement):
    new, count = re.subn(pattern, replacement, text, flags=re.MULTILINE)
    if not count:
        raise ValueError(f"{path.name}: nothing matches {pattern!r}")
    return new


def _classifiers(path, text, supported):
    block = re.compile(
        r'^(?P<indent>[ \t]*)"Programming Language :: Python :: \d+\.\d+",[ \t]*'
        r'(?P<eol>\r?\n)(?:[ \t]*"Programming Language :: Python :: \d+\.\d+",'
        r"[ \t]*\r?\n)*",
        flags=re.MULTILINE,
    )

    def lines(match):
        indent, eol = match["indent"], match["eol"]
        return "".join(
            f'{indent}"Programming Language :: Python :: {version}",{eol}'
            for version in supported
        )

    new, count = block.subn(lines, text)
    if not count:
        raise ValueError(f"{path.name}: no Python version classifiers found")
    return new


def sync_files(root, state, write=True):
    """Make the files that name Python versions agree with the state.

    The oldest supported version is the floor everywhere it appears (including
    the Python that ruff and mypy target), and the classifiers list the supported versions; an experimental version is not
    advertised. Returns the files that differ, and rewrites them unless `write`
    is false. A file that no longer contains the text to rewrite is an error,
    so a reworded file cannot silently drop out of sync.
    """
    root = Path(root)
    supported = sorted(
        (entry["version"] for entry in state if entry["status"] == "supported"),
        key=version_key,
    )
    oldest = supported[0]
    compact = oldest.replace(".", "")

    def pyproject(path, text):
        text = _substitute(
            path, text, r'(requires-python\s*=\s*">=)\d+\.\d+(")', rf"\g<1>{oldest}\2"
        )
        text = _substitute(
            path, text, r'(target-version\s*=\s*"py)\d+(")', rf"\g<1>{compact}\2"
        )
        text = _substitute(
            path, text, r'(python_version\s*=\s*")\d+\.\d+(")', rf"\g<1>{oldest}\2"
        )
        return _classifiers(path, text, supported)

    def python_version(path, text):
        return f"{oldest}{'\r\n' if '\r\n' in text else '\n'}"

    def docs(path, text):
        return _substitute(
            path, text, r"Python \d+\.\d+ or newer", f"Python {oldest} or newer"
        )

    def mutmut(path, text):
        return _substitute(
            path, text, r"python\d+\.\d+-bookworm", f"python{oldest}-bookworm"
        )

    edits = {
        "pyproject.toml": pyproject,
        ".python-version": python_version,
        "docs/start/install.md": docs,
        "docs/project/contributing.md": docs,
        "scripts/mutmut.ps1": mutmut,
    }
    changed = []
    for name, edit in edits.items():
        path = root / name
        with path.open(encoding="utf-8", newline="") as handle:
            old = handle.read()
        new = edit(path, old)
        if new != old:
            changed.append(path)
            if write:
                with path.open("w", encoding="utf-8", newline="") as handle:
                    handle.write(new)
    return changed


def fetch_cycles(url=CYCLES_URL):
    with urllib.request.urlopen(url, timeout=30) as response:
        return json.load(response)


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)

    matrix = commands.add_parser("matrix", help="print the CI unit matrix as JSON")
    matrix.add_argument("--state", type=Path, default=DEFAULT_STATE)

    update = commands.add_parser(
        "update", help="apply Python's release cycle to the state file"
    )
    update.add_argument("--state", type=Path, default=DEFAULT_STATE)
    update.add_argument(
        "--cycles",
        type=Path,
        help="a saved copy of the endoflife.date response, instead of fetching it",
    )
    update.add_argument(
        "--root", type=Path, default=ROOT, help="the repository to bring in step"
    )
    update.add_argument(
        "--output",
        type=Path,
        help="write the pull request title and body here, as JSON, if anything changed",
    )
    update.add_argument("--today", type=date.fromisoformat)
    args = parser.parse_args(argv)

    if args.command == "matrix":
        print(json.dumps(ci_matrix(load_state(args.state))))
    elif args.command == "update":
        old = load_state(args.state)
        if args.cycles:
            cycles = json.loads(args.cycles.read_text(encoding="utf-8"))
        else:
            cycles = fetch_cycles()
        today = args.today or datetime.now(UTC).date()
        new = plan(old, cycles, today)
        changes = describe_changes(old, new)
        if changes:
            args.state.write_text(dump_state(new), encoding="utf-8")
        synced = [
            f"sync {path.relative_to(args.root).as_posix()}"
            for path in sync_files(args.root, new)
        ]
        if changes or synced:
            print("\n".join(changes + synced))
            if args.output:
                pull_request = {
                    "title": pr_title(old, new),
                    "body": pr_body(old, new, synced),
                }
                args.output.write_text(json.dumps(pull_request), encoding="utf-8")
    return 0


if __name__ == "__main__":
    sys.exit(main())
