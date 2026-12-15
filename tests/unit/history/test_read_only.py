import pytest

from lazycim import CachePolicy, CIMRepository
from lazycim.history import ReadOnlyRepositoryError

from ...conftest import FakeClock
from ...fixtures.graphs import CIM

READ_ONLY = r"^This repository is read-only \(an as_of view\); "


@pytest.fixture
def view(write_repository) -> CIMRepository:
    _, store = write_repository
    return CIMRepository(store, default_namespace=CIM, read_only=True)


def test_a_repository_is_writable_by_default(write_repository):
    repo, _ = write_repository

    assert repo.read_only is False


def test_a_read_only_repository_still_loads_and_refreshes(write_repository):
    _, store = write_repository
    clock = FakeClock()
    view = CIMRepository(
        store,
        default_namespace=CIM,
        read_only=True,
        cache_policy=CachePolicy(default=10),
        clock=clock,
    )
    breaker = view.from_mRID("BRK-1")
    assert breaker.open is True

    clock.advance(11)  # every field expired: the next read reloads it

    assert breaker.open is True
    assert view.status().has_changes is False


def test_setting_a_field_is_refused_and_leaves_the_value(view):
    breaker = view.from_mRID("BRK-1")

    with pytest.raises(
        ReadOnlyRepositoryError, match=READ_ONLY + r"setting open is not allowed$"
    ):
        breaker.open = False

    assert breaker.open is True
    assert view.status().has_changes is False


def test_setting_by_qualified_name_is_refused_and_leaves_the_value(view):
    breaker = view.from_mRID("BRK-1")

    with pytest.raises(ReadOnlyRepositoryError, match=READ_ONLY):
        breaker[f"{CIM}Switch.open"] = False

    assert breaker.open is True


@pytest.mark.parametrize(
    ("action", "call"),
    [
        ("creating Analog", lambda repo: repo.L.Analog(name="x")),
        ("add", lambda repo: repo.add(repo.from_mRID("BRK-1"))),
        ("delete", lambda repo: repo.delete(repo.from_mRID("BRK-1"))),
        ("commit", lambda repo: repo.commit()),
    ],
)
def test_every_other_write_is_refused(view, action, call):
    with pytest.raises(
        ReadOnlyRepositoryError, match=READ_ONLY + action + r" is not allowed$"
    ):
        call(view)

    assert view.status().has_changes is False
