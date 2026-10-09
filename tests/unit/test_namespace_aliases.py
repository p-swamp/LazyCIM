"""A data namespace that is the ontology's under another IRI is found, and treated as it.

Nordic44's RDFS declares the European extension in ``CIM100-European#`` while
its data states it in ``CIM100-EuropeanExtension/1/0#``, so no predicate of the
data ever matched the ontology's. Detection is evidence, never a guess: enough
distinct names (predicates, types, enumeration values), most of which resolve in
exactly one ontology namespace and in no other. It is reported by a warning,
never silent, and stored data is never rewritten.
"""

from __future__ import annotations

import warnings
from typing import ClassVar

import pytest
from rdflib import Graph, Literal, URIRef

from lazycim import CIMRepository, F, L, NamespaceAliasWarning, NamespaceWarning
from lazycim._namespaces import NamespaceRegistry

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import RDF_TYPE, add_property
from ..fixtures.namespaces import (
    CIM,
    EU,
    EU_DATA,
    LINE,
    LINE_2,
    bound_multi_namespace_graph,
    eu_only_short_name_graph,
    multi_namespace_graph,
)

EU_SHORT = f"{EU}IdentifiedObject.shortName"
DATA_SHORT = f"{EU_DATA}IdentifiedObject.shortName"


def make(graph=None, **options):
    store = RecordingRDFStore(
        graph if graph is not None else bound_multi_namespace_graph()
    )
    options.setdefault("default_namespace", CIM)
    return CIMRepository(store, **options), store


def stated(store, subject, predicate):
    return set(store.graph.objects(URIRef(subject), URIRef(predicate)))


def find_aliases(repo):
    """Look for the aliases, which warns once; what follows is then silent."""
    with pytest.warns(NamespaceAliasWarning):
        return repo.namespaces.aliases


def alias_warnings(caught):
    return [w for w in caught if issubclass(w.category, NamespaceAliasWarning)]


@pytest.fixture
def eu_only():
    """Only ``eu:`` declares ``shortName``: the data under ``EU_DATA`` is not a conflict."""
    return make(eu_only_short_name_graph())


# ======================================================
# Detection on the synthetic model
# ======================================================


def test_a_data_namespace_with_the_ontologys_names_is_its_alias():
    repo, _ = make()

    with pytest.warns(NamespaceAliasWarning):
        aliases = repo.namespaces.aliases

    assert len(aliases) == 1
    alias = aliases[0]
    assert (alias.data_uri, alias.canonical_uri) == (EU_DATA, EU)
    # shortName is declared in cim: too, so it counts for no one namespace.
    assert (alias.matched, alias.total) == (5, 6)
    assert alias.applied is True
    assert alias.same_prefix is False


def test_two_ontology_namespaces_are_never_aliased():
    """cim: and cu: share names, as CIM100 and the CIM18 namespace do."""
    repo, _ = make()

    with pytest.warns(NamespaceAliasWarning):
        pairs = {(a.data_uri, a.canonical_uri) for a in repo.namespaces.aliases}

    assert pairs == {(EU_DATA, EU)}


def test_the_alias_is_reported_once_naming_both_uris_and_the_evidence():
    repo, _ = make()

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        repo.namespaces.aliases
        repo.namespaces.aliases
        repr(repo.namespaces)
        repo.query(L.ACLineSegments).where(F.shortName == "L1").all()

    [warning] = alias_warnings(caught)
    message = str(warning.message)
    assert EU_DATA in message
    assert EU in message
    assert "5 of 6 names match" in message
    assert "same prefix: no" in message
    assert "treated as the same namespace" in message
    assert warning.category is NamespaceAliasWarning
    assert issubclass(NamespaceAliasWarning, NamespaceWarning)


def test_the_alias_warning_is_reported_where_the_user_looked():
    repo, _ = make()

    with pytest.warns(NamespaceAliasWarning) as caught:
        repo.namespaces.aliases

    assert caught[0].filename == __file__


def test_the_view_lists_the_alias():
    repo, _ = make()

    with pytest.warns(NamespaceAliasWarning):
        text = repr(repo.namespaces)

    assert f"alias: {EU_DATA} -> {EU}" in text


def test_the_view_costs_no_query_until_the_aliases_are_read():
    repo, _ = make()

    view = repo.namespaces
    assert "catalog" not in repo.stats.by_kind

    with pytest.warns(NamespaceAliasWarning):
        view.aliases
    assert repo.stats.by_kind["catalog"] == 1


def test_finding_aliases_costs_the_one_catalog_query():
    repo, _ = make()

    find_aliases(repo)
    repo.query(L.ACLineSegments).where(F["eu:IdentifiedObject.shortName"] == "L2").all()

    assert repo.stats.by_kind["catalog"] == 1


def test_invalidating_the_caches_finds_them_again_without_a_second_word():
    repo, _ = make()
    with pytest.warns(NamespaceAliasWarning):
        repo.namespaces.aliases

    repo.invalidate_caches()
    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        assert len(repo.namespaces.aliases) == 1

    assert not alias_warnings(caught)
    assert repo.stats.by_kind["catalog"] == 2


# ======================================================
# The three modes
# ======================================================


def test_suggest_reports_the_alias_without_applying_it():
    repo, _ = make(namespace_aliases="suggest")

    with pytest.warns(NamespaceAliasWarning, match="probably the same") as caught:
        [alias] = repo.namespaces.aliases

    assert alias.applied is False
    assert "namespace_aliases='apply'" in str(caught[0].message)
    assert repo._registry.equivalents(EU_SHORT) == (EU_SHORT,)
    assert repo._registry.canonical(DATA_SHORT) == DATA_SHORT


def test_suggest_leaves_the_filters_as_they_were():
    repo, _ = make(namespace_aliases="suggest")
    find_aliases(repo)

    found = repo.query(L.ACLineSegments).where(F[EU_SHORT] == "L2")

    assert found.count() == 0


def test_off_looks_for_nothing_and_says_nothing():
    repo, _ = make(namespace_aliases="off")

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert repo.namespaces.aliases == ()
        assert repo._registry.equivalents(EU_SHORT) == (EU_SHORT,)

    assert "catalog" not in repo.stats.by_kind


def test_explicit_mode_discovers_nothing_so_finds_no_alias():
    repo, _ = make(namespace_mode="explicit", namespaces={"eu": EU})

    assert repo.namespaces.aliases == ()
    assert repo.stats.queries == 0


# ======================================================
# What an applied alias does
# ======================================================


def test_equivalents_name_the_same_thing_in_each_namespace():
    repo, _ = make()
    find_aliases(repo)
    registry = repo._registry
    from_ontology = registry.equivalents(EU_SHORT)
    from_data = registry.equivalents(DATA_SHORT)

    assert from_ontology == (EU_SHORT, DATA_SHORT)
    assert from_data == (DATA_SHORT, EU_SHORT)
    assert registry.canonical(DATA_SHORT) == EU_SHORT
    assert registry.canonical(EU_SHORT) == EU_SHORT
    assert registry.equivalents(f"{CIM}IdentifiedObject.name") == (
        f"{CIM}IdentifiedObject.name",
    )
    assert registry.canonical(f"{CIM}X") == f"{CIM}X"


def test_a_filter_by_the_ontologys_name_matches_what_the_data_states(eu_only):
    repo, _ = eu_only
    find_aliases(repo)

    query = repo.query(L.ACLineSegments).where(
        F["eu:IdentifiedObject.shortName"] == "L2"
    )

    assert [line.uri for line in query.all()] == [LINE_2]
    assert f"<{DATA_SHORT}>" in query._compile_plan().patterns


def test_a_filter_by_prefix_attribute_matches_what_the_data_states(eu_only):
    repo, _ = eu_only
    find_aliases(repo)

    found = repo.query(L.ACLineSegments).where(F.eu.shortName == "L2").all()

    assert [line.uri for line in found] == [LINE_2]


def test_a_filter_by_short_name_matches_both(eu_only):
    repo, _ = eu_only
    find_aliases(repo)

    found = repo.query(L.ACLineSegments).where(F.shortName.startswith("L")).all()

    assert {line.uri for line in found} == {LINE, LINE_2}


def test_without_the_alias_the_ontologys_name_misses_the_data():
    repo, _ = make(eu_only_short_name_graph(), namespace_aliases="off")

    found = repo.query(L.ACLineSegments).where(
        F["eu:IdentifiedObject.shortName"] == "L2"
    )

    assert found.count() == 0


def test_a_qualified_read_finds_the_value_stated_under_the_data_iri(eu_only):
    repo, _ = eu_only
    line = repo.from_uri(LINE_2)
    find_aliases(repo)

    assert line["eu:IdentifiedObject.shortName"] == "L2"
    assert line[DATA_SHORT] == "L2"
    assert line.shortName == "L2"


def test_an_edit_keeps_the_predicate_the_value_is_stated_with(eu_only):
    repo, store = eu_only
    find_aliases(repo)

    repo.from_uri(LINE_2).shortName = "X"
    repo.commit()

    assert stated(store, LINE_2, DATA_SHORT) == {Literal("X")}
    assert not stated(store, LINE_2, EU_SHORT)


def test_a_qualified_edit_by_the_ontologys_name_keeps_the_data_predicate(eu_only):
    repo, store = eu_only
    line = repo.from_uri(LINE_2)
    find_aliases(repo)

    line["eu:IdentifiedObject.shortName"] = "X"
    repo.commit()

    assert stated(store, LINE_2, DATA_SHORT) == {Literal("X")}
    assert not stated(store, LINE_2, EU_SHORT)
    assert line.shortName == "X"


def test_a_new_value_is_written_with_the_ontologys_predicate(eu_only):
    repo, store = eu_only
    node = repo.from_mRID("CN-1")

    node.shortName = "N"
    repo.commit()

    assert stated(store, node.uri, EU_SHORT) == {Literal("N")}
    assert not stated(store, node.uri, DATA_SHORT)


def test_a_new_value_set_by_the_data_iri_is_written_with_the_ontologys_predicate(
    eu_only,
):
    repo, store = eu_only
    node = repo.from_mRID("CN-1")
    find_aliases(repo)

    node[DATA_SHORT] = "N"
    repo.commit()

    assert stated(store, node.uri, EU_SHORT) == {Literal("N")}
    assert not stated(store, node.uri, DATA_SHORT)


def test_a_new_object_is_written_with_the_ontologys_predicate(eu_only):
    repo, store = eu_only

    line = repo.L.ACLineSegment(name="New", shortName="S")
    repo.commit()

    assert stated(store, line.uri, EU_SHORT) == {Literal("S")}
    assert not stated(store, line.uri, DATA_SHORT)


def test_a_qualified_value_set_by_the_data_iri_on_a_new_object_is_canonical(eu_only):
    repo, store = eu_only
    line = repo.L.ACLineSegment(name="New")
    find_aliases(repo)

    line[DATA_SHORT] = "S"
    repo.commit()

    assert stated(store, line.uri, EU_SHORT) == {Literal("S")}


def test_stored_data_is_never_rewritten(eu_only):
    repo, store = eu_only
    before = set(store.graph)

    find_aliases(repo)
    repo.query(L.ACLineSegments).where(F.eu.shortName == "L2").all()
    repo.from_uri(LINE_2)["eu:IdentifiedObject.shortName"]

    assert set(store.graph) == before


# ======================================================
# The rule: evidence, not a guess
# ======================================================

ONTOLOGY = "http://onto.example/a#"
OTHER_ONTOLOGY = "http://onto.example/b#"
DATA = "http://data.example/a/1#"


def evidence_graph(declared_in, stated):
    """Ontologies declaring ``Thing.<name>`` in each namespace, and data stating names.

    `declared_in` maps a namespace to the names it declares; `stated` is the list
    of names the data states under ``DATA``.
    """
    graph = Graph()
    for namespace, names in declared_in.items():
        for name in names:
            add_property(graph, f"{namespace}Thing.{name}", f"{namespace}Thing")
    graph.add((URIRef("http://x/1"), URIRef(RDF_TYPE), URIRef(f"{DATA}Thing")))
    for name in stated:
        graph.add((URIRef("http://x/1"), URIRef(f"{DATA}Thing.{name}"), Literal(name)))
    return graph


def aliases_of(graph, **options):
    repo = CIMRepository(RecordingRDFStore(graph), **options)
    with warnings.catch_warnings():
        warnings.simplefilter("ignore", NamespaceAliasWarning)
        return repo.namespaces.aliases


NAMES = ["a", "b", "c", "d", "e"]


def test_five_names_of_which_four_resolve_is_enough():
    # Thing itself is a sixth name, stated as the type, which resolves too.
    graph = evidence_graph({ONTOLOGY: NAMES[:4]}, NAMES)

    [alias] = aliases_of(graph)

    assert (alias.data_uri, alias.canonical_uri) == (DATA, ONTOLOGY)
    assert (alias.matched, alias.total) == (5, 6)


def test_exactly_the_share_asked_for_is_enough():
    graph = evidence_graph({ONTOLOGY: ["a", "b", "c"]}, ["a", "b", "c", "x"])

    [alias] = aliases_of(graph)

    assert (alias.matched, alias.total) == (4, 5)


def test_below_the_share_is_not_an_alias():
    graph = evidence_graph({ONTOLOGY: ["a", "b"]}, ["a", "b", "x", "y", "z"])

    assert aliases_of(graph) == ()


def test_too_few_names_are_not_an_alias():
    graph = Graph()
    for name in ("a", "b"):
        add_property(graph, f"{ONTOLOGY}Thing.{name}", f"{ONTOLOGY}Thing")
        graph.add((URIRef("http://x/1"), URIRef(f"{DATA}Thing.{name}"), Literal(name)))

    assert aliases_of(graph) == ()


def test_a_name_in_two_ontology_namespaces_counts_for_neither():
    both = {ONTOLOGY: NAMES, OTHER_ONTOLOGY: NAMES}

    assert aliases_of(evidence_graph(both, NAMES)) == ()


def test_a_tie_between_two_ontology_namespaces_is_not_an_alias():
    graph = evidence_graph(
        {ONTOLOGY: ["a", "b", "c"], OTHER_ONTOLOGY: ["d", "e", "f"]},
        ["a", "b", "c", "d", "e", "f"],
    )

    assert aliases_of(graph) == ()


def test_names_split_across_two_ontologies_are_not_an_alias_of_either():
    graph = evidence_graph(
        {ONTOLOGY: ["a", "b", "c", "d"], OTHER_ONTOLOGY: ["e", "f"]},
        ["a", "b", "c", "d", "e", "f"],
    )

    assert aliases_of(graph) == ()


def test_a_namespace_the_ontology_declares_names_in_is_never_an_alias():
    graph = evidence_graph({ONTOLOGY: NAMES, DATA: ["x"]}, NAMES)

    assert aliases_of(graph) == ()


def test_a_data_namespace_matching_no_ontology_is_not_an_alias():
    graph = evidence_graph({ONTOLOGY: ["p", "q", "r"]}, NAMES)

    assert aliases_of(graph) == ()


# ======================================================
# A shared prefix is only confidence
# ======================================================


class BoundStore(RecordingRDFStore):
    """A store that binds ``eu`` to the ontology and ``eu1`` to the data, as rdflib does."""

    def namespaces(self):
        return {"cim": CIM, "eu": EU, "eu1": EU_DATA}


def test_a_prefix_the_store_numbered_apart_is_the_same_prefix():
    repo = CIMRepository(BoundStore(multi_namespace_graph()), default_namespace=CIM)

    with pytest.warns(NamespaceAliasWarning, match="same prefix: yes"):
        [alias] = repo.namespaces.aliases

    assert alias.same_prefix is True


def test_the_same_prefix_alone_is_not_an_alias():
    graph = multi_namespace_graph()
    for triple in list(graph.triples((None, None, None))):
        if str(triple[1]).startswith(EU_DATA) or str(triple[2]).startswith(EU_DATA):
            graph.remove(triple)
    graph.add((URIRef(LINE), URIRef(f"{EU_DATA}Thing.one"), Literal("1")))
    repo = CIMRepository(BoundStore(graph), default_namespace=CIM)

    assert repo.namespaces.aliases == ()


def test_the_prefixes_that_differ_are_not_the_same_prefix():
    repo = CIMRepository(
        BoundStore(bound_multi_namespace_graph()), default_namespace=CIM
    )

    assert repo._registry._same_prefix(EU, CIM) is False
    assert repo._registry._same_prefix(EU, "http://unbound/ns#") is False


# ======================================================
# Failure and absence
# ======================================================


def test_a_store_that_fails_while_the_data_is_read_is_asked_again():
    repo, _ = make()
    registry = repo._registry
    real = registry._data_names

    def failing():
        raise ValueError("the store is away")

    registry._data_names = failing
    assert registry.aliases() == ()

    registry._data_names = real
    with pytest.warns(NamespaceAliasWarning):
        assert len(registry.aliases()) == 1


def test_a_registry_with_no_view_of_the_data_finds_no_alias():
    registry = NamespaceRegistry(lambda *args, **kwargs: [])

    assert registry.aliases() == ()
    assert registry.equivalents(EU_SHORT) == (EU_SHORT,)
    assert registry.canonical(EU_SHORT) == EU_SHORT


def test_looking_for_aliases_inside_the_search_does_not_start_another():
    repo, _ = make()
    registry = repo._registry
    seen = []

    def data():
        seen.append(registry.aliases())
        return {}

    registry._data_names = data
    registry.aliases()

    assert seen == [()]


# ======================================================
# The prefix the data's files use
# ======================================================


class DataBoundStore(RecordingRDFStore):
    """The data file bound ``eu``, so the store numbered the ontology's ``eu1``."""

    prefixes: ClassVar[dict[str, str]] = {"cim": CIM, "eu": EU_DATA, "eu1": EU}

    def namespaces(self):
        return dict(self.prefixes)


def data_bound(**options):
    store = DataBoundStore(multi_namespace_graph())
    return CIMRepository(store, default_namespace=CIM, **options), store


def test_the_data_prefix_names_the_namespace_it_is_an_alias_of():
    repo, _ = data_bound()

    # Nothing is known about eu until the data is looked at.
    with pytest.warns(NamespaceAliasWarning):
        namespace = repo._registry.prefix_namespace("eu")

    assert namespace == EU


def test_the_namespace_takes_the_plain_prefix_the_data_uses():
    repo, _ = data_bound()

    find_aliases(repo)
    prefixes = repo.namespaces.prefixes

    assert prefixes["eu"] == EU
    assert "eu1" not in prefixes


def test_a_view_shows_the_relabelled_prefix_and_the_alias():
    repo, _ = data_bound()

    with pytest.warns(NamespaceAliasWarning):
        text = repr(repo.namespaces)

    assert f"eu   {EU}" in text
    assert "eu1" not in text
    assert f"alias: {EU_DATA} -> {EU}" in text


def test_a_filter_by_the_data_prefix_matches_the_data():
    repo, _ = data_bound()
    query = repo.query(L.ACLineSegments).where(
        F["eu:IdentifiedObject.shortName"] == "L2"
    )

    with pytest.warns(NamespaceAliasWarning):
        found = query.all()

    assert [line.uri for line in found] == [LINE_2]


def test_a_prefix_the_data_uses_and_the_ontology_does_not_is_still_accepted():
    class OtherPrefix(DataBoundStore):
        prefixes: ClassVar[dict[str, str]] = {"cim": CIM, "ext": EU_DATA, "eu": EU}

    repo = CIMRepository(OtherPrefix(multi_namespace_graph()), default_namespace=CIM)

    with pytest.warns(NamespaceAliasWarning, match="same prefix: no"):
        repo.namespaces.aliases

    assert repo._registry.prefix_namespace("ext") == EU
    assert repo.namespaces.prefixes["eu"] == EU


def test_an_unknown_prefix_stays_an_error_beside_an_alias():
    repo, _ = data_bound()

    with pytest.warns(NamespaceAliasWarning), pytest.raises(KeyError, match="zz"):
        repo._registry.prefix_namespace("zz")


def test_a_prefix_the_user_named_is_not_taken_over():
    repo, _ = data_bound(namespaces={"eu": "http://mine/ns#"})

    find_aliases(repo)
    prefixes = repo.namespaces.prefixes

    assert prefixes["eu"] == "http://mine/ns#"
    assert prefixes["eu1"] == EU


def test_a_suggested_alias_does_not_relabel_or_accept_the_prefix():
    repo, _ = data_bound(namespace_aliases="suggest")

    with pytest.warns(NamespaceAliasWarning):
        repo.namespaces.aliases

    assert repo.namespaces.prefixes["eu1"] == EU
    with pytest.raises(KeyError, match="'eu'"):
        repo._registry.prefix_namespace("eu")
