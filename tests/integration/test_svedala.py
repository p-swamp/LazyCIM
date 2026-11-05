"""ENTSO-E's Svedala, a grid and its Network Codes, through LazyCIM end to end.

Nordic44 and MicroGrid are grids alone. Svedala, from the ReliCapGrid test
configuration, is a CGMES 3.0 grid together with the Network Code (NC)
datasets that point into it: contingencies naming grid equipment, remedial
actions operating grid switches, assessed elements monitoring grid branches.

That exercises what no other corpus does:

* NC classes live in their own namespaces -- ``nc:`` and ``https://cim.ucaiug.io/ns#``
  -- beside the grid's CIM100, and references cross between them;
* NC files open with a W3C ``dcat:Dataset`` header rather than an
  ``md:FullModel``, and conform to an *application profile* that only a W3C
  DX-PROF descriptor ties to its vocabulary;
* the result has to satisfy ENTSO-E's NC shapes as well as the CGMES ones.

Svedala is CC BY-SA 4.0 with the IPR at ENTSO-E; it is downloaded on demand
and never committed. Counts are exact because the corpus is pinned.

Real models are not clean, and Svedala fails five of its own shape sets. So
conformity is judged against the source: nothing LazyCIM did not touch may
gain a violation, and what it created or edited may only show the kinds of
violation its class already shows in the source.
"""

from __future__ import annotations

import shutil
from pathlib import Path

import pytest
from rdflib import Graph, Literal, URIRef

from lazycim import CIMRepository, F, L
from lazycim.export import ProfileIndex

from ..fixtures.corpora import CorpusUnavailable, svedala_files, svedala_profile_files

# Validating the source and each export takes minutes.
pytestmark = [
    pytest.mark.integration,
    pytest.mark.slow,
    pytest.mark.timeout(900),
]

CIM = "http://iec.ch/TC57/CIM100#"
NC = "https://cim4.eu/ns/nc#"
CU = "https://cim.ucaiug.io/ns#"
MD = "http://iec.ch/TC57/61970-552/ModelDescription/1#"
DCAT = "http://www.w3.org/ns/dcat#"
DCTERMS = "http://purl.org/dc/terms/"
RDF_TYPE = URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")

EQ = "20220615T2230Z__Svedala_EQ_1.xml"
SSH = "20220615T2230Z_2D_Svedala_SSH_1.xml"
TP = "20220615T2230Z_2D_Svedala_TP_1.xml"
SV = "20220615T2230Z_2D_Svedala_SV_1.xml"
BOUNDARIES = (
    "Boundary_Border-Svedala-Belgovia.xml",
    "Boundary_Border-Svedala-Espheim.xml",
    "Grid_CommonData_CGM-CD.xml",
)
CO = "Svedala_CO.xml"
BELGOVIA_CO = "Svedala-Belgovia_CO.xml"
RA = "Svedala_RA.xml"
AE = "Svedala_AE.xml"
ER = "Svedala_ER.xml"
AS = "Svedala_AS.xml"
SIS = "Svedala_SIS.xml"
SSI = "Svedala_SSI.xml"
RAS = "Svedala_RAS_Jotunheim_agreed.xml"

#: The profile each file is tied to, by keyword. The boundary files conform
#: only to namespaces, which name no vocabulary.
KEYWORDS = {
    EQ: {"EQ"},
    SSH: {"SSH"},
    TP: {"TP"},
    SV: {"SV"},
    "Grid_CommonData_CGM-CD.xml": {"EQ"},
    "Org-NineRealms_CD.xml": {"ER"},
    AE: {"AE"},
    AS: {"AS"},
    CO: {"CO"},
    BELGOVIA_CO: {"CO"},
    ER: {"ER"},
    RA: {"RA"},
    SIS: {"SIS"},
    SSI: {"SSI"},
    RAS: {"RAS"},
}

#: Which files each shape set is run over. EQ is validated with the boundary
#: and common data it depends on.
SHAPE_SETS: dict[str, tuple[str, ...]] = {
    "equipment_simple": (EQ, *BOUNDARIES),
    "steady_state_simple": (SSH,),
    "topology_simple": (TP,),
    "state_variables_simple": (SV,),
    "identified_object": (EQ, *BOUNDARIES),
    "contingency_simple": (CO,),
    "contingency_complex": (CO,),
    "remedial_action_simple": (RA,),
    "assessed_element_simple": (AE,),
    "equipment_reliability_simple": (ER,),
    "availability_schedule_simple": (AS,),
    "state_instruction_schedule_simple": (SIS,),
    "steady_state_instruction_simple": (SSI,),
    "remedial_action_schedule_simple": (RAS,),
}


#: What the unedited source reports. Every other shape set conforms.
KNOWN_BASELINE = {
    "steady_state_simple": 279,
    "remedial_action_simple": 13,
    "equipment_reliability_simple": 11,
    "availability_schedule_simple": 1,
    "remedial_action_schedule_simple": 12,
}


# ======================================================
# Loading
# ======================================================


@pytest.fixture(scope="module")
def profiles() -> list[Path]:
    try:
        return svedala_profile_files()
    except CorpusUnavailable as error:
        pytest.skip(f"CGMES/NC profiles unavailable: {error}")


@pytest.fixture(scope="module")
def source_files(tmp_path_factory) -> dict[str, Path]:
    """A private copy of Svedala, under a path with no UUID in it."""
    try:
        files = svedala_files()
    except CorpusUnavailable as error:
        pytest.skip(f"Svedala corpus unavailable: {error}")

    directory = tmp_path_factory.mktemp("svedala") / "source"
    directory.mkdir()
    return {path.name: Path(shutil.copy2(path, directory)) for path in files}


def load(files: dict[str, Path], profiles: list[Path]) -> CIMRepository:
    """A repository over Svedala files, with every vocabulary and descriptor."""
    pytest.importorskip("kgraphpy", reason="needs the 'kgraphpy' extra")
    from lazycim import KGraphPyBackend

    backend = KGraphPyBackend(
        "svedala",
        files=[str(path) for path in files.values()],
        ontology=[str(path) for path in profiles],
    )
    return CIMRepository(backend, default_namespace=CIM)


@pytest.fixture(scope="module")
def svedala(source_files, profiles) -> CIMRepository:
    """Svedala as loaded, shared by the tests that only read."""
    return load(source_files, profiles)


@pytest.fixture
def repo(svedala) -> CIMRepository:
    """A fresh repository over the shared graph, so caches never leak."""
    return CIMRepository(svedala.db, default_namespace=CIM)


def named(repo: CIMRepository, collection: str, name: str, namespace: str = CIM):
    found = repo.query(getattr(L, collection), namespace=namespace).where(
        F.name == name
    )
    matches = found.all()
    assert len(matches) == 1, (collection, name, len(matches))
    return matches[0]


# ======================================================
# The grid
# ======================================================


def test_the_grid_is_all_there(repo):
    assert repo.query(L.ACLineSegments).count() == 97
    assert repo.query(L.Substations).count() == 56
    assert repo.query(L.PowerTransformers).count() == 53
    assert repo.query(L.ConformLoads).count() == 73
    assert repo.query(L.SynchronousMachines).count() == 39


def test_grid_state_is_read_from_every_profile(repo):
    load = named(repo, "ConformLoads", "FT61_T3_LAST")

    assert load.p == pytest.approx(131.191)
    assert all(terminal.TopologicalNode is not None for terminal in load.Terminals)


# ======================================================
# The Network Codes
# ======================================================


def test_the_network_codes_are_all_there(repo):
    assert repo.query(L.OrdinaryContingencys, namespace=NC).count() == 89
    assert repo.query(L.AssessedElements, namespace=NC).count() == 87
    assert repo.query(L.GridStateAlterationRemedialActions, namespace=NC).count() == 12
    assert repo.query(L.TopologyActions, namespace=NC).count() == 22
    assert repo.query(L.ContingencyEquipments, namespace=CU).count() == 95


def test_every_file_is_tied_to_its_vocabulary(svedala):
    """W3C first: NC files reach their vocabulary only through DX-PROF."""
    sources = svedala.db.sources
    index = ProfileIndex.from_sources(sources)

    keywords = {
        source.path.name: {
            index.keyword(profile) for profile in index.resolve(source.profiles)
        }
        for source in sources
        if source.kind == "instance"
    }

    for name, expected in KEYWORDS.items():
        assert keywords[name] == expected, name
    for name in BOUNDARIES[:2]:
        assert keywords[name] == set(), name


def test_a_contingency_names_grid_equipment(repo):
    element = named(repo, "ContingencyEquipments", "T1", CU)

    equipment = repo.from_uri(element.Equipment.uri)
    assert type(equipment).__name__ == "PowerTransformer"
    assert equipment.name == "DALBO_G1_TRAFO"
    assert element.Contingency.name == "CO1"
    assert (
        element.contingentStatus.uri
        == f"{CU}ContingencyEquipmentStatusKind.outOfService"
    )


def test_grid_equipment_knows_its_contingencies(repo):
    transformer = named(repo, "PowerTransformers", "DALBO_G1_TRAFO")

    assert [element.name for element in transformer.ContingencyEquipments] == ["T1"]


def test_a_remedial_action_operates_a_grid_switch(repo):
    switches = {
        action.Switch.uri
        for action in repo.query(L.TopologyActions, namespace=NC).all()
    }

    kinds = {type(repo.from_uri(uri)).__name__ for uri in switches}
    assert kinds <= {"Breaker", "Disconnector", "LoadBreakSwitch", "Switch"}
    assert "FT41_BAC400-S" in {repo.from_uri(uri).name for uri in switches}


def test_four_contingency_elements_point_outside_the_model(svedala):
    """Pinned so a fix upstream -- or a loss here -- is noticed."""
    result = svedala.db.execute(
        f"""
        SELECT (COUNT(?equipment) AS ?n) WHERE {{
            ?element <{CU}ContingencyEquipment.Equipment> ?equipment .
            FILTER NOT EXISTS {{ ?equipment a ?type }}
        }}
        """
    )

    assert int(result["results"]["bindings"][0]["n"]["value"]) == 4


# ======================================================
# Editing, exporting, reloading
# ======================================================


def is_typed(repo: CIMRepository, uri: str) -> bool:
    """Whether the model says what ``uri`` is -- false for a dangling reference."""
    result = repo.db.execute(f"SELECT ?type WHERE {{ <{uri}> a ?type }} LIMIT 1")
    return bool(result["results"]["bindings"])


def into_the_svedala_co_file(triple, candidates):
    """Svedala has two Contingency files; new contingencies are its own."""
    return next(source for source in candidates if source.path.name == CO)


def apply_scenario(repo: CIMRepository) -> dict:
    """A realistic batch of grid and Network Code work, through LazyCIM only."""
    # --- Grid: a line's impedance (EQ) and a load's set point (SSH).
    line = named(repo, "ACLineSegments", "CL15")
    line.r = 9.9
    line.x = 130.0
    load = named(repo, "ConformLoads", "FT61_T3_LAST")
    load.p = 140.0

    # --- RA: a remedial action is re-described.
    action = named(repo, "GridStateAlterationRemedialActions", "RA11", NC)
    action.description = "Preventive RA: TopologyAction (load trip), reviewed"

    # --- CO: a new N-1 contingency on the edited line, modelled on CO1.
    template = named(repo, "ContingencyEquipments", "T1", CU)
    contingency = repo.L.OrdinaryContingency(
        namespace=NC,
        name="LazyCIM N-1 CL15",
        normalMustStudy=True,
        EquipmentOperator=template.Contingency.EquipmentOperator,
    )
    element = repo.L.ContingencyEquipment(
        namespace=CU,
        name="LazyCIM CL15 out",
        Contingency=contingency,
        Equipment=line,
        contingentStatus=template.contingentStatus,
    )

    # --- CO: a contingency on equipment the model does not have is withdrawn,
    # element and all. (Withdrawing an element alone would leave its
    # contingency with too few, as SHACL rightly says.)
    doomed = min(
        (
            element
            for element in repo.query(L.ContingencyEquipments, namespace=CU).all()
            if not is_typed(repo, element.Equipment.uri)
        ),
        key=lambda element: element.uri,
    )
    doomed_uri, doomed_contingency_uri = doomed.uri, doomed.Contingency.uri
    repo.from_uri(doomed_contingency_uri).delete()
    doomed.delete()

    repo.commit()
    return {
        "line": line.uri,
        "load": load.uri,
        "action": action.uri,
        "contingency": contingency.uri,
        "element": element.uri,
        "doomed": doomed_uri,
        "doomed_contingency": doomed_contingency_uri,
    }


@pytest.fixture(scope="module")
def exported(source_files, profiles, tmp_path_factory):
    """Svedala after the scenario, exported with bumped headers."""
    repo = load(source_files, profiles)
    touched = apply_scenario(repo)
    target = tmp_path_factory.mktemp("svedala") / "out"
    report = repo.export(target, bump_header=True, route=into_the_svedala_co_file)
    files = {file.target.name: file.target for file in report.files.values()}
    return repo, touched, report, files


def as_written(graph) -> set:
    return {
        (s, p, Literal(str(o)) if isinstance(o, Literal) else o) for s, p, o in graph
    }


def test_exactly_the_edited_files_change(exported):
    """The grid's EQ and SSH, the RA file, and both Contingency files: the new
    contingency went to Svedala's own, the withdrawn one lived in the
    Svedala-Belgovia one."""
    _repo, _touched, report, _files = exported

    assert sorted(file.source.name for file in report.changed) == sorted(
        [EQ, SSH, CO, BELGOVIA_CO, RA]
    )


def reread(path: Path):
    """One exported file, read back the way LazyCIM read the source.

    Through KGraphPyBackend rather than kgraphpy's own loader: identifiers that
    are not UUIDs resolve against one fixed base there, as in the source.
    """
    from lazycim import KGraphPyBackend

    return KGraphPyBackend("reread", files=[str(path)]).sources[0]


def test_every_file_holds_exactly_its_edits(exported):
    repo, _touched, report, _files = exported

    for source in repo.db.sources:
        if source.kind != "instance":
            continue
        file = report.files[source.path]
        body = as_written(reread(file.target).triples)
        expected = (as_written(source.triples) - set(file.removed)) | set(file.added)
        assert body == expected, source.path.name


def file_header(graph) -> URIRef:
    from lazycim._header import find_header

    found = find_header(graph)
    assert found is not None
    return found.subject


def test_each_header_is_bumped_in_its_own_vocabulary(exported):
    from kgraphpy.utilities import load_cimxml_graph

    repo, _touched, _report, files = exported
    old = {
        source.path.name: source.header_subject
        for source in repo.db.sources
        if source.kind == "instance"
    }
    new = {name: file_header(load_cimxml_graph(path)) for name, path in files.items()}

    co = load_cimxml_graph(files[CO])
    assert co.value(new[CO], URIRef(f"{DCAT}previousVersion")) == old[CO]
    assert co.value(new[CO], URIRef(f"{DCAT}version")) == Literal("1.0.1")
    assert not [p for p in co.predicates(new[CO]) if str(p).startswith(MD)]

    eq = load_cimxml_graph(files[EQ])
    assert eq.value(new[EQ], URIRef(f"{MD}Model.Supersedes")) == old[EQ]
    assert set(eq.objects(new[EQ], URIRef(f"{MD}Model.DependentOn"))) == {
        new[name] for name in BOUNDARIES
    }

    # An NC dataset that requires the grid follows it to its new identity.
    er = load_cimxml_graph(files[ER])
    assert set(er.objects(new[ER], URIRef(f"{DCTERMS}requires"))) == {new[EQ]}


@pytest.mark.xfail(
    strict=True,
    reason=(
        "Svedala's layout is outside what the line patcher takes apart: its "
        "DCAT headers wrap literals over several lines, and its grid uses "
        "32-hex identifiers (#_65dd04e7...) that are not UUIDs. Every file is "
        "rewritten whole instead -- correct, but not a minimal diff."
    ),
)
def test_every_file_is_patched_in_place(exported):
    _repo, _touched, report, _files = exported

    assert not [file.source.name for file in report.files.values() if file.rewritten]


def test_the_exported_files_reload_with_every_edit(exported, profiles):
    _repo, touched, _report, files = exported

    reloaded = load(files, profiles)

    line = reloaded.from_uri(touched["line"])
    assert (line.r, line.x) == (pytest.approx(9.9), pytest.approx(130.0))
    assert reloaded.from_uri(touched["load"]).p == pytest.approx(140.0)
    assert reloaded.from_uri(touched["action"]).description.endswith("reviewed")

    element = named(reloaded, "ContingencyEquipments", "LazyCIM CL15 out", CU)
    assert element.uri == touched["element"]
    assert element.Equipment.uri == touched["line"]
    assert element.Contingency.name == "LazyCIM N-1 CL15"
    # One contingency created, one withdrawn with its element.
    assert reloaded.query(L.OrdinaryContingencys, namespace=NC).count() == 89
    assert reloaded.query(L.ContingencyEquipments, namespace=CU).count() == 95
    assert not is_typed(reloaded, touched["doomed"])
    assert not is_typed(reloaded, touched["doomed_contingency"])


# ======================================================
# Conformity, as KGVerifyPy sees it
# ======================================================


def run_shape_sets(verify_files, files: dict[str, Path]) -> dict:
    return {
        key: verify_files([files[name] for name in names], key)
        for key, names in SHAPE_SETS.items()
    }


@pytest.fixture(scope="module")
def source_verdicts(source_files, verify_files):
    return run_shape_sets(verify_files, source_files)


def test_the_source_validates_as_recorded(source_verdicts):
    """The baseline: Svedala as published, before LazyCIM touches it."""
    for key, verdict in source_verdicts.items():
        expected = KNOWN_BASELINE.get(key, 0)
        assert len(verdict.violations) == expected, (key, len(verdict.violations))
        assert verdict.conforms is (expected == 0), key


def types_of(graph: Graph) -> dict[str, set[str]]:
    types: dict[str, set[str]] = {}
    for subject, cls in graph.subject_objects(RDF_TYPE):
        types.setdefault(str(subject), set()).add(str(cls))
    return types


def test_the_exported_files_are_as_conformant_as_the_source(
    exported, source_verdicts, verify_files
):
    repo, touched, _report, files = exported
    after = run_shape_sets(verify_files, files)
    touched_uris = set(touched.values())
    types = types_of(repo.db.graph)

    for key in SHAPE_SETS:
        before = {
            (focus, path, component)
            for focus, path, component, _message in source_verdicts[key].violations
        }
        # What each class already suffers in the source.
        by_class: dict[str, set[tuple[str, str]]] = {}
        for focus, path, component in before:
            for cls in types.get(focus, ()):
                by_class.setdefault(cls, set()).add((path, component))

        for focus, path, component, message in after[key].violations:
            if focus in touched_uris:
                allowed = set().union(*(by_class.get(c, set()) for c in types[focus]))
                assert (path, component) in allowed, (key, focus, path, message)
            else:
                assert (focus, path, component) in before, (key, focus, path, message)


def test_the_new_objects_are_actually_validated(exported):
    """Conformity would be vacuous if no shape targeted what was created."""
    from kgverifypy.data_handler import DataHandler
    from kgverifypy.validation_service import find_focus_nodes

    from ..fixtures.corpora import ncp_shacl_file

    _repo, touched, _report, files = exported
    handler = DataHandler()
    handler.set_data_files([str(files[CO])], "cimxml")
    handler.load_data_files()
    shapes = Graph().parse(str(ncp_shacl_file("contingency_simple")), format="turtle")

    focused = {
        str(node)
        for _shape, nodes in find_focus_nodes(handler.data_graph, shapes)
        for node in nodes
    }

    assert {touched["contingency"], touched["element"]} <= focused


def test_a_broken_network_code_edit_is_caught(
    source_files, profiles, tmp_path, verify_files
):
    """The negative control: a contingency element that names no equipment."""
    repo = load(source_files, profiles)
    element = named(repo, "ContingencyEquipments", "T2", CU)
    element.Equipment = None
    repo.commit()

    report = repo.export(tmp_path / "broken")
    files = {file.target.name: file.target for file in report.files.values()}

    verdict = verify_files([files[CO]], "contingency_simple")

    assert any(
        focus == element.uri
        and path.endswith("ContingencyEquipment.Equipment")
        and "MinCount" in component
        for focus, path, component, _message in verdict.violations
    ), verdict.violations
