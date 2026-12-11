import random
from datetime import timedelta

import pytest

from lazycim.history import HistoryConfig, HistoryDivergedError

from ...fixtures.history import (
    EDITS,
    LAYOUT,
    at,
    dump,
    flip_breaker,
    history_repo,
    make_store,
)
from ...fixtures.named_graphs import model_graph

pytest.importorskip("pyoxigraph", reason="as_of needs the oxigraph extra")


@pytest.mark.slow
@pytest.mark.parametrize("kind", ["dataset-union", "oxigraph"])
@pytest.mark.parametrize("seed", range(6))
def test_as_of_equals_the_store_as_it_was(kind, seed):
    rng = random.Random(seed)
    backend = make_store(kind)
    config = HistoryConfig(
        checkpoint_every=rng.choice([None, 2, 3]),
        policy=rng.choice([{}, {"SSH": "snapshot"}]),
    )
    repo = history_repo(backend, config)
    created: list = []
    states = {}  # valid_time -> dump; a later commit at the same time overwrites
    valid_time = at(1)
    for _step in range(10):
        for _edit in range(rng.randint(1, 3)):
            rng.choice(EDITS)(repo, rng, created)
        valid_time += timedelta(microseconds=rng.choice([0, 1, 120_000, 60_000_000]))
        if repo.commit(valid_time=valid_time) is None:
            continue
        states[valid_time] = dump(backend, LAYOUT.data_graphs)

    times = sorted(states)
    for i, moment in enumerate(times):
        assert (
            dump(repo.history.as_of(moment).db, LAYOUT.data_graphs) == states[moment]
        ), (seed, i)
        if i + 1 < len(times) and times[i + 1] - moment > timedelta(microseconds=1):
            between = moment + timedelta(microseconds=1)
            assert (
                dump(repo.history.as_of(between).db, LAYOUT.data_graphs)
                == states[moment]
            )


def out_of_band_flip(backend, breaker_uri, frm, to):
    ssh, p = model_graph("SSH"), "http://iec.ch/TC57/CIM100#Switch.open"
    backend.update(
        f'DELETE DATA {{ GRAPH <{ssh}> {{ <{breaker_uri}> <{p}> "{frm}" }} }} ;\n'
        f'INSERT DATA {{ GRAPH <{ssh}> {{ <{breaker_uri}> <{p}> "{to}" }} }}'
    )


def test_forward_replay_detects_a_write_made_outside_lazycim(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=None))
    breaker = flip_breaker(repo)  # false -> true
    repo.commit(valid_time=at(1))
    out_of_band_flip(backend, breaker.uri, "true", "false")
    writer = history_repo(backend, HistoryConfig(checkpoint_every=None))
    flip_breaker(writer)  # removes "false", which R1 never wrote
    writer.commit(valid_time=at(2))
    for minute in (3, 4, 5):
        flip_breaker(writer)
        writer.commit(valid_time=at(minute))  # makes reverse replay costlier

    with pytest.raises(HistoryDivergedError) as caught:
        writer.history.as_of(at(2))

    assert (caught.value.profile, caught.value.seq) == ("SSH", 2)


def test_reverse_replay_detects_drift_of_the_live_graph(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=None))
    for minute in range(1, 6):
        breaker = flip_breaker(repo)
        repo.commit(valid_time=at(minute))
    now = "true" if breaker.open else "false"
    out_of_band_flip(backend, breaker.uri, now, "false" if now == "true" else "true")

    with pytest.raises(HistoryDivergedError) as caught:
        repo.history.as_of(at(4))

    assert (caught.value.profile, caught.value.seq) == ("SSH", 5)
