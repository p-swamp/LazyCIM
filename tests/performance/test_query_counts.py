"""Characterization of how many SPARQL queries each operation costs.

These tests record today's cost so the batching work can be measured against
it. They assert the *slope* -- how many extra queries each additional object
costs -- rather than an absolute count, because the slope is what actually
matters over a network and it does not move when a fixture gains a triple or
the ontology warm-up changes.

Every assertion here is expected to be tightened as the batching work lands;
each one names the step that will tighten it.
"""

import pytest

from lazycim import F, L

from ..fixtures.graphs import CIM

SMALL = 4
LARGE = 24


def slope(cost_small: int, cost_large: int) -> float:
    """Extra queries per additional line, between the two fixture sizes."""
    return (cost_large - cost_small) / (LARGE - SMALL)


def measure(synthetic_repository, n_lines, operation, *, warm: bool = True) -> int:
    """Run ``operation`` against a repository of ``n_lines`` and count queries.

    With ``warm``, the ontology and predicate caches are primed first, so the
    result isolates the per-object cost from one-off discovery.
    """
    repo, store = synthetic_repository(n_lines, default_namespace=CIM)
    if warm:
        repo.query(L.ACLineSegments).count()
        repo._predicates_for(CIM, "name")
    store.reset_counts()
    operation(repo)
    return store.query_count


# ======================================================
# Materialization
# ======================================================


def test_all_costs_the_same_at_any_size(synthetic_repository):
    """The load-bearing assertion: materializing a query is flat in row count.

    It used to cost three queries per object. Comparing two very different
    graph sizes states the property itself rather than a magic number, so the
    test cannot quietly pass again if batching regresses.
    """
    small = measure(
        synthetic_repository, SMALL, lambda r: r.query(L.ACLineSegments).all()
    )
    large = measure(
        synthetic_repository, LARGE, lambda r: r.query(L.ACLineSegments).all()
    )

    assert slope(small, large) == 0.0
    assert small == large


def test_loading_one_at_a_time_costs_two_queries_per_object(synthetic_repository):
    """Forward and reverse. rdf:type now rides along on the forward query.

    Loading objects individually is inherently per-object; `from_uris` is the
    batched path.
    """

    def load_each(repo):
        for index in range(SMALL):
            repo.from_uri(f"http://grid/line-{index}")

    def load_each_large(repo):
        for index in range(LARGE):
            repo.from_uri(f"http://grid/line-{index}")

    small = measure(synthetic_repository, SMALL, load_each)
    large = measure(synthetic_repository, LARGE, load_each_large)

    assert slope(small, large) == pytest.approx(2.0, abs=0.5)


def test_lazy_list_load_is_one_batch(synthetic_repository):
    """A collection loads in one batch regardless of its size."""
    repo, store = synthetic_repository(SMALL, default_namespace=CIM)
    # Warm the Terminal class on a different line, so the measurement below is
    # per-element cost rather than one-off ontology discovery.
    repo.from_mRID("LINE-1").Terminals.load()

    line = repo.from_mRID("LINE-0")
    store.reset_counts()
    line.Terminals.load()

    # One forward and one reverse query, however many terminals there are.
    assert store.query_count == 2


# ======================================================
# DataFrames
# ======================================================


def test_dataframe_cost_is_the_same_at_any_size(synthetic_repository):
    """A projection across a relationship costs the same at 4 rows and at 24.

    This was the worst path in the library at roughly 15 queries per row.
    """

    def build(repo):
        repo.query(L.ACLineSegments).to_dataframe(
            name=F.name,
            node=F.Terminals.ConnectivityNode.name,
        )

    small = measure(synthetic_repository, SMALL, build)
    large = measure(synthetic_repository, LARGE, build)

    assert slope(small, large) == 0.0
    assert small == large


def test_automatic_dataframe_cost_is_the_same_at_any_size(synthetic_repository):
    """The automatic projection is flat too, though it discovers its columns
    from the data rather than from a declared path."""

    def build(repo):
        repo.query(L.ACLineSegments).to_dataframe(depth=0)

    small = measure(synthetic_repository, SMALL, build)
    large = measure(synthetic_repository, LARGE, build)

    assert slope(small, large) == 0.0
    assert small == large


# ======================================================
# Already flat
# ======================================================


def test_count_is_a_single_query_at_any_size(synthetic_repository):
    """count() is already aggregate-only; this must not regress."""
    for n_lines in (SMALL, LARGE):
        repo, store = synthetic_repository(n_lines, default_namespace=CIM)
        store.reset_counts()

        repo.query(L.ACLineSegments).count()

        assert store.query_count == 1


def test_exists_is_a_single_query_at_any_size(synthetic_repository):
    for n_lines in (SMALL, LARGE):
        repo, store = synthetic_repository(n_lines, default_namespace=CIM)
        store.reset_counts()

        assert repo.query(L.ACLineSegments).exists() is True
        assert store.query_count == 1


def test_first_does_not_pay_for_the_rows_it_skips(synthetic_repository):
    """first() applies LIMIT 1, so only one object is ever materialized."""
    small = measure(
        synthetic_repository, SMALL, lambda r: r.query(L.ACLineSegments).first()
    )
    large = measure(
        synthetic_repository, LARGE, lambda r: r.query(L.ACLineSegments).first()
    )

    assert small == large


def test_a_cached_object_costs_nothing(synthetic_repository):
    repo, store = synthetic_repository(SMALL, default_namespace=CIM)
    repo.from_uri("http://grid/line-0")
    store.reset_counts()

    repo.from_uri("http://grid/line-0")

    assert store.query_count == 0


# ======================================================
# Ontology discovery
# ======================================================


def test_ontology_discovery_is_repeated_for_every_new_class(synthetic_repository):
    """B1 and B3 must collapse this to a bounded, one-off cost."""
    repo, store = synthetic_repository(SMALL, default_namespace=CIM)
    repo.from_uri("http://grid/line-0")
    store.reset_counts()

    # A class not seen yet re-runs the whole subClassOf/domain walk.
    repo.from_uri("http://grid/terminal-0-0")

    assert store.query_count > 3


def test_touching_an_absent_collection_costs_queries(synthetic_repository):
    """_resolve_empty_collection runs a range query per ontology predicate.

    B3 must make repeated access free by caching the resolution outcome.
    """
    repo, store = synthetic_repository(SMALL, default_namespace=CIM)
    node = repo.from_mRID("CN-0-0")
    store.reset_counts()

    for _ in range(3):
        with pytest.raises(AttributeError):
            node.Analogs

    assert store.query_count > 0


def test_a_second_object_of_a_known_class_costs_no_ontology_queries(
    synthetic_repository,
):
    """Schema discovery happens once per class, not once per object.

    Before the inheritance chain was memoized, every object re-walked the
    whole rdfs:subClassOf hierarchy of its class.
    """
    repo, _store = synthetic_repository(SMALL, default_namespace=CIM)
    repo.from_uri("http://grid/line-0")

    with repo.measure() as work:
        repo.from_uri("http://grid/line-1")

    assert work.by_kind["ontology"] == 0
    assert work.queries > 0  # It still costs instance queries -- tightened by B4.


def test_resolving_a_deep_hierarchy_is_bounded(synthetic_repository):
    """The ontology cost of a class is paid once, however often it is asked for."""
    repo, _store = synthetic_repository(SMALL, default_namespace=CIM)
    repo.from_uri("http://grid/line-0")

    with repo.measure() as work:
        for _ in range(20):
            repo._inheritance_chain(f"{CIM}ACLineSegment")
            repo._get_schema(f"{CIM}ACLineSegment")

    assert work.queries == 0
