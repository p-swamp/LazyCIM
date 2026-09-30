"""Profile rules end to end, over the mini CGMES exchange.

The mini exchange has one line whose ``r`` and ``name`` come from EQ and whose
``inService`` comes from SSH. With each vocabulary in a named graph of its own
the repository reads the profile index from the store; with the vocabularies
merged it needs the files.
"""

import warnings

import pytest

from lazycim import CachePolicy, CIMRepository, L, ProfileIndex

from ..conftest import RecordingRDFStore
from ..fixtures.cgmes_mini import CIM, INSTANCE_FILES, VOCABULARY_FILES
from ..fixtures.graphs import graph_from_cimxml_files, vocabulary_dataset


def dataset_store() -> RecordingRDFStore:
    """Instances in the default graph, one named graph per vocabulary."""
    instances = graph_from_cimxml_files([str(path) for path in INSTANCE_FILES])
    return RecordingRDFStore(vocabulary_dataset(instances, VOCABULARY_FILES))


def merged_store() -> RecordingRDFStore:
    """Instances and vocabularies all in one graph, as a plain file load gives."""
    graph = graph_from_cimxml_files([str(path) for path in INSTANCE_FILES])
    for path in VOCABULARY_FILES:
        graph.parse(path, format="xml")
    return RecordingRDFStore(graph)


def named_graph_queries(store: RecordingRDFStore) -> int:
    return sum("GRAPH ?g" in query for query in store.queries)


@pytest.fixture
def make_repo(clock):
    def _make(policy: CachePolicy, store: RecordingRDFStore | None = None):
        store = store or dataset_store()
        repo = CIMRepository(
            store, default_namespace=CIM, cache_policy=policy, clock=clock
        )
        return repo, store

    return _make


def test_ssh_fields_expire_while_eq_fields_do_not(make_repo, clock):
    repo, _store = make_repo(CachePolicy({"SSH": 10}))
    line = repo.query(L.ACLineSegment).first()
    clock.advance(10)

    with repo.measure() as work:
        line.r
        line.name
    assert work.queries == 0

    with repo.measure() as work:
        assert line.inService is True
    assert work.by_kind["refresh"] == 2


def test_identified_object_name_follows_its_eq_home_not_the_other_profiles(
    make_repo, clock
):
    """``name`` is declared by EQ and TP; a TP rule must not make it volatile."""
    repo, _store = make_repo(CachePolicy({"TP": 1}))
    line = repo.query(L.ACLineSegment).first()
    clock.advance(1)

    with repo.measure() as work:
        line.name

    assert work.queries == 0


def test_the_profile_index_is_read_from_the_store_once(make_repo):
    repo, store = make_repo(CachePolicy({"SSH": 10}))

    repo.query(L.ACLineSegment).all()
    repo.query(L.Terminal).all()
    repo.query(L.Breaker).all()

    assert named_graph_queries(store) == 2


def test_a_policy_without_profile_rules_never_reads_vocabularies(make_repo):
    repo, store = make_repo(CachePolicy({L.ACLineSegment: 10}, default=60))

    repo.query(L.ACLineSegment).all()
    repo.query(L.Terminal).all()

    assert named_graph_queries(store) == 0


def test_a_store_without_vocabulary_graphs_warns_once_and_nothing_matches(
    make_repo, clock
):
    repo, _store = make_repo(CachePolicy({"SSH": 10}), merged_store())

    with pytest.warns(UserWarning, match="named graph"):
        line = repo.query(L.ACLineSegment).first()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        repo.query(L.Terminal).all()
    clock.advance(10)

    with repo.measure() as work:
        line.inService
    assert work.queries == 0


def test_an_index_from_local_files_works_over_a_merged_default_graph(make_repo, clock):
    policy = CachePolicy(
        {"SSH": 10}, profile_index=ProfileIndex.from_files(*VOCABULARY_FILES)
    )
    repo, store = make_repo(policy, merged_store())
    line = repo.query(L.ACLineSegment).first()
    clock.advance(10)

    with repo.measure() as work:
        line.inService

    assert work.by_kind["refresh"] == 2
    assert named_graph_queries(store) == 0


def test_expire_a_profile_only_marks_its_fields(make_repo):
    repo, _store = make_repo(CachePolicy())
    line = repo.query(L.ACLineSegment).first()

    repo.expire(profile="SSH")

    with repo.measure() as work:
        line.r
    assert work.queries == 0
    with repo.measure() as work:
        line.inService
    assert work.by_kind["refresh"] == 2


def test_expiring_by_profile_without_profile_rules_does_not_warn(make_repo):
    """The warning is about rules that can never match; there are none here."""
    repo, _store = make_repo(CachePolicy(), merged_store())
    repo.query(L.ACLineSegment).first()

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        repo.expire(profile="SSH")


def test_the_realtime_preset_leaves_equipment_alone(make_repo, clock):
    repo, _store = make_repo(CachePolicy.cgmes_realtime())
    line = repo.query(L.ACLineSegment).first()
    clock.advance(3600)

    with repo.measure() as work:
        line.r
        line.x
        line.name
    assert work.queries == 0

    with repo.measure() as work:
        line.inService
    assert work.by_kind["refresh"] == 2
