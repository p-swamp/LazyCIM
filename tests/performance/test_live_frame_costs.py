"""What refreshing a `LiveFrame` costs, at two very different sizes.

A refresh pays for what expired and for how deep the columns reach, not for
how many rows the frame holds. Comparing two sizes states that property
without a magic number.
"""

from lazycim import CachePolicy, F, L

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
