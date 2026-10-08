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

import difflib
import shutil
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef

from lazycim import CIMRepository, F, L
from lazycim._corpora import CGMES_DEMO_FILES
from lazycim._corpora import cgmes_rdfs_files as fetch_rdfs

from ..fixtures.corpora import CACHE_DIR, CorpusUnavailable, microgrid_files

pytestmark = [pytest.mark.integration, pytest.mark.slow]

CIM = "http://iec.ch/TC57/CIM100#"
MD = "http://iec.ch/TC57/61970-552/ModelDescription/1#"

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
    return {profile_of(path): Path(shutil.copy2(path, directory)) for path in files}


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


# ======================================================
# Loading, editing and exporting through LazyCIM
# ======================================================


def load(files: dict) -> CIMRepository:
    """A repository over MicroGrid files, with the CGMES vocabularies."""
    pytest.importorskip("kgraphpy", reason="needs the 'kgraphpy' extra")
    from lazycim import KGraphPyBackend

    try:
        vocabularies = fetch_rdfs(CACHE_DIR, CGMES_DEMO_FILES)
    except CorpusUnavailable as error:
        pytest.skip(f"CGMES RDFS profiles unavailable: {error}")

    backend = KGraphPyBackend(
        "microgrid",
        files=[str(path) for path in files.values()],
        ontology=[str(path) for path in vocabularies],
    )
    return CIMRepository(backend, default_namespace=CIM)


def named(repo: CIMRepository, collection: str, name: str):
    found = repo.query(getattr(L, collection)).where(F.name == name).first()
    assert found is not None, (collection, name)
    return found


def apply_scenario(repo: CIMRepository) -> dict:
    """A realistic batch of work on MicroGrid, through LazyCIM only.

    Returns the objects later assertions look for, by role.
    """
    # --- Modify existing equipment (EQ) and operating state (SSH).
    line = named(repo, "ACLineSegments", "BE-Line_1")
    line.r = 2.2
    line.x = 68.2
    named(repo, "Substations", "Anvers").name = "Anvers (upgraded)"

    named(repo, "ConformLoads", "BE-Load_2").p = 222.5
    named(repo, "ConformLoads", "BE-Load_2").q = 55.5
    generator = named(repo, "SynchronousMachines", "BE-G1")
    generator.p = -95.0
    generator.q = -45.0
    named(repo, "RatioTapChangers", "BE-TR2_3").step = 16

    opened = named(repo, "ACLineSegments", "BE-Line_3")
    opened.inService = False
    opened.Terminals[0].connected = False

    # --- Delete a load with everything that points at it (EQ, SSH, TP, SV).
    doomed = named(repo, "ConformLoads", "BE-Load_1")
    for terminal in doomed.Terminals:
        for flow in terminal.SvPowerFlows:
            flow.delete()
        terminal.delete()
    for status in doomed.SvStatuses:
        status.delete()
    doomed_uri = doomed.uri
    doomed.delete()

    # --- Create a 110 kV substation, fed by a new line (EQ, SSH, TP, GL).
    base_voltage = named(repo, "BaseVoltages", "110.00 kV")
    substation = repo.L.Substation(
        name="LazyCIM Sub", Region=named(repo, "SubGeographicalRegions", "ELIA-Anvers")
    )
    level = repo.L.VoltageLevel(
        name="LazyCIM 110", BaseVoltage=base_voltage, Substation=substation
    )
    node = repo.L.ConnectivityNode(name="LazyCIM CN", ConnectivityNodeContainer=level)
    topological = repo.L.TopologicalNode(
        name="LazyCIM TN", BaseVoltage=base_voltage, ConnectivityNodeContainer=level
    )
    node.TopologicalNode = topological

    busbar = repo.L.BusbarSection(
        name="LazyCIM Busbar", EquipmentContainer=level, inService=True
    )
    repo.L.Terminal(
        name="LazyCIM Busbar T1",
        sequenceNumber=1,
        ConductingEquipment=busbar,
        ConnectivityNode=node,
        TopologicalNode=topological,
        connected=True,
    )

    far_end = next(
        terminal
        for terminal in named(repo, "ACLineSegments", "BE-Line_2").Terminals
        if terminal.ConnectivityNode is not None
    )
    feeder = repo.L.ACLineSegment(
        name="LazyCIM Line", r=1.5, x=20.0, bch=0.0001, inService=True
    )
    for number, (end_node, end_topological) in enumerate(
        [
            (node, topological),
            (far_end.ConnectivityNode, far_end.TopologicalNode),
        ],
        start=1,
    ):
        repo.L.Terminal(
            name=f"LazyCIM Line T{number}",
            sequenceNumber=number,
            ConductingEquipment=feeder,
            ConnectivityNode=end_node,
            TopologicalNode=end_topological,
            connected=True,
        )

    load = repo.L.ConformLoad(
        name="LazyCIM Load",
        LoadGroup=named(repo, "ConformLoadGroups", "ELIA-AnversconfLoadGr"),
        EquipmentContainer=level,
        p=12.5,
        q=3.5,
        inService=True,
    )
    repo.L.Terminal(
        name="LazyCIM Load T1",
        sequenceNumber=1,
        ConductingEquipment=load,
        ConnectivityNode=node,
        TopologicalNode=topological,
        connected=True,
    )

    location = repo.L.Location(
        name="LazyCIM Sub",
        CoordinateSystem=named(repo, "CoordinateSystems", "WGS84"),
        PowerSystemResources=substation,
    )
    repo.L.PositionPoint(
        Location=location, sequenceNumber=1, xPosition="4.40", yPosition="51.22"
    )

    repo.commit()
    return {
        "line": line,
        "substation": substation,
        "level": level,
        "feeder": feeder,
        "load": load,
        "location": location,
        "doomed": doomed_uri,
    }


@pytest.fixture
def exported(source_files, tmp_path):
    """MicroGrid after the scenario, exported with bumped headers."""
    repo = load(source_files)
    created = apply_scenario(repo)
    report = repo.export(tmp_path / "out", bump_header=True)
    files = {profile_of(file.target): file.target for file in report.files.values()}
    return repo, created, report, files


def as_written(graph) -> set:
    return {
        (s, p, Literal(str(o)) if isinstance(o, Literal) else o) for s, p, o in graph
    }


def test_every_file_is_patched_and_holds_exactly_its_edits(source_files, exported):
    repo, _created, report, files = exported
    from kgraphpy.utilities import load_cimxml_graph

    assert not [f.source.name for f in report.files.values() if f.rewritten]
    assert sorted(profile_of(f.source) for f in report.changed) == [
        "EQ",
        "GL",
        "SSH",
        "SV",
        "TP",
    ]
    # The boundary set is untouched; only its bumped header differs.
    boundary = next(f for f in report.files.values() if profile_of(f.source) == BD)
    assert not boundary.changed
    before = source_files[BD].read_text(encoding="utf-8").splitlines()
    after = files[BD].read_text(encoding="utf-8").splitlines()
    changed_lines = [
        line
        for line in difflib.unified_diff(before, after, lineterm="", n=0)
        if line[:1] in "+-" and not line.startswith(("+++", "---"))
    ]
    assert changed_lines
    assert all("md:" in line for line in changed_lines), changed_lines

    for source in repo.db.sources:
        if source.kind != "instance":
            continue
        file = report.files[source.path]
        written = as_written(load_cimxml_graph(file.target))
        header = {
            t
            for t in written
            if t[0]
            == next(iter(s for s, p, o in written if o == URIRef(f"{MD}FullModel")))
        }
        body = written - header
        assert body == (as_written(source.triples) - set(file.removed)) | set(
            file.added
        ), source.path.name


def test_created_objects_state_only_what_their_class_declares(exported):
    # A PositionPoint is not an IdentifiedObject: neither the source's points
    # nor the one the scenario created may state an mRID.
    from kgraphpy.utilities import load_cimxml_graph

    _repo, _created, _report, files = exported
    location = load_cimxml_graph(files[GL])
    points = set(
        location.subjects(
            URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type"),
            URIRef(f"{CIM}PositionPoint"),
        )
    )

    assert len(points) == 28
    for point in points:
        assert (point, URIRef(f"{CIM}IdentifiedObject.mRID"), None) not in location


def test_the_exported_files_reload_with_every_edit(exported):
    _repo, created, _report, files = exported

    reloaded = load(files)

    line = named(reloaded, "ACLineSegments", "BE-Line_1")
    assert (line.r, line.x) == (pytest.approx(2.2), pytest.approx(68.2))
    assert named(reloaded, "Substations", "Anvers (upgraded)") is not None
    assert named(reloaded, "ConformLoads", "BE-Load_2").p == pytest.approx(222.5)
    assert named(reloaded, "SynchronousMachines", "BE-G1").p == pytest.approx(-95.0)
    assert named(reloaded, "RatioTapChangers", "BE-TR2_3").step == 16
    assert named(reloaded, "ACLineSegments", "BE-Line_3").inService is False

    assert reloaded.query(L.ConformLoads).where(F.name == "BE-Load_1").count() == 0
    assert reloaded.from_uri(created["doomed"]) is None or (
        reloaded.query(L.ConformLoads).count() == 3
    )

    substation = named(reloaded, "Substations", "LazyCIM Sub")
    level = named(reloaded, "VoltageLevels", "LazyCIM 110")
    assert level.Substation.uri == substation.uri
    feeder = named(reloaded, "ACLineSegments", "LazyCIM Line")
    assert len(feeder.Terminals) == 2
    assert feeder.inService is True
    assert named(reloaded, "ConformLoads", "LazyCIM Load").q == pytest.approx(3.5)
    assert named(reloaded, "Locations", "LazyCIM Sub") is not None


# ======================================================
# Conformity, as KGVerifyPy sees it
# ======================================================


def kinds(verdict) -> set:
    """Violations without their focus node: what kind of problem, not where."""
    return {
        (path, component, message)
        for _focus, path, component, message in verdict.violations
    }


def test_the_exported_files_are_as_conformant_as_the_source(
    source_files, exported, verify_files
):
    _repo, _created, _report, files = exported

    before = run_shape_sets(verify_files, source_files)
    after = run_shape_sets(verify_files, files)

    for key in SHAPE_SETS:
        if before[key].conforms:
            assert after[key].conforms, (key, after[key].violations)
        else:
            assert kinds(after[key]) <= kinds(before[key]), (
                key,
                kinds(after[key]) - kinds(before[key]),
            )

    for profile in files:
        header_before = verify_files([source_files[profile]], "header")
        header_after = verify_files([files[profile]], "header")
        assert kinds(header_after) <= kinds(header_before), profile


def test_the_new_objects_are_actually_validated(exported):
    """Conformity would be vacuous if no shape targeted what was created."""
    from kgverifypy.data_handler import DataHandler
    from kgverifypy.validation_service import find_focus_nodes

    from ..fixtures.corpora import cgmes_shacl_file

    _repo, created, _report, files = exported
    handler = DataHandler()
    handler.set_data_files([str(files[EQ]), str(files[BD])], "cimxml")
    handler.load_data_files()
    shapes = Graph().parse(str(cgmes_shacl_file("equipment_simple")), format="turtle")

    focused = {
        str(node)
        for _shape, nodes in find_focus_nodes(handler.data_graph, shapes)
        for node in nodes
    }

    for role in ("substation", "level", "feeder", "load"):
        assert created[role].uri in focused, role


def test_a_broken_edit_is_caught(source_files, tmp_path, verify_files):
    """The negative control: the check can fail, and fails on the right thing."""
    repo = load(source_files)
    line = named(repo, "ACLineSegments", "BE-Line_1")
    line.r = None
    repo.commit()

    report = repo.export(tmp_path / "broken")
    files = {profile_of(f.target): f.target for f in report.files.values()}

    verdict = verify_files([files[EQ], files[BD]], "equipment_simple")

    assert not verdict.conforms
    assert any(
        focus == line.uri
        and path.endswith("ACLineSegment.r")
        and "MinCount" in component
        for focus, path, component, _message in verdict.violations
    ), verdict.violations
