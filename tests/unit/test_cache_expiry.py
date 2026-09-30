"""Fields that expire, and what reading them after that costs.

A policy gives each field a time to live. Reading a field whose time is up
refetches its object in place; loading a batch refreshes the expired objects
in it together with the missing ones. Time comes from a hand-driven clock, so
nothing here sleeps.
"""

import pytest
from rdflib import URIRef

from lazycim import CachePolicy, CIMRepository, L, ObjectDeletedError

from ..conftest import FakeClock, RecordingRDFStore, set_literal
from ..fixtures.graphs import CIM, RDF_TYPE, add_sample_ontology, sample_cim_graph

LINE_URI = "http://grid/Line_1"
TERM_1_URI = "http://grid/Term_1"
TERM_2_URI = "http://grid/Term_2"
R = f"{CIM}Conductor.r"
NAME = f"{CIM}IdentifiedObject.name"


@pytest.fixture
def store() -> RecordingRDFStore:
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    return RecordingRDFStore(graph)


@pytest.fixture
def make_repo(store, clock):
    def _make(policy: CachePolicy | None = None, **kwargs) -> CIMRepository:
        return CIMRepository(
            store, default_namespace=CIM, cache_policy=policy, clock=clock, **kwargs
        )

    return _make


@pytest.fixture
def repo(make_repo) -> CIMRepository:
    """Line resistance lives ten seconds; everything else for ever."""
    return make_repo(CachePolicy({L.ACLineSegment.r: 10}))


# ======================================================
# Wiring
# ======================================================


def test_a_repository_defaults_to_a_policy_that_never_expires(store):
    repo = CIMRepository(store)

    assert isinstance(repo.cache_policy, CachePolicy)
    assert not repo.cache_policy.active


def test_the_default_policy_is_read_from_the_environment(store, monkeypatch):
    monkeypatch.setenv("LAZYCIM_CACHE_TTL", "5")

    assert CIMRepository(store).cache_policy.default == 5


def test_a_policy_of_the_wrong_type_is_rejected(store):
    with pytest.raises(TypeError):
        CIMRepository(store, cache_policy={L.ACLineSegment: 1})
    repo = CIMRepository(store)
    with pytest.raises(TypeError):
        repo.cache_policy = 10


def test_loaded_objects_are_stamped_with_the_repository_clock(repo, clock):
    line = repo.from_uri(LINE_URI)

    assert line._fetched_at == clock.now


def test_without_a_policy_nothing_expires(make_repo, store, clock):
    repo = make_repo()
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, R, 0.07)
    clock.advance(10**9)

    with repo.measure() as work:
        assert line.r == 0.052

    assert work.queries == 0


# ======================================================
# Reading a field
# ======================================================


def test_reading_a_fresh_field_costs_no_query(repo, clock):
    line = repo.from_uri(LINE_URI)
    clock.advance(9.9)

    with repo.measure() as work:
        line.r

    assert work.queries == 0


def test_reading_an_expired_field_refetches_the_object(repo, store, clock):
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, R, 0.07)
    clock.advance(10)

    with repo.measure() as work:
        assert line.r == 0.07

    assert work.queries == 2
    assert work.by_kind["refresh"] == 2
    assert work.objects_expired == 1
    assert work.objects_refreshed == 1


def test_reading_a_never_expiring_field_does_not_refetch_when_another_expired(
    repo, clock
):
    line = repo.from_uri(LINE_URI)
    clock.advance(60)

    with repo.measure() as work:
        line.x
        line.name

    assert work.queries == 0


def test_a_refetch_restamps_every_field(repo, clock):
    line = repo.from_uri(LINE_URI)
    clock.advance(10)
    line.r
    clock.advance(5)

    with repo.measure() as work:
        line.r

    assert work.queries == 0


def test_a_field_with_ttl_zero_is_refetched_on_every_read(make_repo):
    repo = make_repo(CachePolicy({L.ACLineSegment.r: 0}))
    line = repo.from_uri(LINE_URI)

    with repo.measure() as work:
        line.r
        line.r

    assert work.queries == 4


def test_fuzzy_attribute_names_honour_expiry(repo, store, clock):
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, R, 0.07)
    clock.advance(10)

    assert line.R == 0.07


def test_a_class_rule_covers_inherited_fields(make_repo, store, clock):
    repo = make_repo(CachePolicy({L.IdentifiedObject: 10}))
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, NAME, "RENAMED")
    clock.advance(10)

    assert line.name == "RENAMED"


def test_writing_an_expired_field_refreshes_its_old_value_first(
    make_repo, store, clock
):
    """The change records what the store holds now, so commit replaces it."""
    repo = make_repo(CachePolicy({L.ACLineSegment.name: 10}))
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, NAME, "OTHER")
    clock.advance(10)

    line.name = "EDITED"

    assert repo.status().modified[LINE_URI]["name"] == ("OTHER", "EDITED")


def test_expiry_never_recurses_during_a_refresh(make_repo):
    repo = make_repo(CachePolicy(default=0))
    line = repo.from_uri(LINE_URI)

    with repo.measure() as work:
        line.r

    assert work.queries == 2


def test_equality_and_repr_never_refetch(make_repo):
    repo = make_repo(CachePolicy(default=0))
    line = repo.from_uri(LINE_URI)
    again = repo.from_uri(LINE_URI)

    with repo.measure() as work:
        assert line == again
        repr(line)
        line.mRID
        line.uri

    assert work.queries == 0


def test_a_new_object_is_never_refreshed_before_commit(make_repo, clock):
    repo = make_repo(CachePolicy(default=0))
    created = repo.L.ACLineSegment(name="NEW LINE")

    with repo.measure() as work:
        created.name

    assert work.queries == 0


def test_a_committed_new_object_starts_expiring(make_repo, clock):
    repo = make_repo(CachePolicy({L.ACLineSegment.r: 10}))
    created = repo.L.ACLineSegment(name="NEW LINE", r=1.5)
    repo.commit()
    clock.advance(10)

    with repo.measure() as work:
        assert created.r == 1.5

    assert work.by_kind["refresh"] == 2


def test_an_object_deleted_in_the_store_raises_when_its_field_expires(
    repo, store, clock
):
    line = repo.from_uri(LINE_URI)
    store.graph.remove((URIRef(LINE_URI), None, None))
    clock.advance(10)

    with pytest.raises(ObjectDeletedError):
        line.r


# ======================================================
# Relationships
# ======================================================


def test_an_expired_reference_is_re_read(make_repo, store, clock):
    repo = make_repo(CachePolicy({"Terminal.ConnectivityNode": 10}))
    terminal = repo.from_uri(TERM_1_URI)
    set_literal(
        store, TERM_1_URI, f"{CIM}Terminal.ConnectivityNode", "http://grid/CN_2"
    )
    clock.advance(10)

    assert terminal.ConnectivityNode.uri == "http://grid/CN_2"


def test_a_reverse_collection_follows_its_forward_predicate_rule(
    make_repo, store, clock
):
    repo = make_repo(CachePolicy({"Terminal.ConductingEquipment": 10}))
    line = repo.from_uri(LINE_URI)
    store.add_triple("http://grid/Term_3", RDF_TYPE, f"{CIM}Terminal")
    store.add_triple(
        "http://grid/Term_3", f"{CIM}Terminal.ConductingEquipment", LINE_URI
    )
    clock.advance(10)

    assert len(line.Terminals) == 3


def test_a_class_rule_on_the_owner_leaves_its_reverse_collections_alone(
    make_repo, clock
):
    """``line.Terminals`` is made of Terminal statements, so Terminal rules apply."""
    repo = make_repo(CachePolicy({L.ACLineSegment: 10}))
    line = repo.from_uri(LINE_URI)
    clock.advance(10)

    with repo.measure() as work:
        line.Terminals

    assert work.queries == 0


def test_a_field_token_names_a_reverse_collection_on_its_owner(make_repo, store, clock):
    repo = make_repo(CachePolicy({L.ACLineSegment.Terminals: 10}))
    line = repo.from_uri(LINE_URI)
    clock.advance(10)

    with repo.measure() as work:
        line.Terminals

    assert work.by_kind["refresh"] == 2


# ======================================================
# Changing the policy and the caches
# ======================================================


def test_changing_the_policy_applies_to_already_loaded_objects(make_repo, store, clock):
    repo = make_repo()
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, R, 0.07)

    repo.cache_policy = CachePolicy({L.ACLineSegment.r: 10})
    clock.advance(10)

    assert line.r == 0.07


def test_an_inactive_policy_stops_expiry(repo, clock):
    line = repo.from_uri(LINE_URI)
    repo.cache_policy = CachePolicy()
    clock.advance(60)

    with repo.measure() as work:
        line.r

    assert work.queries == 0


def test_an_object_evicted_by_invalidate_caches_still_refreshes_and_is_recached(
    repo, store, clock
):
    line = repo.from_uri(LINE_URI)
    repo.invalidate_caches()
    set_literal(store, LINE_URI, R, 0.07)
    clock.advance(10)

    assert line.r == 0.07
    assert repo.object_cache[LINE_URI] is line


def test_ttls_are_resolved_again_after_the_ontology_is_invalidated(repo, store, clock):
    line = repo.from_uri(LINE_URI)
    repo.invalidate_caches(ontology=True, instances=False)
    set_literal(store, LINE_URI, R, 0.07)
    clock.advance(10)

    assert line.r == 0.07


# ======================================================
# Batches
# ======================================================


def test_prefetch_refreshes_expired_cached_objects_with_the_missing_ones(
    repo, store, clock
):
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, R, 0.07)
    clock.advance(10)

    with repo.measure() as work:
        repo.prefetch([LINE_URI, TERM_1_URI])

    # One mixed batch; the rest is first-time schema discovery for Terminal.
    assert work.by_kind["instance"] == 2
    assert work.by_kind["refresh"] == 0
    assert work.objects_refreshed == 1
    with repo.measure() as work:
        assert line.r == 0.07
    assert work.queries == 0


def test_prefetch_leaves_fresh_cached_objects_alone(repo, clock):
    repo.from_uri(LINE_URI)
    clock.advance(9)

    with repo.measure() as work:
        repo.prefetch([LINE_URI])

    assert work.queries == 0


def test_query_all_refreshes_expired_results_in_the_same_batch(repo, store, clock):
    (line,) = repo.query(L.ACLineSegment).all()
    set_literal(store, LINE_URI, R, 0.07)
    clock.advance(10)

    with repo.measure() as work:
        (again,) = repo.query(L.ACLineSegment).all()
        assert again.r == 0.07

    assert again is line
    assert work.by_kind["plan"] == 1
    assert work.by_kind["refresh"] == 2
    assert work.queries == 3


def test_query_first_refreshes_an_expired_result(repo, store, clock):
    line = repo.query(L.ACLineSegment).first()
    set_literal(store, LINE_URI, R, 0.07)
    clock.advance(10)

    with repo.measure() as work:
        assert repo.query(L.ACLineSegment).first() is line

    assert work.by_kind["refresh"] == 2


def test_iterating_a_lazy_list_refreshes_expired_members_a_chunk_at_a_time(
    make_repo, store, clock
):
    repo = make_repo(CachePolicy({L.Terminal.name: 10}))
    line = repo.from_uri(LINE_URI)
    line.Terminals.load()
    set_literal(store, TERM_1_URI, NAME, "RENAMED")
    clock.advance(10)

    with repo.measure() as work:
        names = [terminal.name for terminal in line.Terminals]

    assert names == ["RENAMED", "Line1_T2"]
    assert work.queries == 2


def test_a_partially_resolved_lazy_list_refreshes_only_stale_members(make_repo, clock):
    repo = make_repo(CachePolicy({L.Terminal.name: 10}))
    terminals = repo.from_uri(LINE_URI).Terminals
    terminals[0]
    clock.advance(5)
    terminals[1]
    clock.advance(5)

    with repo.measure() as work:
        list(terminals)

    assert work.objects_refreshed == 1


def test_reading_an_expired_field_refreshes_its_fetch_siblings_together(
    make_repo, clock
):
    """A loop over a result list costs one batch after expiry, not one per item."""
    repo = make_repo(CachePolicy({L.Terminal.name: 10}))
    first, second = repo.from_uris([TERM_1_URI, TERM_2_URI])
    clock.advance(10)

    with repo.measure() as work:
        first.name
        second.name

    assert work.queries == 2
    assert work.objects_refreshed == 2


def test_siblings_whose_field_is_still_fresh_are_left_alone(make_repo, clock):
    repo = make_repo(CachePolicy({L.Terminal.name: 10}))
    first, second = repo.from_uris([TERM_1_URI, TERM_2_URI])
    clock.advance(5)
    repo.refresh(second)
    clock.advance(5)

    with repo.measure() as work:
        first.name

    assert work.objects_refreshed == 1


def test_automatic_dataframe_projection_shows_refreshed_values(repo, store, clock):
    repo.query(L.ACLineSegment).to_dataframe()
    set_literal(store, LINE_URI, R, 0.07)
    clock.advance(10)

    frame = repo.query(L.ACLineSegment).to_dataframe()

    assert frame["r"].tolist() == [0.07]


def test_column_dataframe_projection_shows_refreshed_values(repo, store, clock):
    from lazycim import F

    repo.query(L.ACLineSegment).to_dataframe(r=F.r)
    set_literal(store, LINE_URI, R, 0.07)
    clock.advance(10)

    frame = repo.query(L.ACLineSegment).to_dataframe(r=F.r)

    assert frame["r"].tolist() == [0.07]


# ======================================================
# Forcing expiry
# ======================================================


def test_expire_an_object_refetches_it_on_its_next_read(make_repo, store):
    repo = make_repo()
    line = repo.from_uri(LINE_URI)
    set_literal(store, LINE_URI, NAME, "RENAMED")

    repo.expire(line)

    assert line.name == "RENAMED"


def test_an_expired_object_reverts_to_its_class_ttls_after_refresh(make_repo):
    repo = make_repo()
    line = repo.from_uri(LINE_URI)
    repo.expire(line)
    line.name

    with repo.measure() as work:
        line.name

    assert work.queries == 0


def test_expire_a_class_includes_its_subclasses(make_repo, store):
    repo = make_repo()
    line = repo.from_uri(LINE_URI)
    terminal = repo.from_uri(TERM_1_URI)
    set_literal(store, LINE_URI, NAME, "RENAMED")

    repo.expire(L.Equipment)

    with repo.measure() as work:
        terminal.name
    assert work.queries == 0
    assert line.name == "RENAMED"


def test_expire_a_field_only_marks_that_field(make_repo):
    repo = make_repo()
    line = repo.from_uri(LINE_URI)

    repo.expire(L.ACLineSegment.r)

    with repo.measure() as work:
        line.x
    assert work.queries == 0
    with repo.measure() as work:
        line.r
    assert work.queries == 2


def test_expire_everything_spares_pending_work(make_repo, store):
    repo = make_repo()
    line = repo.from_uri(LINE_URI)
    created = repo.L.ACLineSegment(name="NEW LINE")
    set_literal(store, LINE_URI, NAME, "RENAMED")

    repo.expire()

    with repo.measure() as work:
        created.name
    assert work.queries == 0
    assert line.name == "RENAMED"


def test_expire_rejects_what_it_cannot_expire(make_repo):
    with pytest.raises(TypeError):
        make_repo().expire("ACLineSegment")


def test_an_expired_object_is_refreshed_by_the_next_batch(make_repo):
    repo = make_repo()
    repo.from_uri(LINE_URI)
    repo.expire()

    with repo.measure() as work:
        repo.query(L.ACLineSegment).all()

    assert work.by_kind["refresh"] == 2


def test_a_custom_clock_that_goes_backwards_never_expires_early(make_repo):
    """Monotonic clocks cannot go back, but a hand-made one might."""
    clock = FakeClock(100)
    repo = CIMRepository(
        RecordingRDFStore(sample_cim_graph()),
        cache_policy=CachePolicy(default=10),
        clock=clock,
    )
    line = repo.from_uri(LINE_URI)
    clock.advance(-50)

    with repo.measure() as work:
        line.r

    assert work.queries == 0
