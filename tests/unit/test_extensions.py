"""User-defined terminal methods on lazy collections (`repo.extend`).

Readings such as a historian's AnalogValues live outside the graph. LazyCIM
holds no code for them; it lets a user attach functions to lazy collections,
so that `analog.AnalogValues.historic(...)` reads like `.all()`. These tests
drive the hook with a dict-backed fake historian over the toy model.
"""

from __future__ import annotations

from datetime import UTC, datetime

import pytest

from lazycim import CIMRepository, F, L, LazyList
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


# ======================================================
# On a LazyList
# ======================================================


class _Recorder:
    """A user method that remembers the context and arguments it was called with."""

    def __init__(self, result=None) -> None:
        self.calls: list[tuple] = []
        self.result = ["a result"] if result is None else result

    def __call__(self, ctx, *args, **kwargs):
        self.calls.append((ctx, args, kwargs))
        return self.result

    @property
    def ctx(self):
        return self.calls[-1][0]


@pytest.fixture
def repo_with_snapshot(repo):
    """As `repo`, with one AnalogValue snapshot on P-1 stored in the graph."""
    repo.from_mRID("P-1").AnalogValues.create(repo.L.AnalogValue, value=100.0)
    repo.commit()
    return _reopen(repo)


def test_method_is_called_with_the_owner_and_arguments(repo) -> None:
    historic = _Recorder()
    repo.extend(L.AnalogValues, historic=historic)
    analog = repo.from_mRID("P-1")

    result = analog.AnalogValues.historic("t0", end="t1")

    assert result is historic.result
    ctx, args, kwargs = historic.calls[-1]
    assert (args, kwargs) == (("t0",), {"end": "t1"})
    assert ctx.repo is repo
    assert ctx.owners() == [analog]
    assert ctx.target_class == "AnalogValue"
    assert ctx.association == "AnalogValues"
    assert ctx.filters == ()


@pytest.mark.parametrize("fixture, in_graph", [("repo", 0), ("repo_with_snapshot", 1)])
def test_stream_on_the_analog_values_of_a_queried_analog(
    request, fixture, in_graph
) -> None:
    """The user's line works whether or not the graph holds AnalogValues."""
    repo = request.getfixturevalue(fixture)
    stream = _Recorder()
    repo.extend(L.AnalogValues, stream=stream)

    analog = repo.query(L.Analogs).where(F.mRID == "P-1").first()
    analog.AnalogValues.stream()

    assert stream.ctx.owners() == [analog]
    assert stream.ctx.target_class == "AnalogValue"
    # The graph side is untouched: iterating still yields only stored values.
    assert len(list(analog.AnalogValues)) == in_graph


def test_unregistered_name_is_still_an_attribute_error(repo) -> None:
    repo.extend(L.AnalogValues, historic=_Recorder())

    with pytest.raises(AttributeError):
        repo.from_mRID("P-1").AnalogValues.no_such_method


def test_method_registered_for_another_class_is_not_found(repo) -> None:
    repo.extend(L.AnalogValues, historic=_Recorder())
    terminal = repo.from_mRID("TERM-1-1")

    with pytest.raises(AttributeError, match=r"AnalogValue.*Measurement"):
        terminal.Measurements.historic()


# ======================================================
# ctx.new: CIM objects that are not in the graph
# ======================================================


T0 = datetime(2026, 1, 1, tzinfo=UTC)


def _one_value(ctx):
    (owner,) = ctx.owners()
    return ctx.new(owner, timeStamp=T0, value=401.5)


def test_new_builds_the_target_class_linked_to_its_owner(repo) -> None:
    repo.extend(L.AnalogValues, latest=_one_value)
    analog = repo.from_mRID("V-1")

    value = analog.AnalogValues.latest()

    assert type(value).__name__ == "AnalogValue"
    assert value.Analog is analog
    assert value.value == 401.5
    assert value.timeStamp == T0


def test_new_refuses_fields_the_ontology_does_not_declare(repo) -> None:
    repo.extend(L.AnalogValues, bad=lambda ctx: ctx.new(None, colour="red"))

    with pytest.raises(TypeError, match="colour"):
        repo.from_mRID("V-1").AnalogValues.bad()


def test_new_objects_are_never_tracked_or_committed(repo) -> None:
    repo.extend(L.AnalogValues, latest=_one_value)

    value = repo.from_mRID("V-1").AnalogValues.latest()

    assert value.repo is None
    assert value.uri is None
    assert value not in repo.object_cache.values()
    assert not repo.status().has_changes
    repo.commit()
    assert repo.query(L.AnalogValues).count() == 0
