"""Unit tests for inheritance-chain discovery and its caching."""

import pytest
from rdflib import Graph, URIRef

from lazycim import CIMRepository
from lazycim.constants import RDF_TYPE, RDFS_SUBCLASS_OF

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import (
    ACLINESEGMENT_CHAIN,
    CIM,
    add_subclass_chain,
    graph_from_triples,
)


@pytest.fixture
def deep_hierarchy() -> tuple[CIMRepository, RecordingRDFStore]:
    """A six-deep CIM hierarchy with one instance."""
    graph = graph_from_triples(
        [
            ("http://grid/line-1", RDF_TYPE, f"{CIM}ACLineSegment"),
            ("http://grid/line-1", f"{CIM}IdentifiedObject.mRID", "LINE-1"),
        ]
    )
    add_subclass_chain(graph, ACLINESEGMENT_CHAIN)
    store = RecordingRDFStore(graph)
    return CIMRepository(store), store


# ======================================================
# Correctness
# ======================================================


def test_the_chain_runs_from_the_leaf_to_the_root(deep_hierarchy):
    repo, _ = deep_hierarchy

    chain = repo._ontology.chain(f"{CIM}ACLineSegment")

    assert chain == ACLINESEGMENT_CHAIN


def test_a_class_with_no_parent_is_its_own_chain(deep_hierarchy):
    repo, _ = deep_hierarchy

    assert repo._ontology.chain(f"{CIM}Unknown") == [f"{CIM}Unknown"]


def test_multiple_inheritance_includes_every_ancestor():
    graph = Graph()
    subclass_of = URIRef(RDFS_SUBCLASS_OF)
    graph.add((URIRef(f"{CIM}Hybrid"), subclass_of, URIRef(f"{CIM}Left")))
    graph.add((URIRef(f"{CIM}Hybrid"), subclass_of, URIRef(f"{CIM}Right")))
    graph.add((URIRef(f"{CIM}Left"), subclass_of, URIRef(f"{CIM}Root")))
    graph.add((URIRef(f"{CIM}Right"), subclass_of, URIRef(f"{CIM}Root")))
    repo = CIMRepository(RecordingRDFStore(graph))

    chain = repo._ontology.chain(f"{CIM}Hybrid")

    assert chain[0] == f"{CIM}Hybrid"
    assert set(chain) == {
        f"{CIM}Hybrid",
        f"{CIM}Left",
        f"{CIM}Right",
        f"{CIM}Root",
    }
    # A shared ancestor must appear once, not once per path.
    assert chain.count(f"{CIM}Root") == 1


def test_a_cyclic_hierarchy_terminates():
    """A cycle in rdfs:subClassOf must not recurse forever.

    The guard has to track every class already seen, not just the ones on the
    current branch: with `A -> B -> A`, the recursive call for B starts from a
    fresh chain and never sees that A is already being resolved.
    """
    graph = Graph()
    subclass_of = URIRef(RDFS_SUBCLASS_OF)
    graph.add((URIRef(f"{CIM}A"), subclass_of, URIRef(f"{CIM}B")))
    graph.add((URIRef(f"{CIM}B"), subclass_of, URIRef(f"{CIM}A")))
    repo = CIMRepository(RecordingRDFStore(graph))

    chain = repo._ontology.chain(f"{CIM}A")

    assert chain == [f"{CIM}A", f"{CIM}B"]


def test_a_cycle_is_not_cached_as_the_truncated_chain():
    """Resolving A cuts B's chain short at A; B on its own must still see A."""
    graph = Graph()
    subclass_of = URIRef(RDFS_SUBCLASS_OF)
    graph.add((URIRef(f"{CIM}A"), subclass_of, URIRef(f"{CIM}B")))
    graph.add((URIRef(f"{CIM}B"), subclass_of, URIRef(f"{CIM}A")))
    repo = CIMRepository(RecordingRDFStore(graph))
    repo._ontology.chain(f"{CIM}A")

    assert repo._ontology.chain(f"{CIM}B") == [f"{CIM}B", f"{CIM}A"]


def test_a_self_referential_class_terminates():
    graph = Graph()
    graph.add((URIRef(f"{CIM}A"), URIRef(RDFS_SUBCLASS_OF), URIRef(f"{CIM}A")))
    repo = CIMRepository(RecordingRDFStore(graph))

    assert repo._ontology.chain(f"{CIM}A") == [f"{CIM}A"]


# ======================================================
# Caching
# ======================================================


def test_the_chain_is_cached(deep_hierarchy):
    repo, store = deep_hierarchy
    first = repo._ontology.chain(f"{CIM}ACLineSegment")

    store.reset_counts()
    second = repo._ontology.chain(f"{CIM}ACLineSegment")

    assert second == first
    assert store.query_count == 0


def test_resolving_a_chain_costs_one_query_per_class(deep_hierarchy):
    """Each class is asked for its parents exactly once, however deep it sits."""
    repo, store = deep_hierarchy
    # The top of the chain has no parent, so it asks whether it is the alias of
    # another class, which needs the namespaces: read once per repository, and
    # not part of what each class costs.
    repo.namespaces
    store.reset_counts()

    repo._ontology.chain(f"{CIM}ACLineSegment")

    assert store.query_count == len(ACLINESEGMENT_CHAIN)


def test_ancestors_are_cached_too(deep_hierarchy):
    """Resolving a leaf resolves its ancestors, so those are free afterwards."""
    repo, store = deep_hierarchy
    repo._ontology.chain(f"{CIM}ACLineSegment")

    store.reset_counts()
    chain = repo._ontology.chain(f"{CIM}Equipment")

    assert chain[0] == f"{CIM}Equipment"
    assert store.query_count == 0


def test_a_chain_that_reaches_a_cached_ancestor_is_cached(deep_hierarchy):
    repo, store = deep_hierarchy
    repo._ontology.chain(f"{CIM}Equipment")
    repo._ontology.chain(f"{CIM}ACLineSegment")

    store.reset_counts()
    repo._ontology.chain(f"{CIM}ACLineSegment")

    assert store.query_count == 0


def test_a_diamond_hierarchy_is_cached():
    """Reaching a shared ancestor twice is not a cycle, so the chain is complete."""
    graph = Graph()
    subclass_of = URIRef(RDFS_SUBCLASS_OF)
    graph.add((URIRef(f"{CIM}Hybrid"), subclass_of, URIRef(f"{CIM}Left")))
    graph.add((URIRef(f"{CIM}Hybrid"), subclass_of, URIRef(f"{CIM}Right")))
    graph.add((URIRef(f"{CIM}Left"), subclass_of, URIRef(f"{CIM}Root")))
    graph.add((URIRef(f"{CIM}Right"), subclass_of, URIRef(f"{CIM}Root")))
    store = RecordingRDFStore(graph)
    repo = CIMRepository(store)
    repo._ontology.chain(f"{CIM}Hybrid")

    store.reset_counts()
    repo._ontology.chain(f"{CIM}Hybrid")

    assert store.query_count == 0


def test_hierarchy_queries_are_reported_as_ontology_work(deep_hierarchy):
    repo, _ = deep_hierarchy

    with repo.measure() as work:
        repo._ontology.chain(f"{CIM}ACLineSegment")

    # One per class, and the one-off read of the store's namespaces that the
    # top of the chain needs to tell it is no alias of another class.
    assert work.by_kind == {"ontology": len(ACLINESEGMENT_CHAIN) + 1}


def test_the_cache_returns_an_isolated_list(deep_hierarchy):
    """Callers must not be able to corrupt the cache by mutating a result."""
    repo, _ = deep_hierarchy

    first = repo._ontology.chain(f"{CIM}ACLineSegment")
    first.append("http://grid/injected")

    assert "http://grid/injected" not in repo._ontology.chain(f"{CIM}ACLineSegment")


def test_schema_discovery_stops_re_resolving_the_chain(deep_hierarchy):
    """Loading a second object of a known class must not re-walk the hierarchy."""
    repo, store = deep_hierarchy
    repo.from_uri("http://grid/line-1")

    store.reset_counts()
    repo._ontology.schema(f"{CIM}ACLineSegment")

    assert store.query_count == 0


# ======================================================
# Picking a resource's type
# ======================================================


@pytest.mark.parametrize(
    "candidates",
    [
        [f"{CIM}Conductor", f"{CIM}ACLineSegment"],
        [f"{CIM}ACLineSegment", f"{CIM}Conductor"],
        [f"{CIM}Equipment", f"{CIM}Conductor", f"{CIM}ACLineSegment"],
    ],
    ids=["ancestor-first", "leaf-first", "three-levels"],
)
def test_the_most_specific_type_is_the_descendant(deep_hierarchy, candidates):
    """Reasoners also assert every ancestor type, in no promised order."""
    repo, _ = deep_hierarchy

    assert repo._ontology.most_specific_type(candidates) == f"{CIM}ACLineSegment"


def test_a_single_type_is_taken_without_querying(deep_hierarchy):
    repo, _ = deep_hierarchy

    with repo.measure() as work:
        assert (
            repo._ontology.most_specific_type([f"{CIM}Conductor"]) == f"{CIM}Conductor"
        )

    assert work.queries == 0


@pytest.mark.parametrize(
    "generic",
    [
        "http://www.w3.org/2002/07/owl#Thing",
        "http://www.w3.org/2000/01/rdf-schema#Resource",
        "http://example.org/vocab/Thing",
        "http://example.org/vocab/Resource",
    ],
)
def test_generic_root_types_lose_to_a_cim_type(deep_hierarchy, generic):
    repo, _ = deep_hierarchy

    assert (
        repo._ontology.resolve_rdf_type([generic, f"{CIM}Conductor"])
        == f"{CIM}Conductor"
    )
    assert repo._ontology.resolve_rdf_type([generic]) == generic


def test_a_resource_without_types_has_none(deep_hierarchy):
    repo, _ = deep_hierarchy

    assert repo._ontology.resolve_rdf_type([]) is None
