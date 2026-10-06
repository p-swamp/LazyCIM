"""Unit tests for batched instance loading.

Loading N objects should cost a bounded number of queries, not a multiple of
N. Over a remote store that difference is the whole user experience, so these
tests assert query counts alongside the values.
"""

import pytest

from lazycim import CIMRepository
from lazycim.lazy import LazyList, LazyObject

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import CIM, sample_cim_graph, synthetic_cim_graph

LINE_URI = "http://grid/Line_1"


@pytest.fixture
def sample():
    store = RecordingRDFStore(sample_cim_graph())
    return CIMRepository(store), store


@pytest.fixture
def synthetic():
    def _make(n_lines: int, **kwargs):
        store = RecordingRDFStore(synthetic_cim_graph(n_lines))
        return CIMRepository(store, default_namespace=CIM, **kwargs), store

    return _make


# ======================================================
# from_uri
# ======================================================


def test_loading_one_object_costs_two_queries(synthetic):
    """Forward and reverse. rdf:type rides along on the forward query."""
    repo, _store = synthetic(4)
    repo.from_uri("http://grid/line-0")  # Warm the ontology.

    with repo.measure() as work:
        repo.from_uri("http://grid/line-1")

    assert work.by_kind["instance"] == 2


def test_the_loaded_object_is_unchanged_by_batching(sample):
    repo, _store = sample

    line = repo.from_uri(LINE_URI)

    assert line.mRID == "LINE-NIDAROS-STJORDAL"
    assert type(line).__name__ == "ACLineSegment"
    assert line.r == 0.052
    assert isinstance(line.Location, LazyObject)
    assert isinstance(line.Terminals, LazyList)
    assert len(line.Terminals) == 2


def test_rdf_type_is_not_exposed_as_a_field(sample):
    """The type rides along on the forward query but is not an attribute."""
    repo, _store = sample

    line = repo.from_uri(LINE_URI)

    assert "type" not in line.model_dump()
    assert line._rdf_type == f"{CIM}ACLineSegment"


# ======================================================
# from_uris and prefetch
# ======================================================


def test_loading_many_objects_costs_two_queries(synthetic):
    repo, _store = synthetic(24)
    uris = [f"http://grid/line-{index}" for index in range(24)]
    repo.from_uri("http://grid/line-0")  # Warm the ontology.
    repo.invalidate_caches(ontology=False)

    with repo.measure() as work:
        objects = repo.from_uris(uris)

    assert len(objects) == 24
    assert work.by_kind["instance"] == 2


def test_from_uris_returns_objects_in_the_requested_order(synthetic):
    repo, _store = synthetic(6)
    uris = [f"http://grid/line-{index}" for index in (4, 1, 5, 0)]

    objects = repo.from_uris(uris)

    assert [obj.uri for obj in objects] == uris


def test_batched_objects_match_one_by_one_loading(synthetic):
    """Batching must not change a single field of the result."""
    repo_a, _ = synthetic(6)
    repo_b, _ = synthetic(6)
    uris = [f"http://grid/line-{index}" for index in range(6)]

    batched = repo_a.from_uris(uris)
    one_by_one = [repo_b.from_uri(uri) for uri in uris]

    for left, right in zip(batched, one_by_one, strict=True):
        assert type(left).__name__ == type(right).__name__
        assert left.model_dump() == right.model_dump()


def test_prefetch_is_idempotent(synthetic):
    repo, _store = synthetic(6)
    uris = [f"http://grid/line-{index}" for index in range(6)]
    repo.prefetch(uris)

    with repo.measure() as work:
        repo.prefetch(uris)

    assert work.queries == 0


def test_prefetch_skips_already_cached_objects(synthetic):
    repo, _store = synthetic(6)
    first = repo.from_uri("http://grid/line-0")

    repo.prefetch([f"http://grid/line-{index}" for index in range(6)])

    assert repo.from_uri("http://grid/line-0") is first


def test_prefetch_does_not_clobber_pending_modifications(synthetic):
    """A reload would silently discard uncommitted edits."""
    repo, _store = synthetic(6)
    line = repo.from_uri("http://grid/line-0")
    line.name = "EDITED"

    repo.prefetch([f"http://grid/line-{index}" for index in range(6)])

    assert repo.from_uri("http://grid/line-0") is line
    assert line.name == "EDITED"
    assert repo.status().has_changes is True


def test_prefetch_ignores_values_that_are_not_uris(synthetic):
    repo, _store = synthetic(2)

    repo.prefetch(["not a uri", "", "http://grid/line-0"])

    assert repo.object_cache["http://grid/line-0"] is not None


def test_prefetching_nothing_costs_nothing(synthetic):
    repo, _store = synthetic(2)

    with repo.measure() as work:
        repo.prefetch([])

    assert work.queries == 0


def test_a_uri_with_no_triples_still_materializes(synthetic):
    """A missing resource must not be silently dropped from a batch."""
    repo, _store = synthetic(2)

    objects = repo.from_uris(["http://grid/line-0", "http://grid/does-not-exist"])

    assert len(objects) == 2
    assert objects[1].uri == "http://grid/does-not-exist"


def test_duplicate_uris_are_fetched_once(synthetic):
    repo, _store = synthetic(4)

    with repo.measure() as work:
        objects = repo.from_uris(["http://grid/line-0"] * 5)

    assert len({id(obj) for obj in objects}) == 1
    assert work.by_kind["instance"] == 2


# ======================================================
# Chunking
# ======================================================


def test_a_batch_is_chunked(synthetic):
    """A VALUES block cannot grow without bound, so large batches split."""
    repo, _store = synthetic(20, batch_size=5)
    uris = [f"http://grid/line-{index}" for index in range(20)]
    repo.from_uri("http://grid/line-0")
    repo.invalidate_caches(ontology=False)

    with repo.measure() as work:
        repo.from_uris(uris)

    # Four chunks of five, two queries each.
    assert work.by_kind["instance"] == 8


def test_iterating_a_collection_loads_it_a_chunk_at_a_time(synthetic):
    """Five lines in chunks of two cost three batches, not five lookups."""
    repo, _store = synthetic(5, batch_size=2)
    collection = LazyList(repo, [f"http://grid/line-{index}" for index in range(5)])

    with repo.measure() as work:
        items = list(collection)

    assert [item.uri for item in items] == collection._uris
    assert work.by_kind["instance"] == 6


def test_chunking_does_not_change_the_result(synthetic):
    repo_small, _ = synthetic(9, batch_size=2)
    repo_large, _ = synthetic(9, batch_size=100)
    uris = [f"http://grid/line-{index}" for index in range(9)]

    for left, right in zip(
        repo_small.from_uris(uris), repo_large.from_uris(uris), strict=True
    ):
        assert left.model_dump() == right.model_dump()


def test_the_batch_size_is_configurable(synthetic):
    repo, _store = synthetic(2, batch_size=7)

    assert repo.batch_size == 7


def test_an_invalid_batch_size_is_rejected():
    store = RecordingRDFStore(sample_cim_graph())

    with pytest.raises(ValueError, match="batch_size"):
        CIMRepository(store, batch_size=0)


# ======================================================
# Lazy containers
# ======================================================


def test_loading_a_collection_is_one_batch(synthetic):
    repo, _store = synthetic(4)
    repo.from_uri("http://grid/line-0").Terminals.load()  # Warm the classes.
    line = repo.from_uri("http://grid/line-1")

    with repo.measure() as work:
        line.Terminals.load()

    assert len(line.Terminals) == 2
    assert work.by_kind["instance"] == 2


def test_iterating_a_collection_is_batched(synthetic):
    repo, _store = synthetic(4)
    repo.from_uri("http://grid/line-0").Terminals.load()
    line = repo.from_uri("http://grid/line-1")

    with repo.measure() as work:
        names = [terminal.name for terminal in line.Terminals]

    assert len(names) == 2
    assert work.by_kind["instance"] == 2


def test_slicing_a_collection_is_batched(synthetic):
    repo, _store = synthetic(4)
    repo.from_uri("http://grid/line-0").Terminals.load()
    line = repo.from_uri("http://grid/line-1")

    with repo.measure() as work:
        items = line.Terminals[0:2]

    assert len(items) == 2
    assert work.by_kind["instance"] == 2


def test_an_element_read_by_index_still_loads_alone(synthetic):
    """Indexing one element must not drag in the whole collection."""
    repo, _store = synthetic(4)
    repo.from_uri("http://grid/line-0").Terminals.load()
    line = repo.from_uri("http://grid/line-1")
    terminals = line.Terminals

    terminals[0]

    assert terminals.loaded_count == 1


def test_a_collection_reports_its_loaded_state_after_a_batch(synthetic):
    repo, _store = synthetic(4)
    line = repo.from_uri("http://grid/line-0")

    line.Terminals.load()

    assert line.Terminals.is_loaded is True
    assert line.Terminals.loaded_count == 2


# ======================================================
# Queries
# ======================================================


def test_all_materializes_in_one_batch(synthetic):
    repo, _store = synthetic(24)
    repo.from_uri("http://grid/line-0")  # Warm the ontology.
    repo.invalidate_caches(ontology=False)

    from lazycim import L

    with repo.measure() as work:
        lines = repo.query(L.ACLineSegments).all()

    assert len(lines) == 24
    assert work.by_kind["plan"] == 1
    assert work.by_kind["instance"] == 2


def test_all_returns_the_same_objects_as_before(synthetic):
    from lazycim import L

    repo, _store = synthetic(6)

    lines = repo.query(L.ACLineSegments).all()

    assert len(lines) == 6
    assert all(line is repo.from_uri(line.uri) for line in lines)
    assert {line.mRID for line in lines} == {f"LINE-{index}" for index in range(6)}


def test_first_still_loads_a_single_object(synthetic):
    from lazycim import L

    repo, _store = synthetic(24)
    repo.from_uri("http://grid/line-0")
    repo.invalidate_caches(ontology=False)

    with repo.measure() as work:
        line = repo.query(L.ACLineSegments).first()

    assert line is not None
    assert work.by_kind["instance"] == 2


def test_a_graph_with_no_matches_loads_nothing(synthetic):
    from lazycim import F, L

    repo, _store = synthetic(4)

    assert repo.query(L.ACLineSegments).where(F.name == "NOPE").all() == []
