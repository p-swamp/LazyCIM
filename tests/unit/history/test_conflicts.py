import pytest

from lazycim.history import HistoryConflictError

from ...fixtures.history import LAYOUT, at, dump, flip_breaker, history_repo


@pytest.mark.parametrize(
    "prior_commit", [False, True], ids=["before-genesis", "after-genesis"]
)
def test_a_writer_that_lost_the_race_writes_nothing_and_keeps_its_edit(
    backend, monkeypatch, prior_commit
):
    a = history_repo(backend)
    b = history_repo(backend)
    if prior_commit:
        flip_breaker(a)
        a.commit(valid_time=at(1))
    flip_breaker(a)
    flip_breaker(b)
    original = backend._update
    winner = {}

    def b_commits_first(sparql):
        backend._update = original
        winner["rev"] = b.commit(valid_time=at(2))
        winner["data"] = dump(backend, LAYOUT.data_graphs)
        original(sparql)

    monkeypatch.setattr(backend, "_update", b_commits_first)

    with pytest.raises(HistoryConflictError) as caught:
        a.commit(valid_time=at(3))

    assert caught.value.observed == winner["rev"].id
    assert dump(backend, LAYOUT.data_graphs) == winner["data"]
    assert a.status().has_changes is True
    assert a.history.head().id == winner["rev"].id


def test_a_commit_that_lands_while_the_change_is_netted_is_a_conflict(
    backend, monkeypatch
):
    a = history_repo(backend)
    b = history_repo(backend)
    flip_breaker(a)
    first = a.commit(valid_time=at(1))
    flip_breaker(a)
    flip_breaker(b)
    net = a._net_changeset
    winner = {}

    def b_commits_meanwhile(*args, **kwargs):
        changeset = net(*args, **kwargs)
        winner["rev"] = b.commit(valid_time=at(2))
        return changeset

    monkeypatch.setattr(a, "_net_changeset", b_commits_meanwhile)

    with pytest.raises(HistoryConflictError) as caught:
        a.commit(valid_time=at(3))

    assert (caught.value.expected, caught.value.observed) == (
        first.id,
        winner["rev"].id,
    )
    assert a.history.head().id == winner["rev"].id
