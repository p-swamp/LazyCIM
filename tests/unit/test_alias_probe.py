"""An alias is found by asking about the ontology's names, never by listing the data's.

A store that binds the data's namespace under the prefix the ontology uses
(``eu`` for both, so one of them becomes ``eu1``) is asked, in one query,
whether the names only that ontology namespace declares are stated under the
data's IRI. Every lookup in that query fixes a predicate, a type or an object,
so its cost follows the size of the vocabulary, not of the store.
"""

import warnings

import pytest
from rdflib import Graph, Literal, URIRef

from lazycim import CIMRepository, NamespaceAliasWarning

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import RDF_TYPE, add_property
from .test_no_full_scan import ScanCountingGraph

ONTOLOGY = "http://onto.example/a#"
OTHER_ONTOLOGY = "http://onto.example/b#"
DATA = "http://data.example/a/1#"


def evidence_graph(declared_in, stated, *, bind_data_as="a1", graph=None):
    """Ontologies declaring ``Thing.<name>``; data stating some names under DATA.

    The ontology namespace is bound as ``a`` and the data's as `bind_data_as`,
    the way a store binds two files that both declare ``a``.
    """
    graph = graph if graph is not None else Graph()
    for namespace, names in declared_in.items():
        for name in names:
            add_property(graph, f"{namespace}Thing.{name}", f"{namespace}Thing")
    graph.add((URIRef("http://x/1"), URIRef(RDF_TYPE), URIRef(f"{DATA}Thing")))
    for name in stated:
        graph.add((URIRef("http://x/1"), URIRef(f"{DATA}Thing.{name}"), Literal(name)))
    graph.bind("a", ONTOLOGY)
    graph.bind("b", OTHER_ONTOLOGY)
    if bind_data_as:
        graph.bind(bind_data_as, DATA)
    return graph


def repository(graph, **options):
    return CIMRepository(RecordingRDFStore(graph), **options)


def aliases_of(repo):
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NamespaceAliasWarning)
        return repo.namespaces.aliases


def test_an_alias_is_found_by_one_query_that_scans_nothing():
    graph = evidence_graph(
        {ONTOLOGY: ["a", "b", "c", "d"]}, ["a", "b", "c"], graph=ScanCountingGraph()
    )
    repo = repository(graph)
    graph.full_scans = 0

    [alias] = aliases_of(repo)

    assert (alias.data_uri, alias.canonical_uri) == (DATA, ONTOLOGY)
    assert repo.stats.by_kind["catalog"] == 1
    assert graph.full_scans == 0


def test_the_evidence_is_the_names_found_out_of_those_asked_about():
    # Thing.a..d and the class Thing are the ontology's own names; the data
    # states three properties and the class.
    repo = repository(evidence_graph({ONTOLOGY: ["a", "b", "c", "d"]}, ["a", "b", "c"]))

    [alias] = aliases_of(repo)

    assert (alias.matched, alias.total) == (4, 5)
    assert alias.same_prefix is True


def test_three_names_are_enough_and_two_are_not():
    three = repository(evidence_graph({ONTOLOGY: ["a", "b", "c"]}, ["a", "b"]))
    two = repository(evidence_graph({ONTOLOGY: ["a", "b", "c"]}, ["a"]))

    assert len(aliases_of(three)) == 1  # Thing.a, Thing.b and Thing
    assert aliases_of(two) == ()


def test_names_the_data_states_that_no_ontology_declares_do_not_count_against_it():
    repo = repository(
        evidence_graph({ONTOLOGY: ["a", "b", "c"]}, ["a", "b", "c", "x", "y", "z"])
    )

    assert len(aliases_of(repo)) == 1


def test_a_name_two_ontology_namespaces_declare_is_no_evidence():
    # Thing and Thing.a..c are declared by both: nothing is the first one's own.
    repo = repository(
        evidence_graph(
            {ONTOLOGY: ["a", "b", "c"], OTHER_ONTOLOGY: ["a", "b", "c"]},
            ["a", "b", "c"],
        )
    )

    assert aliases_of(repo) == ()


def test_a_data_namespace_bound_under_no_prefix_of_its_own_is_not_probed():
    repo = repository(
        evidence_graph({ONTOLOGY: ["a", "b", "c"]}, ["a", "b", "c"], bind_data_as=None)
    )

    assert aliases_of(repo) == ()
    assert "catalog" not in repo.stats.by_kind


def test_a_data_namespace_under_an_unrelated_prefix_is_not_probed():
    repo = repository(
        evidence_graph({ONTOLOGY: ["a", "b", "c"]}, ["a", "b", "c"], bind_data_as="zz")
    )

    assert aliases_of(repo) == ()
    assert "catalog" not in repo.stats.by_kind


def test_a_namespace_the_ontology_declares_names_in_is_never_an_alias():
    # DATA declares a name of its own, so it is an ontology namespace: two of
    # those (CIM100 and the CIM18 one) are never merged.
    repo = repository(
        evidence_graph({ONTOLOGY: ["a", "b", "c"], DATA: ["x"]}, ["a", "b", "c"])
    )

    assert aliases_of(repo) == ()


@pytest.mark.parametrize("policy", ["off"])
def test_no_policy_but_apply_probes_anything(policy):
    repo = repository(
        evidence_graph({ONTOLOGY: ["a", "b", "c"]}, ["a", "b", "c"]),
        namespace_aliases=policy,
    )

    assert aliases_of(repo) == ()
    assert "catalog" not in repo.stats.by_kind
