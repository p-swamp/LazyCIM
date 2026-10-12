"""``load_nordic44(create_dynamic=True)``: machine dynamics taken from TOPS."""

import pytest

from lazycim import CIMRepository, F, L, demo
from lazycim._nordic44_dynamics import machine_dynamics

CIM = "http://iec.ch/TC57/CIM100#"
RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
XSD_FLOAT = "http://www.w3.org/2001/XMLSchema#float"
DYNAMICS_FILE = "61970-600-2_Dynamics-AP-Voc-RDFS2020.rdf"


@pytest.fixture(autouse=True)
def _forget_memoised_graphs():
    demo.nordic44_graph.cache_clear()
    yield
    demo.nordic44_graph.cache_clear()


def _ontology(tmp_path, name, body):
    path = tmp_path / name
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#">
{body}
</rdf:RDF>
""",
        encoding="utf-8",
    )
    return path


def _subclass(name, parent):
    return f"""<rdf:Description rdf:about="{CIM}{name}">
        <rdfs:subClassOf rdf:resource="{CIM}{parent}"/>
    </rdf:Description>"""


def _attribute(name, domain):
    return f"""<rdf:Description rdf:about="{CIM}{domain}.{name}">
        <rdfs:domain rdf:resource="{CIM}{domain}"/>
        <rdfs:range rdf:resource="{XSD_FLOAT}"/>
    </rdf:Description>"""


@pytest.fixture
def fake_nordic(monkeypatch, tmp_path):
    """Two machines, one at a rated S TOPS has and one in between two it has."""
    instances = tmp_path / "Nordic44_EQ.xml"
    instances.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="{CIM}">
    <cim:SynchronousMachine rdf:ID="_m1">
        <cim:IdentifiedObject.mRID>M1</cim:IdentifiedObject.mRID>
        <cim:RotatingMachine.ratedS>1357</cim:RotatingMachine.ratedS>
    </cim:SynchronousMachine>
    <cim:SynchronousMachine rdf:ID="_m2">
        <cim:IdentifiedObject.mRID>M2</cim:IdentifiedObject.mRID>
        <cim:RotatingMachine.ratedS>1000.4</cim:RotatingMachine.ratedS>
    </cim:SynchronousMachine>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    equipment = _ontology(
        tmp_path,
        "Equipment-AP.rdf",
        "\n".join(
            [
                _subclass("RotatingMachine", "IdentifiedObject"),
                _subclass("SynchronousMachine", "RotatingMachine"),
                _attribute("ratedS", "RotatingMachine"),
            ]
        ),
    )
    association = f"""<rdf:Description rdf:about="{CIM}SynchronousMachineDynamics.SynchronousMachine">
        <rdfs:domain rdf:resource="{CIM}SynchronousMachineDynamics"/>
        <rdfs:range rdf:resource="{CIM}SynchronousMachine"/>
    </rdf:Description>"""
    dynamics = _ontology(
        tmp_path,
        "Dynamics-AP.rdf",
        "\n".join(
            [
                _subclass("RotatingMachineDynamics", "IdentifiedObject"),
                _subclass("SynchronousMachineDynamics", "RotatingMachineDynamics"),
                _subclass(
                    "SynchronousMachineTimeConstantReactance",
                    "SynchronousMachineDynamics",
                ),
                _attribute("inertia", "RotatingMachineDynamics"),
                _attribute("damping", "RotatingMachineDynamics"),
                *(
                    _attribute(name, "SynchronousMachineTimeConstantReactance")
                    for name in (
                        "xDirectSync",
                        "xQuadSync",
                        "xDirectTrans",
                        "xQuadTrans",
                        "xDirectSubtrans",
                        "xQuadSubtrans",
                        "tpdo",
                        "tpqo",
                        "tppdo",
                        "tppqo",
                    )
                ),
                association,
            ]
        ),
    )

    def profiles(cache_dir=None, files=None):
        return [equipment, dynamics] if DYNAMICS_FILE in (files or ()) else [equipment]

    monkeypatch.setattr(demo._corpora, "nordic44_files", lambda *a, **k: [instances])
    monkeypatch.setattr(demo._corpora, "cgmes_rdfs_files", profiles)


def _dynamics(repo):
    return repo.query(L.SynchronousMachineTimeConstantReactances).to_dataframe(
        machine=F.SynchronousMachine.mRID,
        H=F.inertia,
        D=F.damping,
        X_d=F.xDirectSync,
        X_q=F.xQuadSync,
        X_d_t=F.xDirectTrans,
        X_q_t=F.xQuadTrans,
        X_d_st=F.xDirectSubtrans,
        X_q_st=F.xQuadSubtrans,
        T_d0_t=F.tpdo,
        T_q0_t=F.tpqo,
        T_d0_st=F.tppdo,
        T_q0_st=F.tppqo,
    )


# ======================================================
# The TOPS table
# ======================================================


def test_a_rated_power_in_the_tops_model_gets_its_own_parameters():
    assert machine_dynamics(1357) == {
        "inertia": 4.543,
        "damping": 0,
        "xDirectSync": 1.036,
        "xQuadSync": 0.63,
        "xDirectTrans": 0.28,
        "xQuadTrans": 0.63,
        "xDirectSubtrans": 0.21,
        "xQuadSubtrans": 0.21,
        "tpdo": 10.13,
        "tpqo": 1,
        "tppdo": 0.06,
        "tppqo": 0.1,
    }


def test_another_rated_power_gets_the_nearest_tops_machine():
    assert machine_dynamics(1000.4) == machine_dynamics(1000)
    assert machine_dynamics(1e6) == machine_dynamics(2144.444)
    assert machine_dynamics(1) == machine_dynamics(896.59)


def test_equally_near_machines_resolve_to_the_first_listed():
    assert machine_dynamics(1100)["inertia"] == 3.558
    assert machine_dynamics(1300)["inertia"] == 5.97


# ======================================================
# load_nordic44
# ======================================================


def test_no_dynamics_are_created_by_default(fake_nordic):
    repo = demo.load_nordic44()

    assert repo.query(L.SynchronousMachineTimeConstantReactances).count() == 0


def test_every_machine_gets_a_dynamics_object(fake_nordic):
    repo = demo.load_nordic44(create_dynamic=True)

    frame = _dynamics(repo).set_index("machine")

    assert sorted(frame.index) == ["M1", "M2"]
    assert frame.loc["M1", "X_d"] == 1.036
    assert frame.loc["M2", "X_d"] == 0.75
    assert frame.loc["M1", "T_d0_st"] == 0.06


def test_the_created_dynamics_are_committed(fake_nordic):
    repo = demo.load_nordic44(create_dynamic=True)

    assert repo.status().created == []


def test_each_repository_has_its_own_dynamics(fake_nordic):
    demo.load_nordic44(create_dynamic=True)

    assert (
        demo.load_nordic44(create_dynamic=True)
        .query(L.SynchronousMachineTimeConstantReactances)
        .count()
        == 2
    )
    assert (
        demo.load_nordic44().query(L.SynchronousMachineTimeConstantReactances).count()
        == 0
    )


def test_dynamics_need_the_ontology(fake_nordic):
    with pytest.raises(
        ValueError, match=r"^create_dynamic needs the CGMES profiles: ontology=True$"
    ):
        demo.load_nordic44(ontology=False, create_dynamic=True)


def test_dynamics_need_a_private_copy_of_the_graph(fake_nordic):
    with pytest.raises(
        ValueError,
        match=r"^create_dynamic writes to the graph, so it needs fresh=True$",
    ):
        demo.load_nordic44(fresh=False, create_dynamic=True)


# ======================================================
# add_nordic44_dynamics
# ======================================================


def test_dynamics_can_be_added_to_a_repository_of_ones_own(fake_nordic):
    repo = CIMRepository(
        demo.nordic44_backend(dynamics=True), default_namespace=demo.CIM100
    )

    added = demo.add_nordic44_dynamics(repo)

    assert added == 2
    assert sorted(_dynamics(repo)["machine"]) == ["M1", "M2"]
    assert repo.status().created == []


def test_adding_dynamics_twice_adds_nothing_the_second_time(fake_nordic):
    repo = demo.load_nordic44(create_dynamic=True)

    assert demo.add_nordic44_dynamics(repo) == 0
    assert repo.query(L.SynchronousMachineTimeConstantReactances).count() == 2
