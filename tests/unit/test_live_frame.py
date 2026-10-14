"""A query result that can be brought up to date: ``query.frame()``.

``to_dataframe`` hands back a table that is stale the moment someone else
commits. A `LiveFrame` keeps what it needs to refresh that table: the rows it
matched, the columns, and the objects behind them. What may have changed is
the repository's cache policy to say, so a frame with nothing expired costs no
query at all.
"""

import pytest

from lazycim import CachePolicy, CIMRepository, F, L

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import (
    CIM,
    add_sample_ontology,
    sample_cim_graph,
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
