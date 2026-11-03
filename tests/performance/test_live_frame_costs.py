"""What refreshing a `LiveFrame` costs, at two very different sizes.

A refresh pays for what expired and for how deep the columns reach, not for
how many rows the frame holds. Comparing two sizes states that property
without a magic number.
"""

from lazycim import CachePolicy, F, L
from lazycim.frame import refresh_frames

from ..conftest import FakeClock
from ..fixtures.graphs import CIM

SMALL = 4
LARGE = 24


def refresh_cost(synthetic_repository, n_lines: int, *, expire: bool, **refresh) -> int:
    """Queries a refresh costs on a frame of `n_lines` lines, over a relationship."""
    clock = FakeClock()
    repo, store = synthetic_repository(
        n_lines,
        default_namespace=CIM,
        cache_policy=CachePolicy(default=10),
        clock=clock,
    )
    frame = repo.query(L.ACLineSegments).frame(
        name=F.name, x=F.Location.PositionPoints.xPosition
    )
    if expire:
        clock.advance(10)
    store.reset_counts()
    frame.refresh(**refresh)
    return store.query_count


def test_a_refresh_of_nothing_expired_costs_nothing_at_any_size(synthetic_repository):
    assert refresh_cost(synthetic_repository, SMALL, expire=False) == 0
    assert refresh_cost(synthetic_repository, LARGE, expire=False) == 0


def test_a_refresh_of_everything_expired_costs_the_same_at_any_size(
    synthetic_repository,
):
    small = refresh_cost(synthetic_repository, SMALL, expire=True)
    large = refresh_cost(synthetic_repository, LARGE, expire=True)

    assert small > 0
    assert small == large


def test_looking_for_new_rows_adds_one_query_at_any_size(synthetic_repository):
    for size in (SMALL, LARGE):
        plain = refresh_cost(synthetic_repository, size, expire=False)
        looking = refresh_cost(synthetic_repository, size, expire=False, members=True)

        assert looking - plain == 1


# ======================================================
# Fewer queries
# ======================================================


def expired_repo(synthetic_repository, n_lines: int):
    """A repository over `n_lines` lines whose objects all expire after ten seconds."""
    clock = FakeClock()
    repo, store = synthetic_repository(
        n_lines,
        default_namespace=CIM,
        cache_policy=CachePolicy(default=10),
        clock=clock,
    )
    return repo, store, clock


def test_an_object_read_only_for_its_mrid_is_not_refreshed(synthetic_repository):
    """An mRID never expires, so the object it names need not be read again."""
    for size in (SMALL, LARGE):
        repo, store, clock = expired_repo(synthetic_repository, size)
        frame = repo.query(L.ACLineSegments).frame(location=F.Location.mRID)
        clock.advance(10)
        store.reset_counts()

        delta = frame.refresh()

        assert not delta
        assert store.query_count == 2


def test_an_object_read_for_a_value_is_still_refreshed(synthetic_repository):
    repo, store, clock = expired_repo(synthetic_repository, SMALL)
    frame = repo.query(L.ACLineSegments).frame(x=F.Location.PositionPoints.xPosition)
    clock.advance(10)
    store.reset_counts()

    frame.refresh()

    assert store.query_count > 2


def test_frames_refreshed_together_share_one_batch(synthetic_repository):
    for size in (SMALL, LARGE):
        repo, store, clock = expired_repo(synthetic_repository, size)
        lines = repo.query(L.ACLineSegments).frame(name=F.name)
        places = repo.query(L.Locations).frame(mrid=F.mRID)
        clock.advance(10)
        store.reset_counts()

        refresh_frames([lines, places])

        assert store.query_count == 2


def test_frames_looking_for_rows_together_run_one_plan(synthetic_repository):
    for size in (SMALL, LARGE):
        repo, store, _ = expired_repo(synthetic_repository, size)
        lines = repo.query(L.ACLineSegments).frame(name=F.name)
        places = repo.query(L.Locations).frame(mrid=F.mRID)
        store.reset_counts()

        refresh_frames([lines, places], members=True)

        assert store.query_count == 1


# ======================================================
# Less work per refresh
# ======================================================


def spy(monkeypatch, target, name: str) -> list:
    """Record the arguments of each call to `target.name`, which still runs."""
    calls: list = []
    real = getattr(target, name)

    def wrapper(*args):
        calls.append(args)
        return real(*args)

    monkeypatch.setattr(target, name, wrapper)
    return calls


def test_a_refresh_that_finds_nothing_different_compares_no_cell(
    synthetic_repository, monkeypatch
):
    """The cells are compared as a column, so only a cell that moved is looked at."""
    from lazycim import frame as frame_module

    for size in (SMALL, LARGE):
        repo, _, clock = expired_repo(synthetic_repository, size)
        lines = repo.query(L.ACLineSegments).frame(
            name=F.name, x=F.Location.PositionPoints.xPosition
        )
        clock.advance(10)
        looked_at = spy(monkeypatch, frame_module, "_differs")

        assert not lines.refresh()
        assert looked_at == []


def test_a_refresh_resolves_a_row_once_not_twice_for_its_mrid(
    synthetic_repository, monkeypatch
):
    """A row's mRID never changes, so the value read is the only resolution it costs."""
    for size in (SMALL, LARGE):
        repo, _, clock = expired_repo(synthetic_repository, size)
        lines = repo.query(L.ACLineSegments).frame(name=F.name)
        clock.advance(10)
        resolved = spy(monkeypatch, repo, "from_uri")

        lines.refresh()

        assert len(resolved) == size
