"""Unit tests for batched materialization behind `to_dataframe`.

A projection walks from each matched resource across relationships, and every
hop used to be resolved one object at a time while building the rows. The cost
should depend on how deep the paths go, not on how many rows there are.

The prefetch is advisory: it only warms the cache. Path evaluation is
unchanged, so a miss is still correct -- only slower -- and none of these
tests can pass for the wrong reason without a value assertion failing too.
"""

import pytest

from lazycim import CIMRepository, F, L

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import CIM, synthetic_cim_graph

SMALL = 4
LARGE = 24


@pytest.fixture
def synthetic():
    def _make(n_lines: int, **kwargs):
        store = RecordingRDFStore(synthetic_cim_graph(n_lines))
        repo = CIMRepository(store, default_namespace=CIM, **kwargs)
        # Warm the ontology so the measurement is about row count alone.
        repo.query(L.ACLineSegments).count()
        repo._predicates.named(CIM, "name")
        store.reset_counts()
        return repo, store

    return _make


def cost(synthetic, n_lines: int, build) -> int:
    repo, store = synthetic(n_lines)
    build(repo)
    return store.query_count


# ======================================================
# Cost is flat in the number of rows
# ======================================================


def test_a_scalar_projection_is_flat_in_row_count(synthetic):
    def build(repo):
        return repo.query(L.ACLineSegments).to_dataframe(name=F.name, mrid=F.mRID)

    assert cost(synthetic, SMALL, build) == cost(synthetic, LARGE, build)


def test_a_relationship_projection_is_flat_in_row_count(synthetic):
    """The headline case: one hop across a collection, then a scalar."""

    def build(repo):
        return repo.query(L.ACLineSegments).to_dataframe(
            name=F.name, node=F.Terminals.ConnectivityNode.name
        )

    assert cost(synthetic, SMALL, build) == cost(synthetic, LARGE, build)


def test_a_deep_projection_is_flat_in_row_count(synthetic):
    def build(repo):
        return repo.query(L.ACLineSegments).to_dataframe(
            node=F.Terminals.ConnectivityNode.name,
            point=F.Location.PositionPoints.xPosition,
        )

    assert cost(synthetic, SMALL, build) == cost(synthetic, LARGE, build)


def test_an_automatic_projection_is_flat_in_row_count(synthetic):
    def build(repo):
        return repo.query(L.ACLineSegments).to_dataframe(depth=0)

    assert cost(synthetic, SMALL, build) == cost(synthetic, LARGE, build)


def test_an_automatic_projection_with_depth_is_flat_in_row_count(synthetic):
    def build(repo):
        return repo.query(L.ACLineSegments).Terminals.to_dataframe(depth=1)

    assert cost(synthetic, SMALL, build) == cost(synthetic, LARGE, build)


def test_an_indexed_projection_is_flat_in_row_count(synthetic):
    def build(repo):
        return repo.query(L.ACLineSegments).to_dataframe(
            first=F.Terminals[0].mRID, second=F.Terminals[1].mRID
        )

    assert cost(synthetic, SMALL, build) == cost(synthetic, LARGE, build)


def test_a_traversed_query_is_flat_in_row_count(synthetic):
    def build(repo):
        return repo.query(L.ACLineSegments).Terminals.to_dataframe(
            terminal=F.mRID, line=F.Path(0).name
        )

    assert cost(synthetic, SMALL, build) == cost(synthetic, LARGE, build)


# ======================================================
# Values are unchanged
# ======================================================


def test_a_relationship_projection_still_has_the_right_values(synthetic):
    repo, _store = synthetic(3)

    frame = repo.query(L.ACLineSegments).to_dataframe(
        name=F.name, node=F.Terminals.ConnectivityNode.name
    )

    assert len(frame) == 3
    assert set(frame["name"]) == {"LINE 0", "LINE 1", "LINE 2"}
    for nodes in frame["node"]:
        assert len(nodes) == 2
        assert all(node.startswith("NODE ") for node in nodes)


def test_an_indexed_projection_still_has_the_right_values(synthetic):
    repo, _store = synthetic(3)

    frame = repo.query(L.ACLineSegments).to_dataframe(
        first=F.Terminals[0].mRID, second=F.Terminals[1].mRID
    )

    assert frame["first"].notna().all()
    assert frame["second"].notna().all()
    assert (frame["first"] != frame["second"]).all()


def test_an_out_of_range_index_is_still_none(synthetic):
    repo, _store = synthetic(3)

    frame = repo.query(L.ACLineSegments).to_dataframe(missing=F.Terminals[9].mRID)

    assert frame["missing"].isna().all()


def test_a_missing_collection_is_still_an_empty_list(synthetic):
    repo, _store = synthetic(3)

    frame = repo.query(L.ACLineSegments).to_dataframe(absent=F.Transformers.name)

    assert all(value == [] for value in frame["absent"])


def test_a_missing_scalar_is_still_none(synthetic):
    repo, _store = synthetic(3)

    frame = repo.query(L.ACLineSegments).to_dataframe(absent=F.nonsense)

    assert frame["absent"].isna().all()


def test_a_class_projection_still_resolves(synthetic):
    repo, _store = synthetic(3)

    frame = repo.query(L.ACLineSegments).to_dataframe(
        cls=F.cim_class, cls_uri=F.cim_class_uri
    )

    assert set(frame["cls"]) == {"ACLineSegment"}
    assert set(frame["cls_uri"]) == {f"{CIM}ACLineSegment"}


def test_an_automatic_projection_still_has_the_right_columns(synthetic):
    repo, _store = synthetic(3)

    frame = repo.query(L.ACLineSegments).to_dataframe(depth=0)

    assert {"mRID", "name", "length"} <= set(frame.columns)
    assert len(frame) == 3


# ======================================================
# The prefetch is only a hint
# ======================================================


def test_an_unresolvable_path_does_not_break_the_projection(synthetic, captured_logs):
    """The walker must swallow anything a speculative traversal raises, and say so."""
    repo, _store = synthetic(3)

    frame = repo.query(L.ACLineSegments).to_dataframe(
        good=F.name, bad=F.nonsense.deeper.deepest
    )

    assert set(frame["good"]) == {"LINE 0", "LINE 1", "LINE 2"}
    assert frame["bad"].isna().all()
    assert (
        "Not prefetching 'nonsense': 'ACLineSegment' object has no attribute 'nonsense'"
    ) in captured_logs.messages("TRACE")


def test_a_projection_over_no_rows_costs_nothing_extra(synthetic):
    repo, store = synthetic(3)
    store.reset_counts()

    frame = repo.query(L.ACLineSegments).where(F.name == "NOPE").to_dataframe(x=F.name)

    assert frame.empty
    assert store.query_count == 1  # Just the plan; nothing to prefetch.


@pytest.mark.parametrize(
    ("columns", "instance_queries"),
    [
        ({"name": F.name}, 2),
        ({"t": F.Terminals.name}, 4),
        ({"t": F.Terminals[0].name}, 4),
        ({"t": F.Terminals}, 4),
        ({"loc": F.Location}, 4),
        ({"n": F.Terminals.ConnectivityNode.name}, 6),
        ({"n": F.Terminals[0].ConnectivityNode.name}, 6),
        ({}, 4),
    ],
    ids=[
        "scalar",
        "collection",
        "indexed",
        "leaf-collection",
        "leaf-object",
        "deep",
        "indexed-deep",
        "auto",
    ],
)
def test_each_level_of_a_projection_costs_one_batch(
    synthetic, columns, instance_queries
):
    """Two instance queries per level: the matches, then one per hop read."""
    repo, _store = synthetic(SMALL)

    with repo.measure() as work:
        repo.query(L.ACLineSegments).to_dataframe(**columns)

    assert work.by_kind["instance"] == instance_queries


def test_a_projection_reaches_only_the_current_scope_by_default(synthetic):
    repo, _store = synthetic(SMALL)

    frame = repo.query(L.ACLineSegments).Terminals.to_dataframe()

    assert not any(column.startswith("root.") for column in frame.columns)
