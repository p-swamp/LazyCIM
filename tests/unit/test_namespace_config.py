"""Configuring namespaces on a repository, and what each backend binds."""

from __future__ import annotations

import pytest
import requests
from rdflib import Graph

from lazycim import CIMRepository, NamespaceView
from lazycim.backend import GraphBackendModel
from lazycim.backends.graphdb import GraphDBBackend
from lazycim.backends.memory import InMemoryGraphBackend

from ..conftest import RecordingRDFStore
from ..fixtures.namespaces import CIM, CU, EU, NC, multi_namespace_graph

REPOSITORY_URL = "http://graphdb.test/repositories/cim"


def mixed_store():
    graph = multi_namespace_graph()
    for prefix, uri in (("cim", CIM), ("eu", EU), ("nc", NC), ("cu", CU)):
        graph.bind(prefix, uri)
    return RecordingRDFStore(graph)


# ======================================================
# Configuration
# ======================================================


@pytest.mark.parametrize(
    "options",
    [
        {"namespace_mode": "all"},
        {"namespace_aliases": "always"},
        {"namespaces": ["cim"]},
        {"namespaces": {"": CIM}},
        {"namespaces": {"a": CIM, "b": CIM}},
        {"search_order": "cim"},
        {"search_order": ["cim", "cim"]},
        {"namespace_mode": "explicit", "search_order": ["nowhere"]},
    ],
)
def test_a_bad_namespace_setting_is_a_value_error(options):
    with pytest.raises(ValueError):
        CIMRepository(mixed_store(), **options)


def test_the_discover_mode_is_gone_and_the_error_names_the_two_left():
    with pytest.raises(ValueError, match="'auto', 'explicit', got 'discover'"):
        CIMRepository(mixed_store(), namespace_mode="discover")


def test_the_namespace_settings_are_keyword_only():
    with pytest.raises(TypeError):
        CIMRepository(mixed_store(), CIM, 100, {"cim": CIM})


def test_a_repository_without_settings_behaves_as_before_and_reads_nothing():
    store = mixed_store()

    repo = CIMRepository(store, default_namespace=CIM)

    assert repo.default_namespace == CIM
    assert store.query_count == 0


def test_the_settings_reach_the_registry():
    repo = CIMRepository(
        mixed_store(),
        CIM,
        namespaces={"mine": "http://mine/ns"},
        search_order=["mine"],
        namespace_mode="explicit",
        namespace_aliases="off",
    )

    registry = repo._registry
    assert (registry.mode, registry.alias_policy) == ("explicit", "off")
    assert repo.namespaces.prefixes == {"mine": "http://mine/ns#", "cim": CIM}
    assert repo.namespaces.search_order == ("mine",)


# ======================================================
# repo.namespaces
# ======================================================


def test_namespaces_describes_what_the_store_declares():
    repo = CIMRepository(mixed_store(), default_namespace=CIM)

    namespaces = repo.namespaces

    assert isinstance(namespaces, NamespaceView)
    assert namespaces.prefixes == {"cim": CIM, "cu": CU, "eu": EU, "nc": NC}


def test_discovery_is_one_query_and_waits_for_the_first_look():
    store = mixed_store()
    repo = CIMRepository(store, default_namespace=CIM)
    repo.graphs  # without a layout: whether the store keeps a history, asked once
    before = store.query_count

    repo.namespaces
    repo.namespaces

    assert store.query_count - before == 1


def test_the_explicit_mode_describes_the_names_it_was_given_without_a_query():
    store = mixed_store()
    repo = CIMRepository(
        store, default_namespace=CIM, namespaces={"eu": EU}, namespace_mode="explicit"
    )

    assert repo.namespaces.prefixes == {"eu": EU, "cim": CIM}
    assert store.query_count == 0


def test_invalidating_the_caches_discovers_again():
    store = mixed_store()
    repo = CIMRepository(store, default_namespace=CIM)
    repo.graphs  # without a layout: whether the store keeps a history, asked once
    before = store.query_count
    repo.namespaces

    repo.invalidate_caches()
    repo.namespaces

    assert store.query_count - before == 2


def test_keeping_the_ontology_keeps_the_discovered_namespaces():
    store = mixed_store()
    repo = CIMRepository(store, default_namespace=CIM)
    repo.graphs  # without a layout: whether the store keeps a history, asked once
    before = store.query_count
    repo.namespaces

    repo.invalidate_caches(ontology=False)
    repo.namespaces

    assert store.query_count - before == 1


def test_a_store_without_an_ontology_has_the_default_namespace_only():
    repo = CIMRepository(RecordingRDFStore(Graph()), default_namespace=CIM)

    assert repo.namespaces.prefixes == {"cim": CIM}


def test_a_store_without_an_ontology_or_default_namespace_has_none():
    repo = CIMRepository(RecordingRDFStore(Graph()))

    assert dict(repo.namespaces) == {}


def test_a_duck_typed_backend_without_namespaces_is_still_a_backend():
    class Duck:
        def execute(self, query):
            return {"results": {"bindings": []}}

    repo = CIMRepository(Duck(), default_namespace=CIM)

    assert repo.namespaces.prefixes == {"cim": CIM}


# ======================================================
# What a backend binds
# ======================================================


def test_a_backend_binds_nothing_unless_it_says_so():
    class Bare(GraphBackendModel):
        def execute(self, query):
            return {}

        @classmethod
        def from_env(cls, name="x"):
            return cls()

        def to_CIMGraph_backend(self):
            return None

    assert Bare().namespaces() == {}


def test_the_in_memory_backend_reports_the_prefixes_bound_in_its_graph():
    graph = Graph()
    graph.bind("eu", EU)

    bound = InMemoryGraphBackend(graph=graph).namespaces()

    assert bound["eu"] == EU
    assert all(isinstance(uri, str) for uri in bound.values())


def test_rdflib_s_own_prefixes_are_not_namespaces_of_the_model():
    """Binding ``xsd`` and ``owl`` is rdflib's habit; none of it reaches the view."""
    store = mixed_store()
    assert "xsd" in store.namespaces()

    repo = CIMRepository(store, default_namespace=CIM)

    assert set(repo.namespaces) == {"cim", "cu", "eu", "nc"}


def test_the_kgraphpy_backend_reports_the_prefixes_of_the_files_it_loaded():
    pytest.importorskip("kgraphpy")
    from ..fixtures.cgmes_mini import mini_backend

    backend = mini_backend()

    bound = backend.namespaces()

    assert "cim" in bound
    assert bound["cim"].startswith("http://iec.ch/TC57/")


def test_a_repository_over_kgraphpy_labels_its_namespaces_with_the_bound_prefixes():
    pytest.importorskip("kgraphpy")
    from ..fixtures.cgmes_mini import CIM as MINI_CIM
    from ..fixtures.cgmes_mini import mini_backend

    repo = CIMRepository(mini_backend(), default_namespace=MINI_CIM)

    assert repo.namespaces["cim"].uri == MINI_CIM


# ------------------------------------------------------
# GraphDB: GET /namespaces
# ------------------------------------------------------


def test_graphdb_reads_its_prefixes_from_the_namespaces_endpoint(requests_mock):
    matcher = requests_mock.get(
        f"{REPOSITORY_URL}/namespaces",
        json={
            "head": {"vars": ["prefix", "namespace"]},
            "results": {
                "bindings": [
                    {
                        "prefix": {"type": "literal", "value": "cim"},
                        "namespace": {"type": "literal", "value": CIM},
                    },
                    {
                        "prefix": {"type": "literal", "value": "eu"},
                        "namespace": {"type": "literal", "value": EU},
                    },
                ]
            },
        },
    )
    backend = GraphDBBackend(REPOSITORY_URL)

    assert backend.namespaces() == {"cim": CIM, "eu": EU}
    assert matcher.last_request.headers["Accept"] == "application/sparql-results+json"
    assert matcher.last_request.timeout == backend.timeout


@pytest.mark.parametrize(
    "response",
    [
        {"status_code": 500, "text": "boom"},
        {"status_code": 404},
        {"text": "not json"},
        {"json": {}},
        {"json": {"results": {"bindings": [{"prefix": {"value": "x"}}]}}},
        {"json": {"results": {"bindings": 7}}},
        {"exc": requests.ConnectionError},
        {"exc": requests.Timeout},
    ],
)
def test_graphdb_has_no_prefixes_when_it_cannot_say(requests_mock, response):
    requests_mock.get(f"{REPOSITORY_URL}/namespaces", **response)

    assert GraphDBBackend(REPOSITORY_URL).namespaces() == {}


def test_a_repository_over_graphdb_survives_a_failing_namespaces_endpoint(
    requests_mock,
):
    requests_mock.get(f"{REPOSITORY_URL}/namespaces", status_code=500)
    requests_mock.post(
        REPOSITORY_URL,
        json={
            "head": {"vars": ["iri", "kind"]},
            "results": {
                "bindings": [
                    {
                        "iri": {"type": "uri", "value": f"{CIM}ACLineSegment"},
                        "kind": {"type": "literal", "value": "class"},
                    }
                ]
            },
        },
    )

    repo = CIMRepository(GraphDBBackend(REPOSITORY_URL), default_namespace=CIM)

    assert repo.namespaces.prefixes == {"cim": CIM}
    assert repo._registry.classes_named("ACLineSegment") == [f"{CIM}ACLineSegment"]
