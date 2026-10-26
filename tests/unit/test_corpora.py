"""Unit tests for the pinned corpus downloader behind ``lazycim.demo``.

Every download is faked. These tests pin the caching, atomicity and failure
behaviour; whether the pinned URLs still resolve is the integration tier's
problem, not something to check on every run.
"""

import urllib.error
from pathlib import Path

import pytest

from lazycim import _corpora
from lazycim._corpora import (
    CGMES_DEMO_FILES,
    CGMES_FILES,
    CorpusUnavailable,
    cgmes_rdfs_files,
    cgmes_shacl_file,
    default_cache_dir,
    downloads_allowed,
    fetch,
    microgrid_files,
    nordic44_files,
    nordic44_profile_file,
)


@pytest.fixture(autouse=True)
def _no_ambient_environment(monkeypatch):
    """Keep the developer's own environment out of these assertions."""
    for name in ("LAZYCIM_DATA_DIR", "LAZYCIM_DOWNLOAD", "LAZYCIM_TEST_DOWNLOAD"):
        monkeypatch.delenv(name, raising=False)


@pytest.fixture
def downloads(monkeypatch):
    """Record every URL fetched and serve canned bytes for it."""
    calls = []
    payloads = {}

    class _Response:
        def __init__(self, body):
            self._body = body

        def read(self):
            return self._body

        def __enter__(self):
            return self

        def __exit__(self, *exc):
            return False

    def fake_urlopen(url, timeout=None):
        calls.append(url)
        if url in payloads:
            body = payloads[url]
            if isinstance(body, Exception):
                raise body
            return _Response(body)
        return _Response(b"<rdf:RDF/>")

    monkeypatch.setattr(_corpora.urllib.request, "urlopen", fake_urlopen)
    fake_urlopen.calls = calls
    fake_urlopen.payloads = payloads
    return fake_urlopen


# ======================================================
# default_cache_dir
# ======================================================


def test_the_data_dir_env_var_wins(monkeypatch, tmp_path):
    monkeypatch.setenv("LAZYCIM_DATA_DIR", str(tmp_path / "somewhere"))

    assert default_cache_dir() == tmp_path / "somewhere"


def test_a_user_cache_location_is_chosen_per_platform(monkeypatch, tmp_path):
    monkeypatch.setattr(_corpora.sys, "platform", "linux")
    monkeypatch.setenv("XDG_CACHE_HOME", str(tmp_path))

    resolved = default_cache_dir()

    assert tmp_path in resolved.parents
    assert "lazycim" in resolved.parts


def test_the_macos_cache_location_is_used(monkeypatch, tmp_path):
    monkeypatch.setattr(_corpora.sys, "platform", "darwin")
    monkeypatch.setattr(_corpora.Path, "home", classmethod(lambda cls: tmp_path))

    resolved = default_cache_dir()

    assert resolved == tmp_path / "Library" / "Caches" / "lazycim" / "corpora"


def test_the_windows_cache_location_is_used(monkeypatch, tmp_path):
    monkeypatch.setattr(_corpora.sys, "platform", "win32")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path))

    assert default_cache_dir() == tmp_path / "lazycim" / "corpora"


def test_the_cache_is_never_inside_the_installed_package():
    """A wheel directory is often read-only, and data must not land in it."""
    package_dir = Path(_corpora.__file__).resolve().parent

    assert package_dir not in default_cache_dir().resolve().parents


# ======================================================
# downloads_allowed
# ======================================================


def test_downloads_are_allowed_by_default():
    assert downloads_allowed() is True


def test_downloads_can_be_forbidden(monkeypatch):
    monkeypatch.setenv("LAZYCIM_DOWNLOAD", "0")

    assert downloads_allowed() is False


def test_the_legacy_test_variable_is_still_honoured(monkeypatch):
    """LAZYCIM_TEST_DOWNLOAD predates the library-side module; CI may still set it."""
    monkeypatch.setenv("LAZYCIM_TEST_DOWNLOAD", "0")

    assert downloads_allowed() is False


# ======================================================
# fetch
# ======================================================


def test_a_cached_file_is_not_downloaded_again(downloads, tmp_path):
    target = tmp_path / "cached.xml"
    target.write_bytes(b"already here")

    assert fetch("o/r", "ref", "path", "cached.xml", target) == target
    assert downloads.calls == []


def test_an_empty_cached_file_is_treated_as_absent(downloads, tmp_path):
    target = tmp_path / "empty.xml"
    target.touch()

    fetch("o/r", "ref", "path", "empty.xml", target)

    assert downloads.calls != []
    assert target.read_bytes() == b"<rdf:RDF/>"


def test_a_download_is_written_to_the_target(downloads, tmp_path):
    target = tmp_path / "nested" / "grid.xml"

    fetch("statnett/Nordic44", "abc123", "instances", "grid.xml", target)

    assert target.read_bytes() == b"<rdf:RDF/>"
    assert downloads.calls == [
        "https://raw.githubusercontent.com/statnett/Nordic44/abc123/instances/grid.xml"
    ]


def test_no_partial_file_is_left_behind(downloads, tmp_path):
    target = tmp_path / "grid.xml"

    fetch("o/r", "ref", "path", "grid.xml", target)

    assert list(tmp_path.glob("*.part")) == []


def test_an_interrupted_download_leaves_no_cached_file(downloads, tmp_path):
    """A half-written file that later runs would trust is the failure to avoid."""
    target = tmp_path / "grid.xml"
    url = "https://raw.githubusercontent.com/o/r/ref/path/grid.xml"
    downloads.payloads[url] = urllib.error.URLError("connection reset")

    with pytest.raises(CorpusUnavailable):
        fetch("o/r", "ref", "path", "grid.xml", target)

    assert not target.exists()
    assert list(tmp_path.glob("*.part")) == []


def test_an_empty_body_is_refused(downloads, tmp_path):
    target = tmp_path / "grid.xml"
    downloads.payloads["https://raw.githubusercontent.com/o/r/ref/path/grid.xml"] = b""

    with pytest.raises(CorpusUnavailable, match="empty"):
        fetch("o/r", "ref", "path", "grid.xml", target)

    assert not target.exists()


def test_a_network_error_becomes_corpus_unavailable(downloads, tmp_path):
    downloads.payloads["https://raw.githubusercontent.com/o/r/ref/path/grid.xml"] = (
        TimeoutError("timed out")
    )

    with pytest.raises(CorpusUnavailable, match=r"grid.xml"):
        fetch("o/r", "ref", "path", "grid.xml", tmp_path / "grid.xml")


def test_downloading_while_forbidden_explains_itself(monkeypatch, tmp_path):
    monkeypatch.setenv("LAZYCIM_DOWNLOAD", "0")

    with pytest.raises(CorpusUnavailable, match="LAZYCIM_DOWNLOAD"):
        fetch("o/r", "ref", "path", "grid.xml", tmp_path / "grid.xml")


# ======================================================
# Corpus accessors
# ======================================================


def test_nordic44_files_are_cached_under_the_pinned_revision(downloads, tmp_path):
    paths = nordic44_files(tmp_path)

    assert len(paths) == 6
    assert all(path.exists() for path in paths)
    assert all(_corpora.NORDIC44_REF[:12] in path.parts for path in paths)


def test_a_second_call_reuses_the_cache(downloads, tmp_path):
    nordic44_files(tmp_path)
    first = len(downloads.calls)

    nordic44_files(tmp_path)

    assert len(downloads.calls) == first


def test_one_nordic44_profile_can_be_selected(downloads, tmp_path):
    path = nordic44_profile_file("_EQ.xml", tmp_path)

    assert path.name.endswith("_EQ.xml")


def test_an_unknown_nordic44_profile_is_refused(downloads, tmp_path):
    with pytest.raises(CorpusUnavailable, match=r"_ZZ.xml"):
        nordic44_profile_file("_ZZ.xml", tmp_path)


def test_the_test_profile_set_excludes_operation():
    """Nordic44 has known problems with operation variables, so tests skip it."""
    assert not any("Operation" in name for name in CGMES_FILES)


def test_the_diagram_layout_files_are_part_of_the_pinned_sets():
    """The drawing feature reads Nordic44's DiagramLayout, so it needs both halves."""
    assert "Nordic44-HV_DL.xml" in _corpora.NORDIC44_FILES
    assert "61970-600-2_DiagramLayout-AP-Voc-RDFS2020.rdf" in CGMES_FILES


def test_the_demo_profile_set_adds_operation():
    """The demo needs it so Measurement classes have a schema to create against."""
    assert set(CGMES_FILES) < set(CGMES_DEMO_FILES)
    assert any("Operation" in name for name in CGMES_DEMO_FILES)


def test_the_profile_set_is_selectable(downloads, tmp_path):
    assert len(cgmes_rdfs_files(tmp_path)) == len(CGMES_FILES)
    assert len(cgmes_rdfs_files(tmp_path, CGMES_DEMO_FILES)) == len(CGMES_DEMO_FILES)


# ======================================================
# Licence notice
# ======================================================


@pytest.fixture
def announcements(monkeypatch):
    """Capture the licence notices rather than logging them."""
    said = []
    monkeypatch.setattr(_corpora, "_announced", set())
    monkeypatch.setattr(
        _corpora, "_announce_once", lambda key, message: said.append(message)
    )
    return said


def test_the_licence_is_announced_before_downloading(
    downloads, tmp_path, announcements
):
    nordic44_files(tmp_path)

    assert len(announcements) == 1
    assert "CC BY-NC-SA" in announcements[0]
    assert "Statnett" in announcements[0]


def test_nothing_is_announced_when_the_corpus_is_already_cached(
    downloads, tmp_path, announcements
):
    nordic44_files(tmp_path)
    announcements.clear()

    nordic44_files(tmp_path)

    assert announcements == []


def test_nothing_is_announced_when_downloading_is_forbidden(
    monkeypatch, tmp_path, announcements
):
    """Announcing a download that cannot happen tells the user something untrue."""
    monkeypatch.setenv("LAZYCIM_DOWNLOAD", "0")

    with pytest.raises(CorpusUnavailable):
        nordic44_files(tmp_path)

    assert announcements == []


# ======================================================
# SHACL shapes
# ======================================================


def test_shacl_shapes_are_fetched_by_profile(downloads, tmp_path):
    path = cgmes_shacl_file("equipment", tmp_path)

    assert path.name == _corpora.CGMES_SHACL_FILES["equipment"]
    assert path.exists()


def test_an_unknown_shacl_profile_is_refused(tmp_path):
    with pytest.raises(ValueError, match="Unknown CGMES SHACL profile"):
        cgmes_shacl_file("nonsense", tmp_path)


# ======================================================
# MicroGrid
# ======================================================


def test_microgrid_files_are_cached_under_the_pinned_revision(downloads, tmp_path):
    paths = microgrid_files(tmp_path)

    assert [path.name for path in paths] == [
        name.rsplit("/", 1)[-1] for name in _corpora.MICROGRID_FILES
    ]
    assert all(path.exists() for path in paths)
    assert all(_corpora.MICROGRID_REF[:12] in path.parts for path in paths)


def test_microgrid_files_come_from_their_own_folders(downloads, tmp_path):
    microgrid_files(tmp_path)

    assert any(
        "/MicroGrid-BE-MAS/" in url and url.endswith("_BE_EQ_001.xml")
        for url in downloads.calls
    )
    assert any(
        "/MicroGrid-BD-MAS/" in url and url.endswith("_EQ_BD_2.xml")
        for url in downloads.calls
    )
    assert all(_corpora.MICROGRID_REF in url for url in downloads.calls)


def test_microgrid_is_the_belgian_model_and_its_boundary():
    names = [name.rsplit("/", 1)[-1] for name in _corpora.MICROGRID_FILES]

    assert sorted(name.split("_")[-2] for name in names if "_BE_" in name) == [
        "EQ",
        "GL",
        "SSH",
        "SV",
        "TP",
    ]
    assert any("EQ_BD" in name for name in names)


def test_the_entsoe_terms_are_announced_before_downloading(
    downloads, tmp_path, announcements
):
    microgrid_files(tmp_path)

    assert len(announcements) == 1
    assert "ENTSO-E" in announcements[0]


def test_a_cached_microgrid_is_not_announced(downloads, tmp_path, announcements):
    microgrid_files(tmp_path)
    announcements.clear()

    microgrid_files(tmp_path)

    assert announcements == []


@pytest.mark.parametrize(
    "profile",
    [
        "equipment_simple",
        "steady_state_simple",
        "topology_simple",
        "state_variables_simple",
        "geographical_location_simple",
        "boundary_simple",
        "steady_state_complex",
        "all_profiles_solved",
        "identified_object",
        "header",
    ],
)
def test_the_conformity_shape_sets_can_be_fetched(downloads, tmp_path, profile):
    path = cgmes_shacl_file(profile, tmp_path)

    assert path.name == _corpora.CGMES_SHACL_FILES[profile]
    assert path.name.endswith("SHACL.ttl")


# ======================================================
# Svedala (ReliCapGrid)
# ======================================================


def test_svedala_files_are_cached_under_the_pinned_revision(downloads, tmp_path):
    from lazycim._corpora import svedala_files

    paths = svedala_files(tmp_path)

    assert [path.name for path in paths] == [
        name.rsplit("/", 1)[-1] for name in _corpora.SVEDALA_FILES
    ]
    assert all(path.exists() for path in paths)
    assert all(_corpora.SVEDALA_REF[:12] in path.parts for path in paths)
    assert all(
        f"/entsoe/relicapgrid/{_corpora.SVEDALA_REF}/Instance/" in url
        for url in downloads.calls
    )


def test_svedala_is_its_grid_its_network_codes_and_what_they_depend_on():
    folders = {name.rsplit("/", 2)[0] for name in _corpora.SVEDALA_FILES}
    names = [name.rsplit("/", 1)[-1] for name in _corpora.SVEDALA_FILES]

    assert folders == {
        "Instance/Svedala/Grid",
        "Instance/Svedala/NetworkCode",
        "Instance/boundaryData/Grid",
        "Instance/commonData/Grid",
        "Instance/commonData/NetworkCode",
    }
    grid = sorted(n.split("_")[-2] for n in names if n.startswith("20220615T2230Z"))
    assert grid == ["EQ", "SSH", "SV", "TP"]
    network_codes = {
        n.removesuffix(".xml").split("_", 1)[-1]
        for n in names
        if n.startswith("Svedala_")
    }
    assert {"AE", "AS", "CO", "ER", "RA", "SIS", "SSI"} <= network_codes


def test_the_svedala_licence_is_announced_before_downloading(
    downloads, tmp_path, announcements
):
    from lazycim._corpora import svedala_files

    svedala_files(tmp_path)

    assert len(announcements) == 1
    assert "CC BY-SA 4.0" in announcements[0]
    assert "ENTSO-E" in announcements[0]


def test_a_cached_svedala_is_not_announced(downloads, tmp_path, announcements):
    from lazycim._corpora import svedala_files

    svedala_files(tmp_path)
    announcements.clear()

    svedala_files(tmp_path)

    assert announcements == []


def test_the_network_code_vocabularies_come_from_the_pinned_library(
    downloads, tmp_path
):
    from lazycim._corpora import ncp_rdfs_files

    paths = ncp_rdfs_files(tmp_path)

    assert {path.name for path in paths} >= {
        "Contingency-AP-Voc-RDFS2020.rdf",
        "RemedialAction-AP-Voc-RDFS2020.rdf",
        "AssessedElement-AP-Voc-RDFS2020.rdf",
    }
    assert all(f"/{_corpora.CGMES_REF}/NCP/RDFS/" in url for url in downloads.calls)


def test_the_profile_descriptors_cover_both_families(downloads, tmp_path):
    from lazycim._corpora import profile_descriptor_files

    paths = profile_descriptor_files(tmp_path)

    names = {path.name for path in paths}
    assert "CGMES-EQ-PROF.rdf" in names
    assert "Contingency-AP-RDFS2020.rdf" in names
    assert any("/CGMES/PROF/" in url for url in downloads.calls)
    assert any("/NCP/PROF/" in url for url in downloads.calls)


def test_network_code_shapes_are_fetched_by_key(downloads, tmp_path):
    from lazycim._corpora import ncp_shacl_file

    path = ncp_shacl_file("contingency_simple", tmp_path)

    assert path.name == "Contingency-AP-Con-Simple-SHACL.ttl"
    assert downloads.calls[-1].endswith(
        "/NCP/SHACL/Contingency-AP-Con-Simple-SHACL.ttl"
    )


def test_an_unknown_network_code_shape_set_is_refused(tmp_path):
    from lazycim._corpora import ncp_shacl_file

    with pytest.raises(ValueError, match="Unknown NCP SHACL"):
        ncp_shacl_file("nonsense", tmp_path)


def test_natural_earth_is_cached_under_its_pinned_revision(downloads, tmp_path):
    path = _corpora.natural_earth_countries(tmp_path)

    assert path.name == "ne_50m_admin_0_countries.geojson"
    assert _corpora.NATURAL_EARTH_REF[:12] in path.parts
    url = (
        "https://raw.githubusercontent.com/nvkelso/natural-earth-vector/"
        f"{_corpora.NATURAL_EARTH_REF}/geojson/ne_50m_admin_0_countries.geojson"
    )
    assert downloads.calls == [url]


def test_natural_earth_is_read_from_the_cache_once_there(downloads, tmp_path):
    _corpora.natural_earth_countries(tmp_path)
    _corpora.natural_earth_countries(tmp_path)

    assert len(downloads.calls) == 1
