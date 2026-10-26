import json
import re
import tomllib
from pathlib import Path

ROOT = Path(__file__).resolve().parents[2]


def test_pyproject_version_matches_release_please_manifest():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    manifest = json.loads(
        (ROOT / ".release-please-manifest.json").read_text(encoding="utf-8")
    )

    assert manifest["."] == pyproject["project"]["version"]


def _citation():
    return (ROOT / "CITATION.cff").read_text(encoding="utf-8")


def test_citation_version_matches_pyproject():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))

    match = re.search(r"^version: (\S+)$", _citation(), flags=re.MULTILINE)

    assert match
    assert match[1] == pyproject["project"]["version"]


def test_release_please_keeps_the_citation_version_current():
    config = json.loads(
        (ROOT / "release-please-config.json").read_text(encoding="utf-8")
    )

    extra_files = config["packages"]["."]["extra-files"]

    assert {
        "type": "yaml",
        "path": "CITATION.cff",
        "jsonpath": "$.version",
    } in extra_files


def test_citation_names_every_author_with_an_orcid():
    orcids = re.findall(r"^\s+orcid: (\S+)$", _citation(), flags=re.MULTILINE)

    assert orcids == [
        "https://orcid.org/0009-0007-6319-0760",
        "https://orcid.org/0000-0001-7551-6579",
    ]
    for orcid in orcids:
        assert re.fullmatch(r"https://orcid\.org/(\d{4}-){3}\d{3}[\dX]", orcid)


def test_citation_declares_the_format_and_the_kind_of_work():
    citation = _citation()

    assert "cff-version: 1.2.0" in citation
    assert "type: software" in citation
    assert "license: Apache-2.0" in citation


def _pre_commit_revs():
    text = (ROOT / ".pre-commit-config.yaml").read_text(encoding="utf-8")
    pairs = re.findall(r"repo: https://github\.com/(\S+)\n\s+rev: (\S+) # (v\S+)", text)
    return {repo: (sha, tag) for repo, sha, tag in pairs}


def test_pre_commit_hooks_are_pinned_by_commit_like_the_workflows():
    revs = _pre_commit_revs()

    assert revs
    for sha, _tag in revs.values():
        assert re.fullmatch(r"[0-9a-f]{40}", sha)


def test_pre_commit_runs_the_same_ruff_as_ci():
    pyproject = tomllib.loads((ROOT / "pyproject.toml").read_text(encoding="utf-8"))
    pinned = next(
        requirement.removeprefix("ruff==")
        for requirement in pyproject["project"]["optional-dependencies"]["lint"]
        if requirement.startswith("ruff==")
    )

    _sha, tag = _pre_commit_revs()["astral-sh/ruff-pre-commit"]

    assert tag == f"v{pinned}"
