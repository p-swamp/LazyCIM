"""The query compiler binds the predicates and types of every namespace.

The goldens in ``test_query_plans.py`` and ``test_namespace_baseline.py`` pin
the text; these pin what the queries find on a model that mixes namespaces,
and the one case that still matches by suffix: a store that names none.
"""

from __future__ import annotations

import pytest

from lazycim import CIMRepository, F, L

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import RDF_TYPE, graph_from_triples
from ..fixtures.namespaces import (
    ACDC_TERMINAL,
    BOUNDARY_POINT,
    CIM,
    LINE,
    LINE_2,
    TERMINAL,
    bound_multi_namespace_graph,
    multi_namespace_graph,
)

# The synthetic graph states ``eu:`` under a second IRI, as Nordic44 does, so the
# first look at the namespaces says so once (by design, never silently). These
# tests are about something else; test_namespace_aliases.py is about the alias.
pytestmark = pytest.mark.filterwarnings(
    "ignore::lazycim.namespaces.NamespaceAliasWarning"
)


@pytest.fixture
def mixed():
    store = RecordingRDFStore(multi_namespace_graph())
    return CIMRepository(store, default_namespace=CIM), store


def uris(found) -> set[str]:
    return {obj.uri for obj in found}


# ======================================================
# Collections and paths across namespaces
# ======================================================


def test_a_collection_in_another_namespace_is_found_from_a_cim_root(mixed):
    repo, _ = mixed

    found = repo.query(L.ConnectivityNodes).BoundaryPoints.all()

    assert uris(found) == {BOUNDARY_POINT}


def test_a_hop_from_a_line_takes_terminals_and_not_their_parent_class(mixed):
    repo, _ = mixed

    found = repo.query(L.ACLineSegments).Terminals.all()

    assert uris(found) == {TERMINAL}
    assert ACDC_TERMINAL not in uris(found)


def test_a_filter_through_two_hops_binds_the_link_of_each(mixed):
    repo, _ = mixed

    found = (
        repo.query(L.ACLineSegments)
        .where(F.Terminals.ConductingEquipment.name == "Line 1")
        .all()
    )

    assert uris(found) == {LINE}


def test_a_filter_on_a_field_in_another_namespace_finds_what_states_it():
    # Line 2 states it under the data's own IRI for eu:, known once bound.
    repo = CIMRepository(
        RecordingRDFStore(bound_multi_namespace_graph()), default_namespace=CIM
    )

    assert uris(repo.query(L.ACLineSegments).where(F.shortName == "L1").all()) == {LINE}
    assert uris(repo.query(L.ACLineSegments).where(F.shortName == "L2").all()) == {
        LINE_2
    }


def test_a_property_the_data_never_states_matches_nothing(mixed):
    repo, _ = mixed

    assert repo.query(L.ACLineSegments).where(F.length > 1).count() == 0
    assert repo.query(L.ACLineSegments).where(F.nosuch == "x").count() == 0
    assert repo.query(L.ACLineSegments).where(F.nosuch.name == "x").count() == 0


def test_a_hop_the_data_never_states_matches_nothing(mixed):
    repo, _ = mixed

    assert repo.query(L.ConnectivityNodes).Switchs.count() == 0


def test_a_property_is_narrowed_to_the_predicates_its_class_states(mixed):
    repo, _ = mixed

    line = repo.query(L.ACLineSegments).where(F.name == "Line 1")._compile_plan()
    terminal = repo.query(L.Terminals).where(F.name == "T1")._compile_plan()

    assert f"{CIM}Terminal.name" not in line.patterns
    assert f"{CIM}Terminal.name" in terminal.patterns


def test_a_property_no_class_state_is_tried_in_every_predicate_of_that_name(mixed):
    """``Switch`` has no instances, so nothing narrows ``name`` on it."""
    repo, _ = mixed

    plan = repo.query(L.Switchs).where(F.name == "x")._compile_plan()

    assert f"{CIM}Terminal.name" in plan.patterns
    assert f"{CIM}IdentifiedObject.name" in plan.patterns


def test_the_catalog_costs_one_query_for_a_compilation_that_binds_many_names(mixed):
    repo, _ = mixed
    query = repo.query(L.ACLineSegments).where(
        (F.name == "x") & (F.shortName == "y") & (F.Terminals.name == "z")
    )

    with repo.measure() as work:
        query._compile_plan()

    assert work.by_kind.get("catalog") == 1


# ======================================================
# A store that names no namespace
# ======================================================


@pytest.fixture
def bare():
    """No RDFS and no default namespace: nothing says what namespace a name is in."""
    ns = "http://bare/ns#"
    graph = graph_from_triples(
        [
            ("http://x/cn", RDF_TYPE, f"{ns}ConnectivityNode"),
            ("http://x/t", RDF_TYPE, f"{ns}Terminal"),
            ("http://x/t", f"{ns}Terminal.ConnectivityNode", "http://x/cn"),
            ("http://x/a", RDF_TYPE, f"{ns}ACDCTerminal"),
            ("http://x/a", f"{ns}ACDCTerminal.ConnectivityNode", "http://x/cn"),
            ("http://x/cn", f"{ns}IdentifiedObject.name", "N"),
        ]
    )
    return CIMRepository(RecordingRDFStore(graph))


def test_a_bare_store_matches_a_class_by_its_anchored_name(bare):
    found = bare.query(L.ConnectivityNodes).Terminals.all()

    assert uris(found) == {"http://x/t"}


def test_a_bare_store_matches_a_property_by_its_anchored_name(bare):
    assert bare.query(L.ConnectivityNodes).where(F.name == "N").count() == 1


def test_a_bare_store_pays_for_namespace_discovery_once(bare):
    with bare.measure() as work:
        bare.query(L.ConnectivityNodes).Terminals.count()
        bare.query(L.ConnectivityNodes).where(F.name == "N").count()

    assert work.by_kind.get("ontology") == 1
    assert "catalog" not in work.by_kind


def test_a_bare_store_with_an_explicit_query_namespace_is_not_a_legacy_store(bare):
    plan = bare.query(L.ConnectivityNodes, namespace="http://bare/ns#").Terminals

    assert "STRENDS" not in plan._compile_plan().patterns


def test_an_explicit_mode_store_without_a_namespace_matches_by_suffix():
    graph = multi_namespace_graph()
    repo = CIMRepository(RecordingRDFStore(graph), namespace_mode="explicit")

    plan = repo.query(L.ConnectivityNodes).Terminals._compile_plan()

    assert '"#Terminal"' in plan.patterns
    assert '"/Terminal"' in plan.patterns
    assert '"#Terminal."' in plan.patterns
    assert repo.query(L.ConnectivityNodes).count() == 1


def test_a_term_that_ends_a_class_name_does_not_match_it(bare):
    """``Terminal`` is not the end of ``ACDCTerminal`` at a separator."""
    plan = bare.query(L.ConnectivityNodes).Terminals._compile_plan()

    assert '"Terminal")' not in plan.patterns
    assert '"#Terminal")' in plan.patterns


def test_the_compiler_leaves_eu_unqualified_names_alone(mixed):
    repo, _ = mixed

    found = repo.query(L.BoundaryPoints).where(F.fromEndName == "North").all()

    assert uris(found) == {BOUNDARY_POINT}
