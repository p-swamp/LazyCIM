"""The pinned CGMES corpora the integration tier runs against.

The download logic lives in :mod:`lazycim._corpora`, because `lazycim.demo`
serves the same corpora to users. This module only pins the cache to
``tests/data`` -- a location CI caches by key -- and selects the profile set
the tests use.
"""

from __future__ import annotations

from pathlib import Path

from lazycim import _corpora
from lazycim._corpora import (  # noqa: F401 - re-exported for the test suite
    CGMES_FILES,
    CGMES_REF,
    CGMES_SHACL_FILES,
    NORDIC44_FILES,
    NORDIC44_REF,
    CorpusUnavailable,
    downloads_allowed,
)

#: Kept inside the repository rather than a user cache, so CI can restore it
#: with actions/cache and the integration tier stays offline-capable.
CACHE_DIR = Path(__file__).resolve().parent.parent / "data"

#: The name the download switch had before it moved into the library.
DOWNLOAD_ENV_VAR = _corpora.LEGACY_DOWNLOAD_ENV


def nordic44_files() -> list[Path]:
    """Return the cached Nordic44 CIM/XML profile files, downloading if needed."""
    return _corpora.nordic44_files(CACHE_DIR)


def microgrid_files() -> list[Path]:
    """Return the cached MicroGrid CIM/XML files, downloading if needed."""
    return _corpora.microgrid_files(CACHE_DIR)


def nordic44_profile_file(suffix: str) -> Path:
    """Return the cached Nordic44 file for one profile, e.g. ``"_EQ.xml"``."""
    return _corpora.nordic44_profile_file(suffix, CACHE_DIR)


def cgmes_rdfs_files() -> list[Path]:
    """Return the cached ENTSO-E CGMES RDFS profiles, downloading if needed.

    Deliberately the test profile set, which excludes Operation: Nordic44 has
    known problems with operation variables. `lazycim.demo` loads the wider set.
    """
    return _corpora.cgmes_rdfs_files(CACHE_DIR, CGMES_FILES)


def cgmes_shacl_file(profile: str) -> Path:
    """Return the cached SHACL shapes for one CGMES profile, downloading if needed."""
    return _corpora.cgmes_shacl_file(profile, CACHE_DIR)


def svedala_files() -> list[Path]:
    """Return the cached Svedala grid and Network Code files, downloading if needed."""
    return _corpora.svedala_files(CACHE_DIR)


def svedala_profile_files() -> list[Path]:
    """Every vocabulary and DX-PROF descriptor Svedala needs, from the cache."""
    return [
        *_corpora.cgmes_rdfs_files(CACHE_DIR, _corpora.CGMES_DEMO_FILES),
        *_corpora.ncp_rdfs_files(CACHE_DIR),
        *_corpora.profile_descriptor_files(CACHE_DIR),
    ]


def ncp_shacl_file(profile: str) -> Path:
    """Return the cached SHACL shapes for one Network Code profile."""
    return _corpora.ncp_shacl_file(profile, CACHE_DIR)
