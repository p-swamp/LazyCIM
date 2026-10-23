"""Drawing ReliCapGrid's Svedala, with its Network Code data on top.

Svedala keeps CIM and Network Code classes in one store, under several
namespaces, so it is where drawing meets name ambiguity and aliases. It has
TP and SV but no GL or DL, so every layout here is computed.
"""

from __future__ import annotations

from collections import Counter
from pathlib import Path

import pytest

from lazycim import CIMRepository, L
from lazycim.viz import draw
from lazycim.viz.scene import Polyline

from ..fixtures.corpora import CorpusUnavailable, svedala_files, svedala_profile_files

pytestmark = [pytest.mark.integration, pytest.mark.slow]

CIM = "http://iec.ch/TC57/CIM100#"
NC = "https://cim4.eu/ns/nc#"
CU = "https://cim.ucaiug.io/ns#"


@pytest.fixture(scope="module")
def svedala() -> CIMRepository:
    pytest.importorskip("kgraphpy", reason="needs the 'kgraphpy' extra")
    from lazycim import KGraphPyBackend

    try:
        files: list[Path] = svedala_files()
        profiles: list[Path] = svedala_profile_files()
    except CorpusUnavailable as error:
        pytest.skip(f"Svedala corpus unavailable: {error}")

    backend = KGraphPyBackend(
        "svedala",
        files=[str(path) for path in files],
        ontology=[str(path) for path in profiles],
    )
    return CIMRepository(backend, default_namespace=CIM)


@pytest.fixture(scope="module")
def topology(svedala):
    return draw(svedala, style="ieee_2col")


def test_the_grid_is_drawn_at_bus_level(topology):
    assert topology.graph.level == "bus"
    assert len(topology.graph.nodes) > 50


def test_every_line_is_drawn_once(svedala, topology):
    lines = {line.mRID for line in svedala.query(L.ACLineSegments).all()}
    drawn = Counter(
        p.id
        for p in topology.scene.of_kind("branch")
        if isinstance(p, Polyline) and p.id in lines
    )

    # A line between two buses is one branch; one inside a bus is not drawn.
    assert set(drawn) <= lines
    assert len(drawn) > 80
    assert set(drawn.values()) == {1}


def test_equipment_keeps_its_own_class(topology):
    classes = {a.class_name for a in topology.graph.attachments.values()}

    assert "ConformLoad" in classes
    assert "SynchronousMachine" in classes


def test_the_solved_case_colours_the_buses(svedala):
    figure = draw(svedala, attachments=False).values("voltage")

    assert len(figure.scene.of_kind("colorbar")) == 1
    assert figure.scene.meta["values"]


def test_a_single_line_diagram_has_a_bar_per_bus(svedala):
    figure = draw(svedala, kind="sld", attachments=False, style="screen")

    assert len(figure.scene.of_kind("bar")) == len(figure.graph.nodes)


def test_assessed_elements_are_highlighted_on_their_equipment(svedala):
    assessed = svedala.query(L.AssessedElements, namespace=NC)
    equipment = {
        element.ConductingEquipment.mRID
        for element in assessed.all()
        if element.ConductingEquipment is not None
    }

    figure = draw(svedala, style="ieee_2col").highlight(sorted(equipment))
    halos = {p.id for p in figure.scene.of_kind("highlight")}

    assert halos
    assert halos <= equipment


def test_contingencies_are_marked_on_the_equipment_they_take_out(svedala):
    elements = svedala.query(L.ContingencyEquipments, namespace=CU).all()
    equipment = sorted(
        {e.Equipment.mRID for e in elements if getattr(e.Equipment, "mRID", None)}
    )

    figure = draw(svedala, style="ieee_2col").mark(*equipment, kind="outage")

    marks = figure.scene.of_kind("mark")
    assert marks
    assert {m.symbol for m in marks} == {"outage"}


def test_remedial_actions_are_called_out_at_their_switch(svedala):
    actions = svedala.query(L.TopologyActions, namespace=NC).all()
    switches = {a.Switch.mRID: a.name for a in actions if a.Switch is not None}

    figure = draw(svedala, level="node", switches=True, style="screen")
    shown = [s for s in sorted(switches) if s in figure.graph.branches][:3]
    for switch in shown:
        figure.callout(switches[switch], switch)

    # A note with no room on the page is left out, and says so.
    drawn = figure.scene.of_kind("callout")
    dropped = [
        d for d in figure.scene.meta["dropped_labels"] if d.startswith("callout:")
    ]
    assert shown
    assert drawn
    assert len(drawn) + len(dropped) == len(shown)
