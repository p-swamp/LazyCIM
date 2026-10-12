"""Unit tests for the backend work counters."""

import pytest

from lazycim import CIMRepository, L
from lazycim.stats import QUERY_KINDS, QueryStats

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import CIM, sample_cim_graph

LINE_URI = "http://grid/Line_1"


@pytest.fixture
def repo() -> CIMRepository:
    return CIMRepository(RecordingRDFStore(sample_cim_graph()))


# ======================================================
# QueryStats
# ======================================================


def test_a_new_snapshot_is_empty():
    stats = QueryStats()

    assert stats.queries == 0
    assert stats.rows == 0
    assert stats.write_calls == 0
    assert stats.by_kind == {}


def test_recording_queries_and_writes():
    stats = QueryStats()

    stats.record_query("instance", rows=3, seconds=0.5)
    stats.record_query("instance", rows=1, seconds=0.25)
    stats.record_write(written=2)
    stats.record_write(removed=1)

    assert stats.queries == 2
    assert stats.rows == 4
    assert stats.seconds == pytest.approx(0.75)
    assert stats.by_kind["instance"] == 2
    assert stats.write_calls == 2
    assert stats.triples_written == 2
    assert stats.triples_removed == 1


def test_subtraction_yields_the_work_in_between():
    before = QueryStats()
    before.record_query("ontology", 1, 0.5)
    before.record_write(written=2, removed=1)

    after = before.copy()
    after.record_query("instance", 4, 0.25)
    after.record_write(written=3)
    after.record_write(removed=4)

    delta = after - before

    assert delta.queries == 1
    assert delta.rows == 4
    assert delta.seconds == pytest.approx(0.25)
    assert delta.by_kind == {"instance": 1}
    assert delta.write_calls == 2
    assert delta.triples_written == 3
    assert delta.triples_removed == 4


def test_subtraction_rejects_other_types():
    assert QueryStats().__sub__(object()) is NotImplemented


def test_a_copy_is_independent():
    stats = QueryStats()
    stats.record_query("plan", 1, 0.0)

    snapshot = stats.copy()
    stats.record_query("plan", 1, 0.0)

    assert snapshot.queries == 1
    assert snapshot.by_kind["plan"] == 1
    assert stats.queries == 2


def test_reset_zeroes_every_counter():
    stats = QueryStats()
    stats.record_query("plan", 5, 1.0)
    stats.record_write(written=2, removed=1)

    stats.reset()

    assert stats.queries == 0
    assert stats.rows == 0
    assert stats.seconds == 0.0
    assert stats.by_kind == {}
    assert stats.write_calls == 0
    assert stats.triples_written == 0
    assert stats.triples_removed == 0


def test_repr_summarizes_the_counters():
    stats = QueryStats()
    stats.record_query("instance", 2, 0.5)

    stats.record_query("catalog", 1, 0.25)
    stats.record_write(written=1)

    assert repr(stats) == (
        "QueryStats(queries=2, rows=3, seconds=0.750, writes=1, catalog=1, instance=1)"
    )


def test_repr_omits_kinds_when_nothing_was_recorded():
    assert (
        repr(QueryStats()) == "QueryStats(queries=0, rows=0, seconds=0.000, writes=0)"
    )


# ======================================================
# Cache counters
# ======================================================


def test_cache_counters_start_at_zero():
    stats = QueryStats()

    assert stats.cache_hits == 0
    assert stats.objects_expired == 0
    assert stats.objects_refreshed == 0
    assert stats.objects_evicted == 0


def test_cache_counters_are_subtracted_copied_and_reset():
    stats = QueryStats(cache_hits=5, objects_expired=4, objects_refreshed=3)
    before = stats.copy()
    stats.cache_hits += 2
    stats.objects_evicted += 1

    delta = stats - before

    assert before.cache_hits == 5
    assert (delta.cache_hits, delta.objects_evicted, delta.objects_refreshed) == (
        2,
        1,
        0,
    )
    stats.reset()
    assert (stats.cache_hits, stats.objects_expired, stats.objects_evicted) == (
        0,
        0,
        0,
    )


def test_refresh_is_a_query_kind():
    assert "refresh" in QUERY_KINDS


def test_repr_mentions_refreshes_only_when_there_were_some():
    assert "refreshed" not in repr(QueryStats())
    assert "refreshed=2" in repr(QueryStats(objects_refreshed=2))


# ======================================================
# Repository integration
# ======================================================


def test_the_repository_counts_its_queries(repo):
    repo.from_uri(LINE_URI)

    assert repo.stats.queries > 0
    assert repo.stats.rows > 0


def test_reset_stats_clears_the_counters(repo):
    repo.from_uri(LINE_URI)

    repo.reset_stats()

    assert repo.stats.queries == 0


def test_measure_reports_only_the_work_inside_the_block(repo):
    repo.from_uri(LINE_URI)  # Warm the caches; must not be counted below.

    with repo.measure() as work:
        repo.from_uri("http://grid/Loc_1")

    assert work.queries > 0
    assert work.queries < repo.stats.queries


def test_measure_reports_nothing_for_a_cached_read(repo):
    repo.from_uri(LINE_URI)

    with repo.measure() as work:
        repo.from_uri(LINE_URI)

    assert work.queries == 0


def test_measure_still_reports_when_the_block_raises(repo):
    with pytest.raises(ValueError), repo.measure() as work:
        repo.from_mRID("NO SUCH MRID")

    assert work.queries > 0


def test_queries_are_attributed_to_a_kind(repo):
    repo.query(L.ACLineSegments, namespace=CIM).count()

    assert repo.stats.by_kind["plan"] >= 1


def test_instance_and_ontology_work_are_counted_separately(repo):
    with repo.measure() as work:
        repo.from_uri(LINE_URI)

    assert work.by_kind["instance"] >= 1
    assert set(work.by_kind) <= {
        "ontology",
        "instance",
        "plan",
        "catalog",
        "lookup",
        "other",
    }


def test_an_unattributed_query_falls_back_to_other(repo):
    repo._query("SELECT ?s WHERE { ?s ?p ?o } LIMIT 1")

    assert repo.stats.by_kind["other"] == 1
