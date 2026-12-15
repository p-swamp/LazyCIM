import subprocess
import sys


def test_the_history_store_needs_no_optional_dependency():
    code = (
        "import sys; sys.modules['requests'] = None; sys.modules['pyoxigraph'] = None; "
        "import lazycim.history.store"
    )

    result = subprocess.run(
        [sys.executable, "-c", code], capture_output=True, text=True, check=False
    )

    assert result.returncode == 0, result.stderr
