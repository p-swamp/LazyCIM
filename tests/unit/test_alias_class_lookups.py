"""A class or predicate in an aliased data namespace is looked up as the ontology's.

Nordic44's RDFS declares ``eu:`` in ``CIM100-European#`` and its data states it
under ``CIM100-EuropeanExtension/1/0#``. Once the two are known to be one
namespace, an object typed ``EU_DATA#OperationalLimitType`` has the fields of
``EU#OperationalLimitType``, its place in the hierarchy, and a predicate stated
under ``EU_DATA`` has the range the ontology declares for its ``EU`` twin.
"""

from __future__ import annotations

import pytest
from rdflib import Literal, URIRef

from lazycim import CIMRepository, L
from lazycim._ontology import Ontology

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import RDF_TYPE, add_property, graph_from_triples
from ..fixtures.namespaces import (
    CIM,
    EU,
    EU_DATA,
    LIMIT_TYPE,
    LINE,
    bound_multi_namespace_graph,
)

pytestmark = pytest.mark.filterwarnings(
    "ignore::lazycim.namespaces.AmbiguousNameWarning",
    "ignore::lazycim.namespaces.NamespaceAliasWarning",
)

DATA_CLASS = f"{EU_DATA}OperationalLimitType"
CLASS = f"{EU}OperationalLimitType"


def make(graph=None, **options):
    store = RecordingRDFStore(
        graph if graph is not None else bound_multi_namespace_graph()
    )
    options.setdefault("default_namespace", CIM)
    return CIMRepository(store, **options), store


# ======================================================
# The hierarchy and the schema of a class in the data's namespace
# ======================================================


def test_a_class_in_the_data_namespace_has_the_hierarchy_of_the_ontologys():
    repo, _ = make()

    chain = repo._ontology.chain(DATA_CLASS)

    assert chain[0] == DATA_CLASS
    assert chain[1] == CLASS
    assert f"{CIM}IdentifiedObject" in chain


def test_without_the_alias_the_data_namespace_class_stands_alone():
    repo, _ = make(namespace_aliases="off")

    assert repo._ontology.chain(DATA_CLASS) == [DATA_CLASS]


def test_an_object_typed_in_the_data_namespace_has_the_ontologys_fields():
    repo, _ = make()

    schema = repo._ontology.ontology_schema_for(DATA_CLASS)

    assert {"kind", "direction", "acceptableDuration", "name"} <= set(schema)
    assert schema["direction"][1] == f"{EU}OperationalLimitType.direction"


def test_such_an_object_reads_its_fields_stated_under_the_data_namespace():
    repo, _ = make()

    limit = repo.from_uri(LIMIT_TYPE)

    assert limit._rdf_type == DATA_CLASS
    assert limit.direction == "high"
    assert limit.acceptableDuration == "5"
    assert limit.kind.uri == f"{EU_DATA}LimitKind.highVoltage"


def test_its_fields_are_the_ontologys_and_not_discovered_from_the_data():
    repo, _ = make()

    limit = repo.from_uri(LIMIT_TYPE)

    assert {"kind", "direction", "acceptableDuration", "name"} <= set(
        type(limit)._ontology_fields
    )


def test_editing_such_an_object_keeps_the_stored_predicate():
    repo, store = make()
    limit = repo.from_uri(LIMIT_TYPE)

    limit.direction = "low"
    repo.commit()

    stated = set(
        store.graph.objects(
            URIRef(LIMIT_TYPE), URIRef(f"{EU_DATA}OperationalLimitType.direction")
        )
    )
    assert stated == {Literal("low")}
    assert not list(
        store.graph.objects(
            URIRef(LIMIT_TYPE), URIRef(f"{EU}OperationalLimitType.direction")
        )
    )


# ======================================================
# The range of a predicate stated in the data's namespace
# ======================================================


def test_the_range_of_a_data_namespace_predicate_is_its_ontology_twins():
    repo, _ = make()

    assert (
        repo._ontology.range_of(f"{EU_DATA}OperationalLimitType.kind")
        == f"{EU}LimitKind"
    )


def test_the_range_of_an_undeclared_predicate_is_still_none():
    repo, _ = make()

    assert repo._ontology.range_of(f"{EU_DATA}OperationalLimitType.nothing") is None
    assert repo._ontology.range_of("http://elsewhere/ns#thing") is None


def test_without_the_alias_a_data_namespace_predicate_has_no_range():
    repo, _ = make(namespace_aliases="off")

    assert repo._ontology.range_of(f"{EU_DATA}OperationalLimitType.kind") is None


def test_the_range_a_class_read_declares_serves_its_aliased_predicates():
    repo, _ = make()
    repo._ontology.ontology_schema_for(CLASS)
    repo.namespaces.aliases

    assert repo._ontology.declared_range(f"{EU_DATA}OperationalLimitType.kind") == (
        f"{EU}LimitKind"
    )
    assert repo._ontology.is_attribute(f"{EU_DATA}OperationalLimitType.direction")


def test_nothing_is_looked_up_until_the_aliases_are_known():
    repo, store = make()
    repo._ontology.ontology_schema_for(CLASS)
    store.reset_counts()

    # No detection yet: the answer comes from what was read, with no query.
    assert not repo._ontology.is_attribute(f"{EU_DATA}OperationalLimitType.direction")
    assert repo._ontology.declared_range(f"{EU_DATA}OperationalLimitType.kind") is None
    assert store.query_count == 0


def test_a_link_stated_in_the_data_namespace_is_matched_by_its_range():
    graph = bound_multi_namespace_graph()
    # The ontology: a limit type points at the equipment it limits.
    add_property(
        graph,
        f"{EU}OperationalLimitType.Equipment",
        CLASS,
        f"{CIM}Equipment",
    )
    # The data states it under its own namespace.
    graph.add(
        (
            URIRef(LIMIT_TYPE),
            URIRef(f"{EU_DATA}OperationalLimitType.Equipment"),
            URIRef(LINE),
        )
    )
    repo, _ = make(graph)
    query = repo.query(L.ACLineSegments).OperationalLimitTypes

    plan = " ".join(query._compile_plan().patterns.split())

    assert f"<{EU_DATA}OperationalLimitType.Equipment>" in plan
    assert "direction" not in plan
    assert "kind" not in plan
    assert query.count() == 1


# ======================================================
# What it costs
# ======================================================


def test_a_class_of_the_ontologys_namespace_reads_no_aliases():
    repo, store = make()

    repo._ontology.chain(f"{CIM}IdentifiedObject")
    repo._ontology.chain(CLASS)

    assert not any("DISTINCT ?predicate" in query for query in store.queries)


# ======================================================
# The hook, on its own
# ======================================================


def test_a_class_without_declared_parents_asks_the_hook_for_its_canonical_form():
    seen = []

    def canonical(iri):
        seen.append(iri)
        return {"data:X": "onto:X"}.get(iri, iri)

    def query(text, **_kwargs):
        if "<onto:X>" in text:
            return [{"parent": "onto:Y"}]
        return []

    ontology = Ontology(query, canonical=canonical)

    assert ontology.chain("data:X") == ["data:X", "onto:X", "onto:Y"]
    assert ontology.chain("onto:Y") == ["onto:Y"]
    assert "onto:Y" in seen


def test_a_canonical_form_that_is_the_class_itself_adds_nothing():
    ontology = Ontology(lambda *a, **k: [], canonical=lambda iri: iri)

    assert ontology.chain("X") == ["X"]


def test_the_hook_is_not_asked_about_a_class_that_has_parents():
    seen = []
    ontology = Ontology(
        lambda text, **k: [{"parent": "P"}] if "<C>" in text else [],
        canonical=lambda iri: seen.append(iri) or iri,
    )

    ontology.chain("C")

    # Only the root (P) is asked about, never C.
    assert seen == ["P"]


def test_a_store_with_no_ontology_is_never_scanned_for_aliases():
    graph = graph_from_triples(
        [
            ("http://grid/x", RDF_TYPE, f"{CIM}Thing"),
            ("http://grid/x", f"{CIM}Thing.a", "1"),
        ]
    )
    repo, store = make(graph)

    repo.from_uri("http://grid/x")

    assert not any("DISTINCT ?predicate" in query for query in store.queries)


def test_without_looking_for_aliases_nothing_is_read_for_a_class_chain():
    repo, store = make(namespace_aliases="off")

    repo._ontology.chain(f"{CIM}IdentifiedObject")

    assert not any("UNION" in query for query in store.queries)


def test_a_data_namespace_named_by_the_user_is_still_an_alias():
    repo, _ = make(namespaces={"eud": EU_DATA})

    chain = repo._ontology.chain(DATA_CLASS)

    assert chain[:2] == [DATA_CLASS, CLASS]


def test_the_chain_of_a_class_with_no_parent_is_cached():
    queries = []

    def query(text, **_kwargs):
        queries.append(text)
        return []

    ontology = Ontology(query, canonical=lambda iri: iri)

    ontology.chain("X")
    ontology.chain("X")

    assert len(queries) == 1
