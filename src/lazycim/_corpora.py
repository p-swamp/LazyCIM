"""On-demand download of the pinned CIM/CGMES corpora ``lazycim.demo`` serves.

Neither corpus is bundled. Nordic44 is CC BY-NC-SA 4.0, which must not ship
inside this Apache-2.0 package, and the ENTSO-E profiles are large enough that
vendoring them would dominate the wheel. Both are fetched into a cache
directory, pinned by commit SHA so a run is reproducible.

Callers that cannot reach the network get :class:`CorpusUnavailable`, which the
test suite turns into a skip and :mod:`lazycim.demo` turns into an error naming
the pre-warm command.

This module is private. :mod:`lazycim.demo` is the supported way in.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import os
import sys
import urllib.error
import urllib.request
from pathlib import Path

from loguru import logger

# ======================================================
# Nordic44 instance model
# ======================================================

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

NORDIC44_LICENSE = "CC BY-NC-SA 4.0"
NORDIC44_LICENSE_URL = "https://creativecommons.org/licenses/by-nc-sa/4.0/"
NORDIC44_ATTRIBUTION = "Nordic44 test model, Statnett SF (github.com/statnett/Nordic44)"

# ======================================================
# MicroGrid instance model
# ======================================================

#: The ENTSO-E CGMES 3.0 conformity test configuration "MicroGrid", as mirrored
#: in PowSyBl. Owned by ENTSO-E; never commit it. The Belgian model and the
#: boundary set it depends on -- the diagram and dynamics files are left out,
#: since their vocabularies are not loaded.
MICROGRID_REPO = "powsybl/powsybl-core"
MICROGRID_REF = "f3d031b60f458c0a5ee8468a4f63346e85eb493e"
MICROGRID_PATH = (
    "cgmes/cgmes-conformity/src/main/resources/conformity/cas-3-data-3.0.2/"
    "MicroGrid/BaseCase"
)
MICROGRID_FILES = (
    "MicroGrid-BE-MAS/20210325T1530Z_1D_BE_EQ_001.xml",
    "MicroGrid-BE-MAS/20210325T1530Z_1D_BE_SSH_001.xml",
    "MicroGrid-BE-MAS/20210325T1530Z_1D_BE_TP_001.xml",
    "MicroGrid-BE-MAS/20210325T1530Z_1D_BE_SV_001.xml",
    "MicroGrid-BE-MAS/20210325T1530Z_1D_BE_GL_001.xml",
    "MicroGrid-BD-MAS/20171002T0930Z_ENTSO-E_EQ_BD_2.xml",
)

#: The terms each MicroGrid file states in its own model header.
MICROGRID_TERMS = (
    'owned by ENTSO-E and provided by ENTSO-E "as it is"; any use of the model '
    "shall include a reference to ENTSO-E, whose web site is the only official "
    "source of information related to the model"
)
MICROGRID_ATTRIBUTION = (
    "CGMES Conformity Assessment Test Configuration MicroGrid, ENTSO-E "
    "(mirrored in github.com/powsybl/powsybl-core)"
)

# ======================================================
# ENTSO-E CGMES profiles
# ======================================================

#: ENTSO-E CGMES RDFS application profiles. Apache-2.0.
CGMES_REPO = "entsoe/application-profiles-library"
CGMES_REF = "f256fdb119b57737d086db47425285c248d8ca1e"
CGMES_PATH = "CGMES/RDFS"
CGMES_LICENSE = "Apache-2.0"

#: The profiles the test suite runs against. The Dynamics profile is 2.3 MB and
#: irrelevant, so it is skipped.
CGMES_FILES = (
    "61970-600-2_Equipment-AP-Voc-RDFS2020.rdf",
    "61970-600-2_EquipmentBoundary-AP-Voc-RDFS2020.rdf",
    "61970-600-2_GeographicalLocation-AP-Voc-RDFS2020.rdf",
    "61970-600-2_Topology-AP-Voc-RDFS2020.rdf",
    "61970-600-2_StateVariables-AP-Voc-RDFS2020.rdf",
    "61970-600-2_SteadyStateHypothesis-AP-Voc-RDFS2020.rdf",
)

#: What the demo model loads. Operation is added so the Measurement classes --
#: Analog, Discrete -- have a schema to validate a creation against. Nordic44
#: carries no Operation instance data, and its operation variables are known to
#: be troublesome, which is why the test profile set above leaves it out.
CGMES_DEMO_FILES = (
    *CGMES_FILES,
    "61970-600-2_Operation-AP-Voc-RDFS2020.rdf",
)

#: ENTSO-E CGMES SHACL constraint shapes, from the same Apache-2.0 repository.
#: These are the stable ``CGMES/SHACL`` shapes; the ``RDFS_Beta_501_Ed2_CD``
#: SHACLED drafts are not used because they contain malformed property shapes
#: that pySHACL rejects outright.
CGMES_SHACL_PATH = "CGMES/SHACL"
CGMES_SHACL_FILES = {
    "equipment": "61970-301_Equipment-AP-Con-Complex-SHACL.ttl",
    "topology": "61970-301_Topology-AP-Con-Complex-NotSolvedMAS-SHACL.ttl",
    "geographical_location": "61968-13_GeographicalLocation-AP-Con-Complex-SHACL.ttl",
    # The per-profile CGMES 3.0 shapes: cardinality, datatype and class of every
    # attribute and association.
    "equipment_simple": "61970-600-2_Equipment-AP-Con-Simple-SHACL.ttl",
    "steady_state_simple": "61970-600-2_SteadyStateHypothesis-AP-Con-Simple-SHACL.ttl",
    "topology_simple": "61970-600-2_Topology-AP-Con-Simple-SHACL.ttl",
    "state_variables_simple": "61970-600-2_StateVariables-AP-Con-Simple-SHACL.ttl",
    "geographical_location_simple": (
        "61970-600-2_GeographicalLocation-AP-Con-Simple-SHACL.ttl"
    ),
    "boundary_simple": "61970-600-2_EquipmentBoundary-AP-Con-Simple-SHACL.ttl",
    # Rules that span profiles, and the model header.
    "steady_state_complex": "61970-301_SteadyStateHypothesis-AP-Con-Complex-SHACL.ttl",
    "all_profiles_solved": "61970-600-2_AllProfiles-AP-Con-Complex-SolvedMAS-SHACL.ttl",
    "identified_object": "61970-600-2_IdentifiedObjectCommon_AP-Con-Complex-SHACL.ttl",
    "header": "61970-552-Header-AP-Con-Simple-SHACL.ttl",
}

# ======================================================
# Environment
# ======================================================

#: Overrides where corpora are cached.
DATA_DIR_ENV = "LAZYCIM_DATA_DIR"

#: Set to "0" to forbid downloads and rely solely on an already-populated cache.
DOWNLOAD_ENV = "LAZYCIM_DOWNLOAD"

#: The name this setting had while it lived in the test suite. Still honoured so
#: an existing CI configuration keeps working.
LEGACY_DOWNLOAD_ENV = "LAZYCIM_TEST_DOWNLOAD"


class CorpusUnavailable(RuntimeError):
    """Raised when a corpus is neither cached nor downloadable."""


def default_cache_dir() -> Path:
    """Where corpora are cached when no directory is given.

    Returns
    -------
    Path
        ``$LAZYCIM_DATA_DIR`` when set, else the platform's user cache
        directory. Never inside the installed package, which is often read-only.
    """
    override = os.environ.get(DATA_DIR_ENV)
    if override:
        return Path(override).expanduser()

    if sys.platform == "win32":
        base = Path(os.environ.get("LOCALAPPDATA") or Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = Path.home() / "Library" / "Caches"
    else:
        base = Path(os.environ.get("XDG_CACHE_HOME") or Path.home() / ".cache")

    return base / "lazycim" / "corpora"


def downloads_allowed() -> bool:
    """Whether fetching over the network is permitted."""
    for name in (DOWNLOAD_ENV, LEGACY_DOWNLOAD_ENV):
        value = os.environ.get(name)
        if value is not None:
            return value != "0"
    return True


def _raw_url(repo: str, ref: str, path: str, filename: str) -> str:
    return f"https://raw.githubusercontent.com/{repo}/{ref}/{path}/{filename}"


def fetch(repo: str, ref: str, path: str, filename: str, target: Path) -> Path:
    """Download one file into ``target``, unless it is already cached.

    Parameters
    ----------
    repo, ref, path, filename : str
        Locate the file in a GitHub repository at a pinned revision.
    target : Path
        Where to cache it.

    Returns
    -------
    Path
        ``target``.

    Raises
    ------
    CorpusUnavailable
        When the file is absent and cannot be downloaded.
    """
    if target.exists() and target.stat().st_size > 0:
        return target

    if not downloads_allowed():
        raise CorpusUnavailable(
            f"{filename} is not cached and {DOWNLOAD_ENV}=0 forbids downloading it"
        )

    target.parent.mkdir(parents=True, exist_ok=True)
    url = _raw_url(repo, ref, path, filename)

    try:
        with urllib.request.urlopen(url, timeout=60) as response:
            payload = response.read()
    except (urllib.error.URLError, TimeoutError, OSError) as error:
        raise CorpusUnavailable(
            f"Could not download {filename} from {url}: {error}"
        ) from error

    if not payload:
        raise CorpusUnavailable(f"{url} returned an empty body")

    # Write via a temporary file so an interrupted run never leaves a partial
    # file behind that later runs would treat as cached.
    temporary = target.with_suffix(f"{target.suffix}.part")
    temporary.write_bytes(payload)
    temporary.replace(target)

    return target


# ======================================================
# Licence notices
# ======================================================

#: Datasets already announced this process, so a notice is printed once.
_announced: set[str] = set()


def _announce_once(key: str, message: str) -> None:
    if key in _announced:
        return
    _announced.add(key)
    logger.warning(message)


def _nordic44_notice(directory: Path) -> str:
    return (
        f"Downloading the Nordic44 demo model into {directory}. "
        f"It is licensed {NORDIC44_LICENSE} ({NORDIC44_LICENSE_URL}): "
        f"non-commercial use only, with attribution and share-alike. "
        f"Attribution: {NORDIC44_ATTRIBUTION}."
    )


def _microgrid_notice(directory: Path) -> str:
    return (
        f"Downloading the MicroGrid demo model into {directory}. It is the "
        f"{MICROGRID_ATTRIBUTION}: {MICROGRID_TERMS}."
    )


def _resolve(cache_dir: Path | None, name: str, ref: str) -> Path:
    base = default_cache_dir() if cache_dir is None else Path(cache_dir)
    return base / name / ref[:12]


def _is_cached(path: Path) -> bool:
    return path.exists() and path.stat().st_size > 0


# ======================================================
# Corpus accessors
# ======================================================


def nordic44_files(cache_dir: Path | None = None) -> list[Path]:
    """Return the cached Nordic44 CIM/XML profile files, downloading if needed."""
    directory = _resolve(cache_dir, "nordic44", NORDIC44_REF)
    targets = [directory / name for name in NORDIC44_FILES]

    # Only when something will actually be fetched. Announcing a download that
    # is about to be refused would tell the user something untrue.
    missing = any(not _is_cached(target) for target in targets)
    if missing and downloads_allowed():
        _announce_once("nordic44", _nordic44_notice(directory))

    return [
        fetch(NORDIC44_REPO, NORDIC44_REF, NORDIC44_PATH, target.name, target)
        for target in targets
    ]


def nordic44_profile_file(suffix: str, cache_dir: Path | None = None) -> Path:
    """Return the cached Nordic44 file for one profile, e.g. ``"_EQ.xml"``."""
    for path in nordic44_files(cache_dir):
        if path.name.endswith(suffix):
            return path
    raise CorpusUnavailable(f"Nordic44 has no profile file ending in {suffix!r}")


def microgrid_files(cache_dir: Path | None = None) -> list[Path]:
    """Return the cached MicroGrid CIM/XML files, downloading if needed.

    The Belgian model's EQ, SSH, TP, SV and GL files, then the boundary set.
    """
    directory = _resolve(cache_dir, "microgrid", MICROGRID_REF)
    sources = [name.rsplit("/", 1) for name in MICROGRID_FILES]
    targets = [directory / name for _folder, name in sources]

    missing = any(not _is_cached(target) for target in targets)
    if missing and downloads_allowed():
        _announce_once("microgrid", _microgrid_notice(directory))

    return [
        fetch(MICROGRID_REPO, MICROGRID_REF, f"{MICROGRID_PATH}/{folder}", name, target)
        for (folder, name), target in zip(sources, targets, strict=True)
    ]


def cgmes_rdfs_files(
    cache_dir: Path | None = None,
    files: tuple[str, ...] = CGMES_FILES,
) -> list[Path]:
    """Return the cached ENTSO-E CGMES RDFS profiles, downloading if needed.

    Parameters
    ----------
    cache_dir : Path | None
        Where to cache them; the user cache directory when ``None``.
    files : tuple[str, ...]
        Which profiles to fetch. Defaults to the set the test suite uses; see
        :data:`CGMES_DEMO_FILES` for the one the demo model loads.
    """
    directory = _resolve(cache_dir, "cgmes-rdfs", CGMES_REF)
    return [
        fetch(CGMES_REPO, CGMES_REF, CGMES_PATH, name, directory / name)
        for name in files
    ]


def cgmes_shacl_file(profile: str, cache_dir: Path | None = None) -> Path:
    """Return the cached SHACL shapes for one CGMES profile, downloading if needed.

    Parameters
    ----------
    profile : str
        A key of :data:`CGMES_SHACL_FILES`, for example ``"equipment"``.
    cache_dir : Path | None
        Where to cache it; the user cache directory when ``None``.
    """
    try:
        name = CGMES_SHACL_FILES[profile]
    except KeyError:
        raise ValueError(
            f"Unknown CGMES SHACL profile {profile!r}; "
            f"expected one of {sorted(CGMES_SHACL_FILES)}"
        ) from None

    directory = _resolve(cache_dir, "cgmes-shacl", CGMES_REF)
    return fetch(CGMES_REPO, CGMES_REF, CGMES_SHACL_PATH, name, directory / name)
