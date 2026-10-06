import shutil
import subprocess
from pathlib import Path

import pytest

ROOT = Path(__file__).resolve().parents[2]


def _git(*args: str) -> str:
    return subprocess.run(
        ["git", *args],
        cwd=ROOT,
        check=True,
        capture_output=True,
        text=True,
        encoding="utf-8",
    ).stdout


@pytest.fixture(scope="module")
def eol_listing() -> list[str]:
    if shutil.which("git") is None or not (ROOT / ".git").exists():
        pytest.skip("needs a git checkout")
    return _git("ls-files", "--eol").splitlines()


def test_no_tracked_file_is_stored_with_crlf(eol_listing):
    """release-please's TOML parser rejects CRLF, and mixed endings churn diffs.

    ``i/`` is the line ending of the blob in the index, which is what CI and
    release-please see, whatever ``core.autocrlf`` does in a working tree.
    """
    offenders = [
        line.split("\t", 1)[1]
        for line in eol_listing
        if line.split()[0] in {"i/crlf", "i/mixed"}
    ]

    assert offenders == [], "stored with CRLF; run `git add --renormalize .`"


def test_no_tracked_file_would_be_checked_out_with_crlf(eol_listing):
    """.gitattributes pins ``eol=lf`` so a Windows ``autocrlf`` cannot reintroduce CR."""
    offenders = [
        line.split("\t", 1)[1]
        for line in eol_listing
        if line.split()[1] in {"w/crlf", "w/mixed"}
    ]

    assert offenders == [], "worktree has CRLF; check .gitattributes and re-checkout"
