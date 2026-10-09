"""What LazyCIM does on real, multi-namespace corpora, before namespaces are fixed.

The synthetic pins live in ``tests/unit/test_namespace_baseline.py``. These run
the same questions against Nordic44 (``cim:`` plus the European extension) and
Svedala (CGMES 3.0 beside the Network Codes in ``nc:`` and ``cu:``).

What works today is pinned green, so a later change cannot lose it. What does
not is a strict xfail naming the change that fixes it, so that change cannot
land without flipping its test.
"""

from __future__ import annotations

import warnings
from contextlib import contextmanager

import pytest
from rdflib import RDF, Literal, URIRef

from lazycim import CIMRepository, F, L, NamespaceAliasWarning

from ..conftest import RecordingRDFStore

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


def test_nordic44_conducting_equipment_counts_its_subclasses(nordic44_repository):
    repo, _ = nordic44_repository

    assert repo.query(L.ConductingEquipments).count() > 0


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


# ======================================================
# Aliases: the namespace the data states beside the one the ontology declares
# ======================================================

EU = "http://iec.ch/TC57/CIM100-European#"
EU_DATA = "http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#"


KIND = f"{EU}OperationalLimitType.kind"
KIND_DATA = f"{EU_DATA}OperationalLimitType.kind"


def test_nordic44_states_the_european_extension_under_an_alias(nordic44_repository):
    repo, _ = nordic44_repository

    with pytest.warns(NamespaceAliasWarning, match="6 of 32 names match") as caught:
        [alias] = repo.namespaces.aliases

    assert (alias.data_uri, alias.canonical_uri) == (EU_DATA, EU)
    assert (alias.matched, alias.total) == (6, 32)
    assert alias.applied is True
    # The data file and the RDFS both bind eu, so the store numbered one apart.
    assert alias.same_prefix is True
    assert len(caught) == 1
    # The ontology's eu was numbered apart (eu1) by the store; once it is known
    # to be the data's eu, it takes the plain prefix the data's files use.
    assert repo.namespaces.prefixes["eu"] == EU
    assert "eu1" not in repo.namespaces.prefixes
    # The names are read in the one catalog query, whatever namespaces there are.
    assert repo.stats.by_kind["catalog"] == 1


def test_a_nordic44_filter_by_the_ontologys_name_matches_the_data(nordic44_repository):
    repo, _ = nordic44_repository
    with pytest.warns(NamespaceAliasWarning):
        repo.namespaces.aliases

    limits = repo.query(L.OperationalLimitTypes).where(
        F["eu:OperationalLimitType.kind"].has()
    )

    assert limits.count() == 13
    assert f"<{KIND_DATA}>" in limits._compile_plan().patterns


def test_without_the_alias_a_nordic44_filter_by_the_ontologys_name_finds_nothing(
    nordic44_graph,
):
    repo = CIMRepository(
        RecordingRDFStore(nordic44_graph),
        default_namespace=CIM,
        namespaces={"eu": EU},
        namespace_aliases="off",
    )

    limits = repo.query(L.OperationalLimitTypes).where(
        F["eu:OperationalLimitType.kind"].has()
    )

    assert limits.count() == 0


def test_editing_a_nordic44_limit_kind_keeps_the_predicate_the_data_states(
    nordic44_repository,
):
    repo, store = nordic44_repository
    with pytest.warns(NamespaceAliasWarning):
        repo.namespaces.aliases
    limit = (
        repo.query(L.OperationalLimitTypes)
        .where(F["eu:OperationalLimitType.kind"].has())
        .first()
    )
    low = f"{EU_DATA}LimitKind.lowVoltage"
    high = f"{EU_DATA}LimitKind.highVoltage"
    subject = URIRef(limit.uri)

    with restored(store.graph, limit.uri):
        limit["eu:OperationalLimitType.kind"] = low
        repo.commit()

        assert set(store.graph.objects(subject, URIRef(KIND_DATA))) == {URIRef(low)}
        assert not set(store.graph.objects(subject, URIRef(KIND)))
        assert URIRef(high) not in set(store.graph.objects(subject, URIRef(KIND_DATA)))


def test_svedala_has_no_alias(svedala_repository):
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        aliases = svedala_repository.namespaces.aliases

    # CIM100 and the CIM18 namespace declare the same names, and are never merged.
    assert aliases == ()
    assert not [w for w in caught if issubclass(w.category, NamespaceAliasWarning)]


# ======================================================
# Polymorphic queries and the data's alias namespace
# ======================================================


def test_nordic44_an_abstract_class_is_counted_through_its_subclasses(
    nordic44_repository,
):
    repo, _ = nordic44_repository

    through_subclasses = repo.query(L.ConductingEquipments).count()

    assert through_subclasses >= repo.query(L.ACLineSegments).count() > 0
    # What the exact type found before: nothing, the class is abstract.
    assert repo.query(L.ConductingEquipments, polymorphic=False).count() == 0
    # Equipment is stated as such, and is every conducting equipment too.
    assert repo.query(L.Equipments).count() >= through_subclasses


def test_nordic44_the_exact_type_still_counts_what_is_stated_as_it(
    nordic44_repository,
):
    repo, _ = nordic44_repository

    exact = repo.query(L.Equipments, polymorphic=False).count()

    assert 0 < exact < repo.query(L.Equipments).count()


def test_nordic44_limit_types_are_counted_once_whatever_namespace_types_them(
    nordic44_repository,
):
    """Nordic44 types them ``cim:``, states their kind in the data's ``eu:``."""
    repo, store = nordic44_repository
    typed = {
        subject
        for iri in (
            f"{CIM}OperationalLimitType",
            f"{EU}OperationalLimitType",
            f"{EU_DATA}OperationalLimitType",
        )
        for subject in store.graph.subjects(RDF.type, URIRef(iri))
    }

    with pytest.warns(NamespaceAliasWarning):
        found = repo.query(L.OperationalLimitTypes).count()

    assert found == len(typed)
    assert found >= 13


def test_nordic44_a_limit_type_has_the_fields_the_ontology_declares(
    nordic44_repository,
):
    repo, _ = nordic44_repository

    with pytest.warns(NamespaceAliasWarning):
        limit = repo.query(L.OperationalLimitTypes).first()

    assert {"kind", "direction", "acceptableDuration"} <= set(
        type(limit)._ontology_fields
    )
