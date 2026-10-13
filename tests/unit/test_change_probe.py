"""Noticing that the store changed, without reading the data itself.

There is no change feed, so ``change_token`` fingerprints the store with one
aggregate query and ``changed_since`` compares a later fingerprint with it.
The probe never loads or refreshes anything: it only answers whether doing so
would be worthwhile.
"""

import dataclasses

import pytest
from rdflib import Graph, Literal, URIRef

from lazycim import CIMRepository, L

from ..conftest import RecordingRDFStore, set_literal
from ..fixtures.graphs import CIM, RDF_TYPE, add_sample_ontology, sample_cim_graph

LINE_URI = "http://grid/Line_1"
TERM_1_URI = "http://grid/Term_1"
NAME = f"{CIM}IdentifiedObject.name"
R = f"{CIM}Conductor.r"


@pytest.fixture
def store() -> RecordingRDFStore:
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    return RecordingRDFStore(graph)


@pytest.fixture
def repo(store) -> CIMRepository:
    return CIMRepository(store, default_namespace=CIM)


# ======================================================
# What counts as a change
# ======================================================


def test_an_untouched_store_has_not_changed(repo):
    token = repo.change_token()

    assert repo.change_token() == token
    assert not repo.changed_since(token)


def test_a_triple_added_to_the_store_is_a_change(repo, store):
    token = repo.change_token()
    store.graph.add((URIRef("http://grid/New"), URIRef(RDF_TYPE), URIRef(f"{CIM}Line")))

    assert repo.changed_since(token)


def test_a_triple_removed_from_the_store_is_a_change(repo, store):
    token = repo.change_token()
    store.graph.remove((URIRef(LINE_URI), URIRef(R), None))

    assert repo.changed_since(token)


def test_a_number_edited_to_one_of_the_same_length_is_a_change(repo, store):
    token = repo.change_token()
    set_literal(store, LINE_URI, R, "0.071")  # was 0.052

    assert repo.changed_since(token)


def test_a_name_edited_to_one_of_the_same_length_is_a_change(repo, store):
    token = repo.change_token()
    set_literal(store, TERM_1_URI, NAME, "Line1_T9")  # was Line1_T1

    assert repo.changed_since(token)


def test_a_change_that_is_put_back_is_no_change(repo, store):
    token = repo.change_token()
    set_literal(store, LINE_URI, R, "0.071")
    set_literal(store, LINE_URI, R, "0.052")

    assert not repo.changed_since(token)


def test_an_empty_store_can_be_probed():
    repo = CIMRepository(RecordingRDFStore(Graph()), default_namespace=CIM)
    token = repo.change_token()

    assert not repo.changed_since(token)


def test_an_empty_store_notices_its_first_triple():
    store = RecordingRDFStore(Graph())
    repo = CIMRepository(store, default_namespace=CIM)
    token = repo.change_token()
    store.graph.add((URIRef("http://a"), URIRef("http://b"), Literal("c")))

    assert repo.changed_since(token)


def test_a_commit_through_another_repository_is_a_change(repo, store):
    other = CIMRepository(store, default_namespace=CIM)
    token = repo.change_token()

    other.from_uri(LINE_URI).r = 0.071
    other.commit()

    assert repo.changed_since(token)


# ======================================================
# Scope
# ======================================================


def test_a_scoped_probe_ignores_changes_outside_its_class(repo, store):
    token = repo.change_token(L.ACLineSegment)
    set_literal(store, TERM_1_URI, NAME, "Line1_T9")

    assert not repo.changed_since(token)


def test_a_scoped_probe_sees_changes_to_its_class(repo, store):
    token = repo.change_token(L.ACLineSegment)
    set_literal(store, LINE_URI, R, "0.071")

    assert repo.changed_since(token)


def test_tokens_of_different_scopes_are_never_equal(repo):
    assert repo.change_token(L.ACLineSegment) != repo.change_token()


def test_a_scope_must_be_a_class_token(repo):
    with pytest.raises(TypeError, match="class token"):
        repo.change_token("ACLineSegment")


# ======================================================
# Cost and side effects
# ======================================================


def test_a_probe_costs_one_query(repo):
    with repo.measure() as work:
        token = repo.change_token()
        repo.changed_since(token)

    assert work.queries == 2
    assert work.by_kind["probe"] == 2


def test_a_scoped_probe_costs_one_query(repo):
    # The first one also learns the class's namespace and subclasses, once per
    # repository; what a poll pays every time is the probe alone.
    repo.change_token(L.ACLineSegment)

    with repo.measure() as work:
        repo.change_token(L.ACLineSegment)

    assert work.queries == 1
    assert work.by_kind["probe"] == 1


def test_a_probe_loads_and_refreshes_nothing(repo, store):
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, R, "0.071")
    cached = dict(repo.object_cache)

    with repo.measure() as work:
        repo.changed_since(repo.change_token())

    assert repo.object_cache == cached
    assert work.objects_refreshed == 0
    assert line.r == 0.052


# ======================================================
# The token
# ======================================================


def test_a_token_is_hashable_and_frozen(repo):
    token = repo.change_token()

    assert hash(token) == hash(repo.change_token())
    with pytest.raises(dataclasses.FrozenInstanceError):
        token.scope = None  # type: ignore[misc]


def test_changed_since_rejects_what_is_not_a_token(repo):
    with pytest.raises(TypeError, match="ChangeToken"):
        repo.changed_since("yesterday")


# ======================================================
# Refreshing only when something changed
# ======================================================


def test_refresh_if_changed_does_nothing_when_nothing_changed(repo):
    repo.from_uri(LINE_URI)
    token = repo.change_token()

    with repo.measure() as work:
        newer = repo.refresh_if_changed(token)

    assert newer == token
    assert work.queries == 1
    assert work.by_kind["probe"] == 1
    assert work.objects_refreshed == 0


def test_refresh_if_changed_refreshes_loaded_objects_in_place(repo, store):
    line = repo.from_uri(LINE_URI)
    token = repo.change_token()
    set_literal(store, LINE_URI, R, "0.071")

    repo.refresh_if_changed(token)

    assert line.r == 0.071
    assert repo.from_uri(LINE_URI) is line


def test_refresh_if_changed_returns_the_token_to_pass_next_time(repo, store):
    repo.from_uri(LINE_URI)
    token = repo.change_token()
    set_literal(store, LINE_URI, R, "0.071")

    newer = repo.refresh_if_changed(token)

    assert newer != token
    assert newer == repo.change_token()
    with repo.measure() as work:
        assert repo.refresh_if_changed(newer) == newer
    assert work.objects_refreshed == 0


def test_refresh_if_changed_costs_one_probe_and_one_batch(repo, store):
    repo.from_uris([LINE_URI, TERM_1_URI])
    token = repo.change_token()
    set_literal(store, LINE_URI, R, "0.071")

    with repo.measure() as work:
        repo.refresh_if_changed(token)

    assert work.by_kind["probe"] == 1
    assert work.by_kind["refresh"] == 2
    assert work.objects_refreshed == 2


def test_refresh_if_changed_keeps_pending_edits(repo, store):
    line = repo.from_uri(LINE_URI)
    token = repo.change_token()
    line.r = 0.99
    set_literal(store, LINE_URI, R, "0.071")

    repo.refresh_if_changed(token)

    assert line.r == 0.99
    assert repo.status().modified


def test_refresh_if_changed_honours_the_scope_of_the_token(repo, store):
    repo.from_uri(TERM_1_URI)
    token = repo.change_token(L.ACLineSegment)
    set_literal(store, TERM_1_URI, NAME, "Line1_T9")

    with repo.measure() as work:
        assert repo.refresh_if_changed(token) == token

    assert work.objects_refreshed == 0


def test_refresh_if_changed_rejects_what_is_not_a_token(repo):
    with pytest.raises(TypeError, match="ChangeToken"):
        repo.refresh_if_changed("yesterday")


# ======================================================
# Another repository's commit, end to end
# ======================================================


def test_another_repositorys_commit_reaches_a_dataframe_only_when_asked(store):
    from lazycim import F

    mine = CIMRepository(store, default_namespace=CIM)
    theirs = CIMRepository(store, default_namespace=CIM)
    mine.query(L.ACLineSegment).to_dataframe(r=F.r)
    token = mine.change_token()

    theirs.from_uri(LINE_URI).r = 0.071
    theirs.commit()

    assert mine.changed_since(token)
    assert list(mine.query(L.ACLineSegment).to_dataframe(r=F.r)["r"]) == [0.052]
    assert list(mine.query(L.ACLineSegment).to_dataframe(fresh=True, r=F.r)["r"]) == [
        0.071
    ]
    assert not mine.changed_since(mine.change_token())
