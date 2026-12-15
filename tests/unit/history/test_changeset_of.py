import pytest

from lazycim import L
from lazycim.history import ChangeSet, HistoryConfig

from ...fixtures.history import at, flip_breaker, history_repo


def test_a_diff_revision_returns_what_the_commit_changed(backend):
    repo = history_repo(backend)
    flip_breaker(repo)
    repo.query(L.ACLineSegments).first().name = "renamed"

    revision = repo.commit(valid_time=at(1))

    assert repo.history.changeset(revision.id) == revision.changeset


def test_a_snapshot_profile_revision_has_its_delta(backend):
    repo = history_repo(
        backend, HistoryConfig(policy={"SSH": "snapshot"}, checkpoint_every=None)
    )
    flip_breaker(repo)
    repo.commit(valid_time=at(1))
    flip_breaker(repo)

    revision = repo.commit(valid_time=at(2))

    assert repo.history.changeset(revision.id) == revision.changeset
    assert revision.changeset.profiles() == ("SSH",)


def test_a_checkpoint_alone_is_no_change(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=1))
    flip_breaker(repo)

    revision = repo.commit(valid_time=at(1))

    assert repo.history.changeset(revision.id).profiles() == ("SSH",)


def test_genesis_has_no_change_and_an_unknown_id_is_a_key_error(repo):
    flip_breaker(repo)
    revision = repo.commit(valid_time=at(1))

    assert repo.history.changeset(revision.previous) == ChangeSet(deltas={})
    with pytest.raises(
        KeyError, match=r"urn:uuid:00000000-0000-4000-8000-000000000000"
    ):
        repo.history.changeset("urn:uuid:00000000-0000-4000-8000-000000000000")
