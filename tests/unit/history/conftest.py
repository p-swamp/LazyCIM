import pytest

from ...fixtures.history import STORE_KINDS, history_repo, make_store


@pytest.fixture(params=STORE_KINDS)
def store_kind(request) -> str:
    return request.param


@pytest.fixture
def backend(store_kind):
    return make_store(store_kind)


@pytest.fixture
def repo(backend):
    return history_repo(backend)
