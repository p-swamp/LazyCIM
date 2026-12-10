from datetime import timedelta

import pytest

from lazycim.history import BeforeGenesisError

from ...fixtures.history import T0, at, flip_breaker


def test_head_is_none_before_any_commit(repo):
    assert repo.history.head() is None


def test_head_is_the_last_revision_with_its_changes(repo):
    flip_breaker(repo)
    committed = repo.commit(valid_time=at(1))

    head = repo.history.head()

    assert (head.id, head.seq, head.previous) == (committed.id, 1, committed.previous)
    assert head.changes == committed.changes


@pytest.mark.parametrize("microsecond", [120_000, 0, 1])
def test_valid_times_round_trip_exactly(repo, microsecond):
    moment = T0.replace(microsecond=microsecond)
    flip_breaker(repo)
    repo.commit(valid_time=moment)

    assert repo.history.head().valid_time == moment
    flip_breaker(repo)
    assert repo.commit(valid_time=moment).seq == 2  # equal, not backdated


def test_at_returns_the_latest_revision_valid_then(repo):
    revisions = []
    for minute in (1, 2, 2, 4):
        flip_breaker(repo)
        revisions.append(repo.commit(valid_time=at(minute)))
    history = repo.history

    assert history.at(at(1)).id == revisions[0].id
    assert history.at(at(1.5)).id == revisions[0].id
    assert history.at(at(2)).id == revisions[2].id  # equal times: highest seq
    assert history.at(at(99)).id == revisions[3].id


def test_at_before_the_first_commit_is_before_genesis(repo):
    flip_breaker(repo)
    repo.commit(valid_time=at(1))

    with pytest.raises(
        BeforeGenesisError,
        match=r"^2026-12-08T10:00:00\+00:00 is before the history begins "
        r"\(2026-12-08T10:01:00\+00:00\)$",
    ):
        repo.history.at(at(0))


def test_at_with_no_history_yet_is_before_genesis(repo):
    with pytest.raises(BeforeGenesisError, match=r"no revision yet\)$"):
        repo.history.at(at(1))


def test_naive_times_are_refused(repo):
    with pytest.raises(ValueError, match=r"^t must be timezone-aware$"):
        repo.history.at(at(1).replace(tzinfo=None))


def test_revisions_are_ordered_by_seq_in_the_window_since_exclusive_until_inclusive(
    repo,
):
    for minute in (1, 2, 3, 4):
        flip_breaker(repo)
        repo.commit(valid_time=at(minute))
    history = repo.history

    assert [r.seq for r in history.revisions()] == [1, 2, 3, 4]
    assert [r.seq for r in history.revisions(since=at(2), until=at(3))] == [3]
    assert [
        r.seq
        for r in history.revisions(since=at(2) - timedelta(microseconds=1), until=at(3))
    ] == [2, 3]
    assert [r.seq for r in history.revisions(until=at(1))] == [1]
    assert [r.seq for r in history.revisions(since=at(4))] == []
