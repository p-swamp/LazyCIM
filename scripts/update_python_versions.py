"""Keep the Python versions LazyCIM is tested on in one place.

`.github/python-versions.json` lists each version as `supported` (required in
CI, advertised in the package metadata) or `experimental` (run in CI but allowed
to fail, not advertised yet). CI reads it through the `matrix` command, so a
version is added, promoted or dropped by editing that one file.
"""

import argparse
import json
import sys
from pathlib import Path

STATUSES = ("supported", "experimental")
DEFAULT_STATE = Path(__file__).resolve().parents[1] / ".github" / "python-versions.json"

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


def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    commands = parser.add_subparsers(dest="command", required=True)
    matrix = commands.add_parser("matrix", help="print the CI unit matrix as JSON")
    matrix.add_argument("--state", type=Path, default=DEFAULT_STATE)
    args = parser.parse_args(argv)

    if args.command == "matrix":
        print(json.dumps(ci_matrix(load_state(args.state))))
    return 0


if __name__ == "__main__":
    sys.exit(main())
