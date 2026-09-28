"""ENTSO-E's MicroGrid, edited through LazyCIM, exported, and checked by KGVerifyPy.

Nordic44 proves export keeps files byte-for-byte where nothing changed. This
proves something different on a model from a different author: that a realistic
batch of edits, creations and deletions, written back as the original CGMES
files, still satisfies the constraints ENTSO-E publishes for them -- checked by
KGVerifyPy exactly as a user would check a file set.

The test model is the Belgian MicroGrid of the CGMES 3.0 conformity test
configuration, owned by ENTSO-E and provided "as is", with its boundary set.

Real models are not perfectly clean, MicroGrid included, so conformity is
judged against the source's own validation: shape sets the source passes must
still pass, and the others must gain no violation.
"""

from __future__ import annotations

import shutil

import pytest

from ..fixtures.corpora import CorpusUnavailable, microgrid_files

pytestmark = [pytest.mark.integration, pytest.mark.slow]

CIM = "http://iec.ch/TC57/CIM100#"

#: File suffixes, in the order microgrid_files() returns them.
EQ, SSH, TP, SV, GL, BD = "EQ", "SSH", "TP", "SV", "GL", "BD"

#: Which files each shape set is run over. Boundary objects -- base voltages,
#: for one -- are referenced from EQ, so EQ is validated with the boundary set.
SHAPE_SETS: dict[str, tuple[str, ...]] = {
    "equipment_simple": (EQ, BD),
    "boundary_simple": (BD,),
    "steady_state_simple": (SSH,),
    "topology_simple": (TP,),
    "state_variables_simple": (SV,),
    "geographical_location_simple": (GL,),
    "identified_object": (EQ, BD),
    "steady_state_complex": (EQ, SSH, BD),
    "all_profiles_solved": (EQ, SSH, TP, SV, GL, BD),
}

#: What the unedited source reports. Everything else conforms.
KNOWN_BASELINE = {"steady_state_simple": 17}


def profile_of(path) -> str:
    return "BD" if "_EQ_BD_" in path.name else path.stem.split("_")[-2]


@pytest.fixture
def source_files(tmp_path):
    """A private copy of MicroGrid, under a path with no UUID in it."""
    try:
        files = microgrid_files()
    except CorpusUnavailable as error:
        pytest.skip(f"MicroGrid corpus unavailable: {error}")

    directory = tmp_path / "source"
    directory.mkdir()
    return {profile_of(path): shutil.copy2(path, directory) for path in files}


def run_shape_sets(verify_files, files: dict) -> dict:
    return {
        key: verify_files([files[profile] for profile in profiles], key)
        for key, profiles in SHAPE_SETS.items()
    }


# ======================================================
# The baseline everything is compared against
# ======================================================


def test_the_source_validates_as_expected(source_files, verify_files):
    verdicts = run_shape_sets(verify_files, source_files)

    for key, verdict in verdicts.items():
        expected = KNOWN_BASELINE.get(key, 0)
        assert len(verdict.violations) == expected, (key, verdict.violations)
        assert verdict.conforms is (expected == 0), key

    for profile, path in source_files.items():
        header = verify_files([path], "header")
        assert len(header.violations) == 1, (profile, header.violations)
