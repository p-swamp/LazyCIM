from lazycim import L
from lazycim.history import HistoryConfig

from ...fixtures.history import at, deltas_of, dump, flip_breaker, history_repo
from ...fixtures.named_graphs import model_graph

SSH, EQ = model_graph("SSH"), model_graph("EQ")


def test_a_snapshot_profile_stores_its_whole_graph_after_the_commit(backend):
    repo = history_repo(backend, HistoryConfig(policy={"SSH": "snapshot"}))
    flip_breaker(repo)

    revision = repo.commit(valid_time=at(1))

    delta = deltas_of(backend, revision.id)["SSH"]
    assert delta["policy"] == "snapshot"
    assert "added" not in delta and "removed" not in delta
    assert (
        dump(backend, [delta["snapshot"]])[delta["snapshot"]]
        == dump(backend, [SSH])[SSH]
    )


def test_a_commit_that_does_not_touch_a_snapshot_profile_does_not_copy_it(backend):
    repo = history_repo(backend, HistoryConfig(policy={"SSH": "snapshot"}))
    repo.query(L.ACLineSegments).first().name = "renamed"

    revision = repo.commit(valid_time=at(1))

    assert set(deltas_of(backend, revision.id)) == {"EQ"}


def test_every_nth_revision_checkpoints_every_diff_profile(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=2))
    flip_breaker(repo)
    first = repo.commit(valid_time=at(1))
    flip_breaker(repo)

    second = repo.commit(valid_time=at(2))

    assert all("checkpoint" not in d for d in deltas_of(backend, first.id).values())
    deltas = deltas_of(backend, second.id)
    assert set(deltas) == {"EQ", "SSH", "TP"}
    for profile, delta in deltas.items():
        graph = model_graph(profile)
        assert (
            dump(backend, [delta["checkpoint"]])[delta["checkpoint"]]
            == dump(backend, [graph])[graph]
        )


def test_no_checkpoints_when_checkpoint_every_is_none(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=None))
    for minute in (1, 2):
        flip_breaker(repo)
        revision = repo.commit(valid_time=at(minute))

    assert all("checkpoint" not in d for d in deltas_of(backend, revision.id).values())
