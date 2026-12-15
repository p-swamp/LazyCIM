"""The guarded commit, its conflicts and as_of, on Fuseki/TDB2.

Runs on the throwaway dataset that P0's `fuseki_url` fixture created for this
run, the only Fuseki dataset `DROP ALL` may touch; skips without a server at
LAZYCIM_TEST_FUSEKI_URL or a local Docker.
"""

from __future__ import annotations

import random

import pytest

from lazycim.history import HistoryConfig, HistoryConflictError

from ..fixtures.history import (
    EDITS,
    LAYOUT,
    T0,
    at,
    by_value,
    dump,
    flip_breaker,
    history_repo,
)
from ..fixtures.named_graphs import cgmes_dataset

pytestmark = [pytest.mark.integration, pytest.mark.fuseki]


@pytest.fixture
def fuseki_backend(fuseki_url):
    """An emptied Fuseki dataset.

    The DROP ALL relies on `fuseki_url` being the throwaway dataset that P0's
    session fixture created for this run: never point it at a dataset the
    tests did not create.
    """
    from lazycim.backends.fuseki import FusekiBackend

    backend = FusekiBackend(fuseki_url)
    backend.update("DROP ALL")  # same reset as P0's transactional_backend
    return backend


@pytest.fixture
def fuseki(fuseki_backend):
    dataset = cgmes_dataset(union=False)
    quads = [
        (s, p, o, str(g.identifier))
        for g in dataset.graphs()
        if g.identifier != dataset.default_graph.identifier
        for s, p, o in g
    ]
    fuseki_backend.apply([("add", quads)])
    return fuseki_backend


def test_a_commit_is_one_atomic_guarded_request(fuseki):
    repo = history_repo(fuseki)
    flip_breaker(repo)

    revision = repo.commit(valid_time=T0.replace(microsecond=120_000))

    assert repo.history.head().valid_time == T0.replace(microsecond=120_000)
    assert revision.seq == 1


def test_a_lost_race_raises_and_writes_nothing(fuseki, monkeypatch):
    a, b = history_repo(fuseki), history_repo(fuseki)
    flip_breaker(a)
    flip_breaker(b)
    original = fuseki._update
    winner = {}

    def b_first(sparql):
        fuseki._update = original
        winner["rev"] = b.commit(valid_time=at(1))
        winner["data"] = dump(fuseki, LAYOUT.data_graphs)
        original(sparql)

    monkeypatch.setattr(fuseki, "_update", b_first)
    with pytest.raises(HistoryConflictError):
        a.commit(valid_time=at(2))

    assert dump(fuseki, LAYOUT.data_graphs) == winner["data"]
    assert a.history.head().id == winner["rev"].id


def test_as_of_matches_the_store_on_tdb2(fuseki):
    pytest.importorskip("pyoxigraph")
    rng = random.Random(0)
    repo = history_repo(
        fuseki, HistoryConfig(checkpoint_every=3, policy={"SSH": "snapshot"})
    )
    states, created = {}, []
    for minute in range(1, 9):
        rng.choice(EDITS)(repo, rng, created)
        if repo.commit(valid_time=at(minute)) is not None:
            states[at(minute)] = dump(fuseki, LAYOUT.data_graphs)

    for moment, expected in states.items():
        view = repo.history.as_of(moment)
        assert by_value(dump(view.db, LAYOUT.data_graphs)) == by_value(expected)


def test_a_non_canonical_literal_does_not_trip_the_guard(fuseki):
    pytest.importorskip("pyoxigraph")
    repo = history_repo(fuseki)
    s, p = "urn:uuid:x", "http://iec.ch/TC57/CIM100#ACLineSegment.x"
    fuseki.update(
        f"INSERT DATA {{ GRAPH <{LAYOUT.model['EQ']}> {{ <{s}> <{p}> "
        '"0.050"^^<http://www.w3.org/2001/XMLSchema#double> } }'
    )
    flip_breaker(repo)
    repo.commit(valid_time=at(1))

    view = repo.history.as_of(at(1))

    assert by_value(dump(view.db, LAYOUT.data_graphs)) == by_value(
        dump(fuseki, LAYOUT.data_graphs)
    )
