"""A query result that can be brought up to date: ``query.frame()``.

``to_dataframe`` hands back a table that is stale the moment someone else
commits. A `LiveFrame` keeps what it needs to refresh that table: the rows it
matched, the columns, and the objects behind them. What may have changed is
the repository's cache policy to say, so a frame with nothing expired costs no
query at all.
"""

import pytest
from rdflib import URIRef

from lazycim import CachePolicy, CIMRepository, F, L

from ..conftest import RecordingRDFStore, set_literal
from ..fixtures.graphs import (
    CIM,
    RDF_TYPE,
    add_sample_ontology,
    sample_cim_graph,
    synthetic_cim_graph,
)

LINE_URI = "http://grid/Line_1"
LINE_MRID = "LINE-NIDAROS-STJORDAL"


@pytest.fixture
def store() -> RecordingRDFStore:
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    return RecordingRDFStore(graph)


@pytest.fixture
def repo(store, clock) -> CIMRepository:
    return CIMRepository(
        store,
        default_namespace=CIM,
        cache_policy=CachePolicy(default=10),
        clock=clock,
    )


# ======================================================
# Building a frame
# ======================================================


def test_a_frame_holds_the_same_table_as_to_dataframe(repo):
    query = repo.query(L.ACLineSegments)

    frame = query.frame(name=F.name, r=F.r)
    table = query.to_dataframe(name=F.name, r=F.r)

    assert list(frame.df.columns) == ["name", "r"]
    assert frame.df.reset_index(drop=True).equals(table)


def test_a_frame_is_indexed_by_the_mrid_of_the_matched_resource(repo):
    frame = repo.query(L.ACLineSegments).frame(r=F.r)

    assert LINE_MRID in frame.df.index
    assert frame.df.index.is_unique
    assert frame.df.index.name == "mRID"


# ======================================================
# Refreshing values
# ======================================================


def test_a_refresh_with_nothing_expired_costs_no_query(repo, store):
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    store.reset_counts()

    delta = frame.refresh()

    assert store.query_count == 0
    assert not delta


def test_a_refresh_reports_the_value_another_writer_changed(repo, store, clock):
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)
    clock.advance(10)

    delta = frame.refresh()

    assert [(c.mrid, c.column, c.old, c.new) for c in delta.changes] == [
        (LINE_MRID, "r", 0.052, 0.07)
    ]
    assert frame.df.loc[LINE_MRID, "r"] == 0.07


def test_a_refresh_before_the_policy_expires_the_value_sees_nothing(repo, store, clock):
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)
    clock.advance(9)

    assert not frame.refresh()
    assert frame.df.loc[LINE_MRID, "r"] == 0.052


def test_a_refresh_reads_every_expired_object_in_one_batch(repo, store, clock):
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    clock.advance(10)
    store.reset_counts()

    frame.refresh()

    assert store.query_count == 2


def test_a_value_the_store_does_not_hold_is_not_reported_as_a_change(repo, clock):
    frame = repo.query(L.ACLineSegments).frame(r=F.r, shunt=F.bch)
    assert frame.df["shunt"].isna().all()
    clock.advance(10)

    assert not frame.refresh()


def test_a_value_missing_on_some_rows_is_not_reported_as_a_change(clock):
    graph = synthetic_cim_graph(3)
    store = RecordingRDFStore(graph)
    set_literal(store, "http://grid/line-0", f"{CIM}Conductor.r", 0.05)
    repo = CIMRepository(
        store,
        default_namespace=CIM,
        cache_policy=CachePolicy(default=10),
        clock=clock,
    )
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    assert frame.df["r"].isna().sum() == 2
    clock.advance(10)

    assert not frame.refresh()


# ======================================================
# Rows that appear or disappear
# ======================================================


def add_line(store, uri: str, mrid: str, r: float) -> None:
    """Commit a new line behind the repository's back."""
    store.add_triple(uri, RDF_TYPE, f"{CIM}ACLineSegment")
    set_literal(store, uri, f"{CIM}IdentifiedObject.mRID", mrid)
    set_literal(store, uri, f"{CIM}Conductor.r", r)


def test_a_refresh_does_not_look_for_new_rows_unless_asked(repo, store):
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    add_line(store, "http://grid/Line_2", "LINE-2", 0.2)
    store.reset_counts()

    delta = frame.refresh()

    assert store.query_count == 0
    assert "LINE-2" not in frame.df.index
    assert not delta.added


def test_a_refresh_can_look_for_new_rows(repo, store):
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    add_line(store, "http://grid/Line_2", "LINE-2", 0.2)

    delta = frame.refresh(members=True)

    assert delta.added == ["LINE-2"]
    assert frame.df.loc["LINE-2", "r"] == 0.2
    assert LINE_MRID in frame.df.index
    assert bool(delta)


def test_looking_for_new_rows_costs_the_plan_query_when_nothing_else_moved(repo, store):
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    store.reset_counts()

    frame.refresh(members=True)

    assert store.query_count == 1


def test_a_refresh_that_looks_for_rows_drops_the_ones_the_store_lost(repo, store):
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    store.graph.remove((URIRef(LINE_URI), None, None))

    delta = frame.refresh(members=True)

    assert delta.removed == [LINE_MRID]
    assert LINE_MRID not in frame.df.index


def test_a_refresh_notices_a_row_the_store_lost_as_its_object_expires(
    repo, store, clock
):
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    store.graph.remove((URIRef(LINE_URI), None, None))
    clock.advance(10)

    delta = frame.refresh()

    assert delta.removed == [LINE_MRID]
    assert LINE_MRID not in frame.df.index


# ======================================================
# Not waiting for the policy
# ======================================================


def test_a_forced_refresh_reads_what_the_policy_would_keep(store):
    repo = CIMRepository(store, default_namespace=CIM)
    frame = repo.query(L.ACLineSegments).frame(r=F.r)
    set_literal(store, LINE_URI, f"{CIM}Conductor.r", 0.07)

    assert not frame.refresh()
    delta = frame.refresh(force=True)

    assert [(c.mrid, c.new) for c in delta.changes] == [(LINE_MRID, 0.07)]
