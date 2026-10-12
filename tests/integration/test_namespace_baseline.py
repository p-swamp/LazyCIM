"""What LazyCIM does on real, multi-namespace corpora, before namespaces are fixed.

The synthetic pins live in ``tests/unit/test_namespace_baseline.py``. These run
the same questions against Nordic44 (``cim:`` plus the European extension) and
Svedala (CGMES 3.0 beside the Network Codes in ``nc:`` and ``cu:``).

What works today is pinned green, so a later change cannot lose it. What does
not is a strict xfail naming the change that fixes it, so that change cannot
land without flipping its test.
"""

from __future__ import annotations

from contextlib import contextmanager

import pytest
from rdflib import Literal, URIRef

from lazycim import L

CIM = "http://iec.ch/TC57/CIM100#"
NC = "https://cim4.eu/ns/nc#"
CU = "https://cim.ucaiug.io/ns#"

pytestmark = pytest.mark.integration


@contextmanager
def restored(graph, subject: str):
    """Put every triple of ``subject`` back as it was, however the test ends.

    The corpus graphs are session-scoped, so an edit that is not undone leaks
    into every test after it.
    """
    node = URIRef(subject)
    before = set(graph.triples((node, None, None)))
    try:
        yield
    finally:
        for triple in set(graph.triples((node, None, None))) - before:
            graph.remove(triple)
        for triple in before:
            graph.add(triple)


# ======================================================
# Svedala, on both backends
# ======================================================


def test_svedala_grid_classes_are_found_in_the_default_namespace(svedala_repository):
    assert svedala_repository.query(L.ACLineSegments).count() == 97


def test_svedala_network_code_classes_are_found_in_their_own_namespaces(
    svedala_repository,
):
    repo = svedala_repository

    assert repo.query(L.OrdinaryContingencys, namespace=NC).count() == 89
    assert repo.query(L.ContingencyEquipments, namespace=CU).count() == 95


def test_svedala_network_code_objects_are_typed_in_their_own_namespace(
    svedala_repository,
):
    element = svedala_repository.query(L.ContingencyEquipments, namespace=CU).first()
    contingency = svedala_repository.query(L.OrdinaryContingencys, namespace=NC).first()

    assert element._rdf_type == f"{CU}ContingencyEquipment"
    assert contingency._rdf_type == f"{NC}OrdinaryContingency"


def test_svedala_grid_objects_are_typed_in_the_default_namespace(svedala_repository):
    line = svedala_repository.query(L.ACLineSegments).first()

    assert line._rdf_type == f"{CIM}ACLineSegment"


def test_editing_a_svedala_network_code_name_writes_the_cu_predicate(
    svedala_repository,
):
    repo = svedala_repository
    element = repo.query(L.ContingencyEquipments, namespace=CU).first()
    graph = repo.db.graph
    name = URIRef(f"{CU}IdentifiedObject.name")

    with restored(graph, element.uri):
        element.name = "RENAMED FOR TEST"
        repo.commit()

        assert set(graph.objects(URIRef(element.uri), name)) == {
            Literal("RENAMED FOR TEST")
        }
        assert not list(
            graph.triples(
                (URIRef(element.uri), URIRef(f"{CIM}IdentifiedObject.name"), None)
            )
        )


def test_a_svedala_grid_object_is_still_found_by_its_mrid(svedala_repository):
    line = svedala_repository.query(L.ACLineSegments).first()
    fresh = type(svedala_repository)(svedala_repository.db, default_namespace=CIM)

    assert fresh.from_mRID(line.mRID).uri == line.uri


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR D: the mRID lookup covers the default namespace only, "
    "and a Network Code object states its mRID in cu:",
)
def test_a_svedala_network_code_object_is_found_by_its_mrid(svedala_repository):
    contingency = svedala_repository.query(L.OrdinaryContingencys, namespace=NC).first()
    mrid, uri = contingency.mRID, contingency.uri
    fresh = type(svedala_repository)(svedala_repository.db, default_namespace=CIM)

    assert fresh.from_mRID(mrid).uri == uri


# ======================================================
# Nordic44
# ======================================================


def test_nordic44_equipment_is_counted_by_its_exact_type(nordic44_repository):
    """Nordic44 states 126 resources as plain ``cim:Equipment``; they are found."""
    repo, _ = nordic44_repository

    assert repo.query(L.Equipments).count() > 0


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR E: a query matches the exact rdf:type, so an abstract "
    "class such as ConductingEquipment has no instances",
)
def test_nordic44_conducting_equipment_counts_its_subclasses(nordic44_repository):
    repo, _ = nordic44_repository

    assert repo.query(L.ConductingEquipments).count() > 0


@pytest.mark.xfail(
    strict=True,
    reason="fixed in PR B: an edit writes a typed literal where the file had a "
    "plain one, so the store ends up holding it with a different term",
)
def test_editing_a_nordic44_resistance_leaves_one_plain_literal(nordic44_repository):
    repo, store = nordic44_repository
    line = repo.query(L.ACLineSegments).first()
    predicate = URIRef(repo._ontology.ontology_schema("ACLineSegment", CIM)["r"][1])
    graph = store.graph

    with restored(graph, line.uri):
        line.r = 0.0123
        repo.commit()

        values = list(graph.objects(URIRef(line.uri), predicate))
        assert len(values) == 1
        assert isinstance(values[0], Literal)
        assert values[0].datatype is None
