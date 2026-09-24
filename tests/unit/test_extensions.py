"""User-defined terminal methods on lazy collections (`repo.extend`).

Readings such as a historian's AnalogValues live outside the graph. LazyCIM
holds no code for them; it lets a user attach functions to lazy collections,
so that `analog.AnalogValues.historic(...)` reads like `.all()`. These tests
drive the hook with a dict-backed fake historian over the toy model.
"""

from __future__ import annotations

import pytest

from lazycim import CIMRepository, L, LazyList
from lazycim.demo import CIM100, load_toy


def _reopen(repo: CIMRepository) -> CIMRepository:
    """A fresh repository over the same store, so reads come from the graph."""
    return CIMRepository(repo.db, default_namespace=CIM100)


@pytest.fixture
def repo():
    """The toy model with three Analogs: two on TERM-1-1, one on TERM-2-1."""
    setup = load_toy()
    first = setup.from_mRID("TERM-1-1")
    second = setup.from_mRID("TERM-2-1")
    first.Measurements.create(setup.L.Analog, mRID="P-1", name="Line 1 P")
    first.Measurements.create(setup.L.Analog, mRID="V-1", name="Line 1 V")
    second.Measurements.create(setup.L.Analog, mRID="P-2", name="Line 2 P")
    setup.commit()
    return _reopen(setup)


# ======================================================
# The toy ontology knows measurements
# ======================================================


def test_analogs_attach_to_terminals(repo) -> None:
    assert repo.query(L.Analogs).count() == 3
    assert len(repo.from_mRID("TERM-1-1").Measurements) == 2


def test_analog_values_is_an_empty_owned_collection(repo) -> None:
    """With no AnalogValue in the graph, the collection still knows its owner."""
    analog = repo.from_mRID("P-1")

    values = analog.AnalogValues

    assert isinstance(values, LazyList)
    assert len(values) == 0
    assert values._owner_uri == analog.uri


# ======================================================
# Registration
# ======================================================


def _noop(ctx):
    return []


def test_extend_accepts_user_methods(repo) -> None:
    repo.extend(L.AnalogValues, historic=_noop, stream=_noop)


@pytest.mark.parametrize("name", ["all", "first", "count", "where", "load", "add"])
def test_extend_refuses_built_in_names(repo, name) -> None:
    """`all()` and `first()` must mean the same thing on every collection."""
    with pytest.raises(ValueError, match=name):
        repo.extend(L.AnalogValues, **{name: _noop})


def test_extend_refuses_private_names(repo) -> None:
    with pytest.raises(ValueError, match="_secret"):
        repo.extend(L.AnalogValues, _secret=_noop)


def test_extend_refuses_non_callables(repo) -> None:
    with pytest.raises(TypeError, match="historic"):
        repo.extend(L.AnalogValues, historic=42)
