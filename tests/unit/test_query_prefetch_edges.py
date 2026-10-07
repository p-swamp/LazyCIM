"""Edge paths of the prefetch walk behind `to_dataframe`.

The prefetch is advisory, so these tests pin what it must still do around a
value that cannot be stepped through: skip that one and carry on with the rest.
"""

from types import SimpleNamespace

import pytest

from lazycim import CIMRepository, L, LazyList
from lazycim.demo import CIM100, load_toy
from lazycim.query import CIMQuery


@pytest.fixture
def repo():
    """The toy model over a fresh repository, so nothing is cached yet."""
    return CIMRepository(load_toy().db, default_namespace=CIM100)


def _uris(repo, *mrids: str) -> list[str]:
    return [repo.from_mRID(mrid).uri for mrid in mrids]


def test_an_indexed_step_skips_values_that_are_not_collections(repo) -> None:
    (uri,) = _uris(repo, "TERM-1-1")
    query = repo.query(L.Terminals)
    path = SimpleNamespace(indices=(0,))

    expanded = query._expand_frontier(
        ["not a collection", LazyList(repo, [uri])], path, 0
    )

    assert [obj.mRID for obj in expanded] == ["TERM-1-1"]


def test_an_indexed_step_skips_collections_that_are_too_short(repo) -> None:
    short, long = _uris(repo, "TERM-1-1"), _uris(repo, "TERM-2-1", "TERM-1-2")
    query = repo.query(L.Terminals)
    path = SimpleNamespace(indices=(1,))

    expanded = query._expand_frontier(
        [LazyList(repo, short), LazyList(repo, long)], path, 0
    )

    assert [obj.mRID for obj in expanded] == ["TERM-1-2"]


def test_a_short_collection_does_not_stop_the_others_being_collected(repo) -> None:
    short, long = _uris(repo, "TERM-1-1"), _uris(repo, "TERM-2-1", "TERM-1-2")
    pending: list[str] = []

    CIMQuery._collect_uris(
        [LazyList(repo, short), LazyList(repo, long)], pending, index=1
    )

    assert pending == [long[1]]


def test_a_row_without_an_object_does_not_stop_the_lower_levels(
    repo, monkeypatch
) -> None:
    (terminal_uri,) = _uris(repo, "TERM-1-1")
    batches: list[list[str]] = []
    monkeypatch.setattr(repo, "prefetch", lambda uris: batches.append(list(uris)))
    query = repo.query(L.Terminals)

    # Levels 2 and 1 hold nothing cached; level 0 holds the terminal.
    query._prefetch_automatic_projection(
        [{0: terminal_uri, 1: "urn:not-cached", 2: "urn:also-not-cached"}], depth=2
    )

    assert len(batches) == 1
    assert batches[0]
