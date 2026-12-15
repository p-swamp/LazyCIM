"""Unit tests for the embedded Oxigraph backend.

The store is a real ``pyoxigraph.Store`` in this process. Its answers are held
against the in-process rdflib dataset the named-graph suites already use, so the
two cannot drift on what a query or an update means.
"""

import pytest

pytest.importorskip(
    "pyoxigraph", reason="the embedded backend needs the oxigraph extra"
)

from lazycim import CIMRepository, GraphLayout, L
from lazycim.backends.oxigraph import OxigraphBackend
from lazycim.constants import RDF_TYPE

from ..fixtures.cgmes_mini import (
    CIM,
    EQ_FILE,
    INSTANCE_FILES,
    SSH_FILE,
    TP_FILE,
    VOCABULARY_FILES,
)
from ..fixtures.named_graphs import (
    MODEL_FILES,
    DatasetSparqlBackend,
    cgmes_dataset,
    model_graph,
    schema_graph,
)

LAYOUT = GraphLayout(
    model={k: model_graph(k) for k in ("EQ", "SSH", "TP")},
    schema={k: schema_graph(k) for k in ("EQ", "SSH", "TP")},
)
EQ, SSH, TP = model_graph("EQ"), model_graph("SSH"), model_graph("TP")


def cgmes_store(**options) -> OxigraphBackend:
    backend = OxigraphBackend(**options)
    backend.load_profiles(MODEL_FILES)
    backend.load_vocabularies(VOCABULARY_FILES)
    return backend


@pytest.fixture(params=[True, False], ids=["union", "no-union"])
def union(request) -> bool:
    return request.param


@pytest.fixture
def backend(union) -> OxigraphBackend:
    return cgmes_store(union=union)


def rows(result) -> set:
    return {
        tuple(sorted((k, v["value"]) for k, v in binding.items()))
        for binding in result["results"]["bindings"]
    }


def stated(backend, graph, subject, predicate) -> set:
    query = f"SELECT ?o WHERE {{ GRAPH <{graph}> {{ <{subject}> <{predicate}> ?o }} }}"
    return {
        binding["o"]["value"]
        for binding in backend.execute(query)["results"]["bindings"]
    }


# ======================================================
# Loading
# ======================================================


def test_a_file_loads_into_the_named_graph_it_is_given():
    backend = OxigraphBackend()

    backend.load_file(EQ_FILE, graph=EQ)

    assert backend.graph_names() == [EQ]


def test_a_file_loads_into_the_default_graph_without_a_name():
    backend = OxigraphBackend()

    backend.load_file(EQ_FILE)

    assert backend.graph_names() == []
    assert backend.execute("ASK { ?s ?p ?o }")["boolean"] is True


def test_fragments_resolve_against_the_shared_base_uri():
    backend = OxigraphBackend()
    backend.load_file(EQ_FILE, graph=EQ)

    result = backend.execute(
        f"SELECT ?s WHERE {{ GRAPH ?g {{ ?s a <{CIM}Breaker> }} }}"
    )

    assert rows(result) == {(("s", "urn:cim#_4a000000-0000-4000-8000-000000000001"),)}


def test_load_profiles_names_each_graph_for_its_profile():
    backend = OxigraphBackend()

    backend.load_profiles(MODEL_FILES)

    assert backend.graph_names() == sorted([EQ, SSH, TP])


def test_load_vocabularies_names_each_graph_by_the_vocabulary_keyword():
    backend = OxigraphBackend()

    backend.load_vocabularies(VOCABULARY_FILES)

    assert backend.graph_names() == sorted(schema_graph(k) for k in ("EQ", "SSH", "TP"))


def test_a_vocabularys_keyword_is_read_from_the_store_not_by_rdflib(monkeypatch):
    def refuse(path):
        raise AssertionError("rdflib parsed a vocabulary the store could read")

    monkeypatch.setattr("lazycim.backends._loading.vocabulary_source", refuse)
    backend = OxigraphBackend()

    backend.load_vocabularies(VOCABULARY_FILES)

    assert backend.graph_names() == sorted(schema_graph(k) for k in ("EQ", "SSH", "TP"))


def test_a_vocabulary_with_no_keyword_is_refused_and_leaves_no_scratch_graph(tmp_path):
    bare = tmp_path / "bare.rdf"
    bare.write_text(
        '<?xml version="1.0"?>'
        '<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"/>'
    )
    backend = OxigraphBackend()

    with pytest.raises(ValueError, match="dcat:keyword"):
        backend.load_vocabularies([bare])

    assert backend.graph_names() == []


def test_load_cgmes_sorts_each_file_into_the_graph_of_its_profile():
    backend = OxigraphBackend()

    placed = backend.load_cgmes(INSTANCE_FILES, VOCABULARY_FILES)

    assert backend.graph_names() == sorted(
        [EQ, SSH, TP] + [schema_graph(k) for k in ("EQ", "SSH", "TP")]
    )
    assert placed == {"EQ": [EQ_FILE], "SSH": [SSH_FILE], "TP": [TP_FILE]}


def test_load_cgmes_leaves_nothing_behind_in_a_scratch_graph():
    backend = OxigraphBackend()

    backend.load_cgmes(INSTANCE_FILES, VOCABULARY_FILES)

    assert all(name.startswith("cgmes:") for name in backend.graph_names())


def test_a_file_of_no_known_profile_is_refused_by_name():
    backend = OxigraphBackend()

    with pytest.raises(ValueError, match=r"mini_EQ\.xml"):
        backend.load_cgmes([EQ_FILE], VOCABULARY_FILES[1:2])


def test_load_cgmes_builds_the_store_a_repository_can_discover():
    backend = OxigraphBackend()
    backend.load_cgmes(INSTANCE_FILES, VOCABULARY_FILES)

    repo = CIMRepository(backend, default_namespace=CIM, graphs="discover")

    assert repo.query(L.Breakers).first().name == "BRK-1"


# ======================================================
# Queries
# ======================================================


QUERIES = [
    f"SELECT ?s ?name WHERE {{ GRAPH ?g {{ ?s <{CIM}IdentifiedObject.name> ?name }} }}",
    "SELECT (COUNT(*) AS ?n) WHERE { GRAPH ?g { ?s ?p ?o } }",
    f"SELECT ?s ?open WHERE {{ GRAPH <{SSH}> {{ ?s <{CIM}Switch.open> ?open }} }}",
    f"SELECT ?s FROM <{EQ}> FROM <{SSH}> WHERE {{ ?s a <{CIM}Breaker> }}",
]


@pytest.mark.parametrize("query", QUERIES)
def test_a_query_gets_the_answer_the_rdflib_dataset_gives(query, union):
    ours = cgmes_store(union=union).execute(query)
    theirs = DatasetSparqlBackend(cgmes_dataset(union=union)).execute(query)

    assert ours["head"]["vars"] == theirs["head"]["vars"]
    assert rows(ours) == rows(theirs)


def test_a_query_without_graph_sees_every_graph_only_in_union_mode():
    unioned = cgmes_store(union=True)
    plain = cgmes_store(union=False)
    query = f"ASK {{ ?s a <{CIM}Breaker> }}"

    assert unioned.execute(query)["boolean"] is True
    assert plain.execute(query)["boolean"] is False


@pytest.mark.parametrize(
    "query",
    [
        f"ASK FROM <{EQ}> {{ ?s <{CIM}Switch.open> ?o }}",
        f"ASK FROM NAMED <{EQ}> {{ GRAPH ?g {{ ?s <{CIM}Switch.open> ?o }} }}",
    ],
    ids=["from", "from-named"],
)
def test_a_dataset_clause_limits_the_query_in_union_mode_too(query, union):
    # Switch.open is stated in SSH only.
    assert cgmes_store(union=union).execute(query)["boolean"] is False


def test_a_plain_literal_has_no_datatype_in_the_result():
    backend = OxigraphBackend()
    backend.update('INSERT DATA { <urn:a> <urn:p> "x" }')

    [binding] = backend.execute("SELECT ?o WHERE { ?s ?p ?o }")["results"]["bindings"]

    assert binding["o"] == {"type": "literal", "value": "x"}


def test_a_malformed_query_raises():
    with pytest.raises(SyntaxError):
        OxigraphBackend().execute("SELEKT nothing")


# ======================================================
# Writes
# ======================================================


def test_a_commit_is_applied_whole_or_not_at_all():
    backend = OxigraphBackend()
    backend.update('INSERT DATA { GRAPH <urn:g> { <urn:a> <urn:p> "old" } }')

    with pytest.raises(SyntaxError):
        backend.update(
            'DELETE DATA { GRAPH <urn:g> { <urn:a> <urn:p> "old" } } ; nonsense'
        )

    assert stated(backend, "urn:g", "urn:a", "urn:p") == {"old"}


def test_apply_writes_quads_to_their_graphs():
    backend = OxigraphBackend()

    backend.apply(
        [
            (
                "add",
                [("urn:a", "urn:p", "x", "urn:g1"), ("urn:a", "urn:q", "y", "urn:g2")],
            ),
        ]
    )

    assert stated(backend, "urn:g1", "urn:a", "urn:p") == {"x"}
    assert stated(backend, "urn:g2", "urn:a", "urn:q") == {"y"}


def test_apply_removes_a_pattern_from_the_graphs_it_names():
    backend = OxigraphBackend()
    backend.update(
        'INSERT DATA { GRAPH <urn:g1> { <urn:a> <urn:p> "x" } '
        'GRAPH <urn:g2> { <urn:a> <urn:p> "x" } }'
    )

    backend.apply([("remove", [("urn:a", "urn:p", None, ("urn:g1",))])])

    assert stated(backend, "urn:g1", "urn:a", "urn:p") == set()
    assert stated(backend, "urn:g2", "urn:a", "urn:p") == {"x"}


# ======================================================
# A repository over named graphs
# ======================================================


@pytest.fixture
def repo(backend) -> CIMRepository:
    return CIMRepository(backend, default_namespace=CIM, graphs=LAYOUT)


def test_a_breaker_is_read_from_its_eq_and_ssh_graphs(repo):
    breaker = repo.query(L.Breakers).first()

    assert breaker.name == "BRK-1"
    assert breaker.open is False


def test_the_layout_can_be_discovered_from_the_graph_names(backend):
    repo = CIMRepository(backend, default_namespace=CIM, graphs="discover")

    assert repo.query(L.Breakers).first().name == "BRK-1"


def test_an_edit_replaces_the_value_in_the_graph_that_holds_it(repo, backend):
    breaker = repo.query(L.Breakers).first()

    breaker.open = True
    repo.commit()

    assert stated(backend, SSH, breaker.uri, f"{CIM}Switch.open") == {"true"}
    assert backend.execute(f"ASK {{ ?s <{CIM}Switch.open> false }}")["boolean"] is False


def test_a_new_object_writes_each_value_to_its_profiles_graph(repo, backend):
    breaker = repo.L.Breaker(name="BRK-2", open=True)
    repo.commit()

    assert stated(backend, EQ, breaker.uri, f"{CIM}IdentifiedObject.name") == {"BRK-2"}
    assert stated(backend, SSH, breaker.uri, f"{CIM}Switch.open") == {"true"}
    assert stated(backend, TP, breaker.uri, RDF_TYPE) == set()
    assert stated(backend, EQ, breaker.uri, RDF_TYPE) == {f"{CIM}Breaker"}


def test_a_deleted_object_leaves_every_model_graph(repo, backend):
    breaker = repo.query(L.Breakers).first()

    breaker.delete()
    repo.commit()

    for graph in (EQ, SSH, TP):
        query = f"ASK {{ GRAPH <{graph}> {{ <{breaker.uri}> ?p ?o }} }}"
        assert backend.execute(query)["boolean"] is False


def test_a_commit_to_named_graphs_is_one_update(repo, backend, monkeypatch):
    updates = []
    original = backend._update
    monkeypatch.setattr(
        backend, "_update", lambda sparql: (updates.append(sparql), original(sparql))
    )
    breaker = repo.query(L.Breakers).first()

    breaker.open = True
    repo.commit()

    assert len(updates) == 1
    assert "GRAPH <" in updates[0]


# ======================================================
# Persistence and configuration
# ======================================================


def test_a_store_on_disk_keeps_what_was_written(tmp_path):
    first = OxigraphBackend(path=tmp_path / "store")
    first.load_file(EQ_FILE, graph=EQ)
    first.store.flush()
    del first

    second = OxigraphBackend(path=tmp_path / "store")

    assert second.graph_names() == [EQ]


def test_it_binds_no_prefixes():
    assert OxigraphBackend().namespaces() == {}


def test_from_env_opens_the_store_at_the_path(monkeypatch, tmp_path):
    monkeypatch.setenv("LOCAL_OXIGRAPH_PATH", str(tmp_path / "store"))

    backend = OxigraphBackend.from_env("local")

    assert backend.name == "local"
    assert (tmp_path / "store").exists()


def test_from_env_without_a_path_is_in_memory(monkeypatch):
    monkeypatch.delenv("LOCAL_OXIGRAPH_PATH", raising=False)

    assert OxigraphBackend.from_env("local").graph_names() == []


def test_a_renamed_object_keeps_its_new_name(repo, backend):
    breaker = repo.query(L.Breakers).first()

    breaker.name = "Renamed"
    repo.commit()

    assert stated(backend, EQ, breaker.uri, f"{CIM}IdentifiedObject.name") == {
        "Renamed"
    }
