"""``LiveTops`` is part of ``lazycim.sim``, and costs nothing until it is made."""

import subprocess
import sys


def run(code: str) -> str:
    done = subprocess.run(
        [sys.executable, "-I", "-c", code], capture_output=True, text=True, check=True
    )
    return done.stdout.strip()


def test_live_tops_is_exported_from_the_sim_package():
    assert run("import lazycim.sim as s; print(s.LiveTops.__name__)") == "LiveTops"


def test_importing_it_does_not_import_tops():
    code = (
        "import sys, lazycim.sim; "
        "print(any(m == 'tops' or m.startswith('tops.') for m in sys.modules))"
    )

    assert run(code) == "False"
