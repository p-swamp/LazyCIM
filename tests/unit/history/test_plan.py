from lazycim.history import HistoryConfig, vocab

from ...fixtures.history import at, flip_breaker, history_repo
from ...fixtures.named_graphs import model_graph

SSH = model_graph("SSH")


def commits(repo, n, start=1):
    out = []
    for minute in range(start, start + n):
        flip_breaker(repo)
        out.append(repo.commit(valid_time=at(minute)))
    return out


def plan(repo, profile, target):
    history = repo.history
    return history._plan(
        profile, model_graph(profile), target, history._store.read_head()
    )


def test_without_checkpoints_replay_starts_at_genesis(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=None))
    commits(repo, 3)

    p = plan(repo, "SSH", 1)

    assert (p.direction, p.start, p.target, p.steps) == ("forward", 0, 1, 1)


def test_the_latest_checkpoint_at_or_before_the_target_is_the_anchor(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=2))
    commits(repo, 5)

    p = plan(repo, "SSH", 3)

    assert (p.direction, p.start, p.steps) == ("forward", 2, 1)
    assert p.source == HistoryConfig().revision_graph(
        repo.history.at(at(2)).id, "SSH", "snapshot"
    )


def test_at_the_head_the_live_graph_is_copied(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=None))
    commits(repo, 3)

    p = plan(repo, "SSH", 3)

    assert (p.direction, p.source, p.start, p.steps) == ("reverse", SSH, 3, 0)


def test_reverse_replay_is_chosen_only_when_it_touches_fewer_revisions(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=None))
    commits(repo, 5)

    assert (plan(repo, "SSH", 4).direction, plan(repo, "SSH", 4).steps) == (
        "reverse",
        1,
    )
    assert (plan(repo, "SSH", 3).direction, plan(repo, "SSH", 3).steps) == (
        "reverse",
        2,
    )
    assert (plan(repo, "SSH", 2).direction, plan(repo, "SSH", 2).steps) == (
        "forward",
        2,
    )
    assert plan(repo, "SSH", 4).source == SSH


def test_an_untouched_profile_copies_its_anchor(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=None))
    commits(repo, 3)

    p = plan(repo, "EQ", 3)

    assert (p.direction, p.start, p.steps) == ("forward", 0, 0)


def test_the_recorded_policy_counts_not_the_current_config(backend):
    commits(history_repo(backend, HistoryConfig(policy={"SSH": "snapshot"})), 2)
    repo = history_repo(backend, HistoryConfig(checkpoint_every=None))
    commits(repo, 3, start=3)

    p = plan(repo, "SSH", 3)

    assert (p.direction, p.start, p.steps) == ("forward", 2, 1)
    assert (plan(repo, "SSH", 1).start, plan(repo, "SSH", 1).steps) == (1, 0)


def test_reverse_never_crosses_a_snapshot_only_revision(backend):
    commits(history_repo(backend, HistoryConfig(checkpoint_every=None)), 4)
    repo = history_repo(backend, HistoryConfig(policy={"SSH": "snapshot"}))
    commits(repo, 1, start=5)

    p = plan(repo, "SSH", 4)

    assert (p.direction, p.start, p.steps) == ("forward", 0, 4)


def test_compacted_revisions_are_never_anchors(backend):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=2))
    revisions = commits(repo, 3)
    store = repo.history._store
    assert store.anchor("SSH", 3)[0] == 2
    meta = HistoryConfig().meta_graph()
    rid = revisions[1].id
    backend.update(
        f"DELETE DATA {{ GRAPH <{meta}> {{ <{rid}> <{vocab.COMPACTED}> false }} }} ;\n"
        f"INSERT DATA {{ GRAPH <{meta}> {{ <{rid}> <{vocab.COMPACTED}> true }} }}"
    )

    assert store.anchor("SSH", 3)[0] == 0
