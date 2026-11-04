"""Which of a terminal's current limits is the one it can carry for ever: ``permanent_limit``."""

from lazycim.sim.tops_live import permanent_limit


def test_no_limit_is_none():
    assert permanent_limit([]) is None


def test_a_limit_with_no_duration_holds_for_ever():
    assert permanent_limit([(1200.0, 900), (1000.0, None), (1500.0, 60)]) == 1000.0


def test_without_one_the_longest_duration_is_the_nearest():
    assert permanent_limit([(1500.0, 60), (1200.0, 900), (1300.0, 300)]) == 1200.0


def test_among_equals_the_lowest_value_is_taken():
    assert permanent_limit([(1300.0, None), (1100.0, None)]) == 1100.0
    assert permanent_limit([(1300.0, 900), (1100.0, 900)]) == 1100.0
