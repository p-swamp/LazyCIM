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
