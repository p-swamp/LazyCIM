"""On-demand download of the real CGMES corpora the integration tier runs against.

Neither corpus is committed. Nordic44 is CC BY-NC-SA 4.0, which must not ship
inside this Apache-2.0 repository, and the ENTSO-E profiles are large enough
that vendoring them would dominate the repository's size. Both are fetched
into a gitignored cache, pinned by commit SHA so a run is reproducible.

Tests using these skip cleanly when the cache is empty and the network is
unavailable, so the default suite stays hermetic.
"""

from __future__ import annotations

import os
import urllib.error
import urllib.request
from pathlib import Path

CACHE_DIR = Path(__file__).resolve().parent.parent / "data"

#: Nordic44 CIM/XML instance model. Licensed CC BY-NC-SA 4.0 -- never commit it.
NORDIC44_REPO = "statnett/Nordic44"
NORDIC44_REF = "74e66ad3c5de0b318cc7f8c72478b685e00fde4c"
NORDIC44_PATH = "instances/Grid/cimxml"
NORDIC44_FILES = (
    "Nordic44-HV_EQ.xml",
    "Nordic44-HV_GL.xml",
    "Nordic44-HV_TP.xml",
    "Nordic44-HV_SSH.xml",
    "Nordic44-HV_SV.xml",
)

#: ENTSO-E CGMES RDFS application profiles. Apache-2.0.
CGMES_REPO = "entsoe/application-profiles-library"
CGMES_REF = "f256fdb119b57737d086db47425285c248d8ca1e"
CGMES_PATH = "CGMES/RDFS"
# The Dynamics profile is 2.3 MB and irrelevant to these tests, so it is skipped.
CGMES_FILES = (
    "61970-600-2_Equipment-AP-Voc-RDFS2020.rdf",
    "61970-600-2_EquipmentBoundary-AP-Voc-RDFS2020.rdf",
    "61970-600-2_GeographicalLocation-AP-Voc-RDFS2020.rdf",
    "61970-600-2_Topology-AP-Voc-RDFS2020.rdf",
    "61970-600-2_StateVariables-AP-Voc-RDFS2020.rdf",
    "61970-600-2_SteadyStateHypothesis-AP-Voc-RDFS2020.rdf",
)

#: ENTSO-E CGMES SHACL constraint shapes, from the same Apache-2.0 repository.
#: These are the stable `CGMES/SHACL` shapes; the `RDFS_Beta_501_Ed2_CD`
#: SHACLED drafts are not used because they contain malformed property shapes
#: that pySHACL rejects outright.
CGMES_SHACL_PATH = "CGMES/SHACL"
CGMES_SHACL_FILES = {
    "equipment": "61970-301_Equipment-AP-Con-Complex-SHACL.ttl",
    "topology": "61970-301_Topology-AP-Con-Complex-NotSolvedMAS-SHACL.ttl",
    "geographical_location": "61968-13_GeographicalLocation-AP-Con-Complex-SHACL.ttl",
}

#: Set to "0" to forbid downloads and rely solely on an already-populated cache.
DOWNLOAD_ENV_VAR = "LAZYCIM_TEST_DOWNLOAD"


class CorpusUnavailable(RuntimeError):
    """Raised when a corpus is neither cached nor downloadable."""


def downloads_allowed() -> bool:
    return os.environ.get(DOWNLOAD_ENV_VAR, "1") != "0"


def _raw_url(repo: str, ref: str, path: str, filename: str) -> str:
    return f"https://raw.githubusercontent.com/{repo}/{ref}/{path}/{filename}"


def _fetch(repo: str, ref: str, path: str, filename: str, target: Path) -> Path:
    """Download one file into ``target``, unless it is already cached."""
    if target.exists() and target.stat().st_size > 0:
        return target

    if not downloads_allowed():
        raise CorpusUnavailable(
            f"{filename} is not cached and {DOWNLOAD_ENV_VAR}=0 forbids downloading it"
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    url = _raw_url(repo, ref, path, filename)

    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            payload = response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise CorpusUnavailable(f"Could not download {url}: {error}") from error

    if not payload:
        raise CorpusUnavailable(f"{url} returned an empty body")

    # Write via a temporary file so an interrupted run never leaves a partial
    # file behind that later runs would treat as cached.
    temporary = target.with_suffix(f"{target.suffix}.part")
    temporary.write_bytes(payload)
    temporary.replace(target)

    return target


def nordic44_files() -> list[Path]:
    """Return the cached Nordic44 CIM/XML profile files, downloading if needed."""
    directory = CACHE_DIR / "nordic44" / NORDIC44_REF[:12]
    return [
        _fetch(NORDIC44_REPO, NORDIC44_REF, NORDIC44_PATH, name, directory / name)
        for name in NORDIC44_FILES
    ]


def cgmes_rdfs_files() -> list[Path]:
    """Return the cached ENTSO-E CGMES RDFS profiles, downloading if needed."""
    directory = CACHE_DIR / "cgmes-rdfs" / CGMES_REF[:12]
    return [
        _fetch(CGMES_REPO, CGMES_REF, CGMES_PATH, name, directory / name)
        for name in CGMES_FILES
    ]


def cgmes_shacl_file(profile: str) -> Path:
    """Return the cached SHACL shapes for one CGMES profile, downloading if needed.

    Parameters
    ----------
    profile : str
        A key of :data:`CGMES_SHACL_FILES`, for example ``"equipment"``.
    """
    try:
        name = CGMES_SHACL_FILES[profile]
    except KeyError:
        raise ValueError(
            f"Unknown CGMES SHACL profile {profile!r}; "
            f"expected one of {sorted(CGMES_SHACL_FILES)}"
        ) from None

    directory = CACHE_DIR / "cgmes-shacl" / CGMES_REF[:12]
    return _fetch(CGMES_REPO, CGMES_REF, CGMES_SHACL_PATH, name, directory / name)


def nordic44_profile_file(suffix: str) -> Path:
    """Return the cached Nordic44 file for one profile, e.g. ``"_EQ.xml"``."""
    for path in nordic44_files():
        if path.name.endswith(suffix):
            return path
    raise CorpusUnavailable(f"Nordic44 has no profile file ending in {suffix!r}")
