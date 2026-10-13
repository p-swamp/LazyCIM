"""User-defined terminal methods on lazy collections (`repo.extend`).

Readings such as a historian's AnalogValues live outside the graph. LazyCIM
holds no code for them; it lets a user attach functions to lazy collections,
so that `analog.AnalogValues.historic(...)` reads like `.all()`. These tests
drive the hook with a dict-backed fake historian over the toy model.
"""

from __future__ import annotations

from datetime import UTC, datetime, timedelta

import pytest

from lazycim import CIMRepository, CollectionContext, F, L, LazyList
from lazycim.demo import CIM100, load_toy
from lazycim.extensions import (
    _Extension,
    _range_class,
    _reserved_names,
    _traversal_class,
)
from lazycim.query import _CollectionOrigin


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


# ======================================================
# On a query, with a fake historian
# ======================================================


class FakeHistorian:
    """Readings by tag, outside any graph. Counts its round trips."""

    def __init__(self, series: dict[str, list[tuple[datetime, float]]]) -> None:
        self.series = series
        self.reads: list[list[str]] = []

    def read(self, tags, start, end):
        self.reads.append(list(tags))
        return [
            (tag, ts, value)
            for tag in tags
            for ts, value in self.series.get(tag, [])
            if start <= ts < end
        ]


@pytest.fixture
def historian() -> FakeHistorian:
    minutes = [T0 + timedelta(minutes=i) for i in range(3)]
    return FakeHistorian(
        {
            "P-1": [(ts, 100.0 + i) for i, ts in enumerate(minutes)],
            "V-1": [(ts, 400.0 + i) for i, ts in enumerate(minutes)],
            "P-2": [(ts, 50.0 + i) for i, ts in enumerate(minutes)],
        }
    )


@pytest.fixture
def telemetry(repo, historian):
    """`repo` with `historic(start, end)` reading AnalogValues from `historian`."""

    def historic(ctx, start, end):
        owners = ctx.owners()
        by_tag = {analog.mRID: analog for analog in owners}
        for tag, ts, value in historian.read(by_tag, start, end):
            yield ctx.new(by_tag[tag], timeStamp=ts, value=value)

    repo.extend(L.AnalogValues, historic=historic)
    return repo


def _readings(values) -> set[tuple[str, float]]:
    return {(value.Analog.mRID, value.value) for value in values}


def test_query_method_reads_every_owner_in_one_round_trip(telemetry, historian):
    values = list(
        telemetry.query(L.Analogs).AnalogValues.historic(T0, T0 + timedelta(minutes=2))
    )

    assert _readings(values) == {
        ("P-1", 100.0), ("P-1", 101.0),
        ("V-1", 400.0), ("V-1", 401.0),
        ("P-2", 50.0), ("P-2", 51.0),
    }  # fmt: skip
    assert len(historian.reads) == 1
    assert sorted(historian.reads[0]) == ["P-1", "P-2", "V-1"]


def test_owner_filters_run_in_the_graph(telemetry) -> None:
    query = telemetry.query(L.Analogs).where(F.name == "Line 1 P").AnalogValues

    values = list(query.historic(T0, T0 + timedelta(minutes=1)))

    assert _readings(values) == {("P-1", 100.0)}


def test_method_after_several_associations(repo) -> None:
    """The element class is followed through each association's ontology range."""
    inspect = _Recorder()
    repo.extend(L.ConnectivityNodes, inspect=inspect)
    line = repo.query(L.ACLineSegments).where(F.mRID == "LINE-1")

    line.Terminals.ConnectivityNode.inspect()

    assert inspect.ctx.target_class == "ConnectivityNode"
    assert inspect.ctx.association == "ConnectivityNode"
    assert {t.mRID for t in inspect.ctx.owners()} == {"TERM-1-1", "TERM-1-2"}


@pytest.mark.xfail(
    strict=True,
    reason="Query traversal matches the collection's exact class: Analogs are "
    "not found through Terminal.Measurements, extensions or not.",
)
def test_method_through_an_abstract_collection(telemetry) -> None:
    query = (
        telemetry.query(L.Terminals)
        .where(F.mRID == "TERM-1-1")
        .Measurements.AnalogValues
    )

    values = list(query.historic(T0, T0 + timedelta(minutes=1)))

    assert _readings(values) == {("P-1", 100.0), ("V-1", 400.0)}


def test_query_rooted_in_the_class_has_no_owner(repo) -> None:
    historic = _Recorder()
    repo.extend(L.AnalogValues, historic=historic)

    repo.query(L.AnalogValues).historic()

    assert historic.ctx.owners() is None
    assert historic.ctx.association is None
    assert historic.ctx.target_class == "AnalogValue"


def test_all_still_reads_only_the_graph(telemetry) -> None:
    assert telemetry.query(L.Analogs).AnalogValues.all() == []


def test_unregistered_names_are_still_traversal(telemetry) -> None:
    query = telemetry.query(L.Analogs).Terminal

    assert query.traversal == ("Terminal",)


def test_query_method_for_another_class_is_not_found(telemetry) -> None:
    with pytest.raises(AttributeError, match=r"AnalogValue.*Terminal"):
        telemetry.query(L.Terminals).historic


def test_filtered_ownerless_collection_explains_itself(telemetry) -> None:
    """Without an owner, the class of the filtered elements is unknown."""
    analog = telemetry.from_mRID("P-1")
    filtered = LazyList(telemetry, [analog.uri]).where(F.value > 3)

    with pytest.raises(AttributeError, match="no owner"):
        filtered.historic


@pytest.mark.parametrize("navigated", [False, True])
def test_a_query_that_cannot_name_its_elements_says_why(telemetry, navigated) -> None:
    analog = telemetry.from_mRID("P-1")
    query = (
        analog.AnalogValues.where(F.value > 3).Analog
        if navigated
        else LazyList(telemetry, [analog.uri]).where(F.value > 3)
    )

    with pytest.raises(AttributeError) as error:
        query.historic

    assert str(error.value) == (
        "Cannot resolve 'historic': this query runs over a collection's "
        "elements, and the collection has no owner or was navigated "
        "further after where(), so the class of its elements is unknown."
    )


def test_navigating_after_where_explains_itself(telemetry) -> None:
    navigated = telemetry.from_mRID("P-1").AnalogValues.where(F.value > 3).Analog

    with pytest.raises(AttributeError, match="navigated"):
        navigated.historic


# ======================================================
# Filters on the collection itself
# ======================================================


def test_filters_the_graph_cannot_run_are_never_dropped(telemetry) -> None:
    query = telemetry.query(L.Analogs).AnalogValues.where(F.value > 3)

    with pytest.raises(ValueError, match="accepts_filters"):
        query.historic(T0, T0 + timedelta(minutes=1))


def test_filters_on_a_rooted_query_are_never_dropped(telemetry) -> None:
    with pytest.raises(ValueError, match="accepts_filters"):
        telemetry.query(L.AnalogValues).where(F.value > 3).historic


def test_methods_that_accept_filters_receive_them(repo) -> None:
    historic = _Recorder()
    repo.extend(L.AnalogValues, accepts_filters=True, historic=historic)
    above = F.value > 3

    (
        repo.query(L.Analogs)
        .where(F.name == "Line 1 P")
        .AnalogValues.where(above)
        .historic()
    )

    assert len(historic.ctx.filters) == 1
    assert historic.ctx.filters[0] is above
    assert [a.mRID for a in historic.ctx.owners()] == ["P-1"]


# ======================================================
# On a filtered collection
# ======================================================

BOTH_GRAPHS = pytest.mark.parametrize("fixture", ["repo", "repo_with_snapshot"])


@BOTH_GRAPHS
def test_filtered_collection_keeps_its_owner(request, fixture) -> None:
    """`analog.AnalogValues.where(...).stream()`, stored AnalogValues or not."""
    repo = request.getfixturevalue(fixture)
    stream = _Recorder()
    repo.extend(L.AnalogValues, accepts_filters=True, stream=stream)
    analog = repo.from_mRID("P-1")
    above = F.value > 3

    analog.AnalogValues.where(above).stream()

    assert stream.ctx.owners() == [analog]
    assert stream.ctx.target_class == "AnalogValue"
    assert stream.ctx.association == "AnalogValues"
    assert len(stream.ctx.filters) == 1
    assert stream.ctx.filters[0] is above


@BOTH_GRAPHS
def test_filtered_collection_still_never_drops_filters(request, fixture) -> None:
    repo = request.getfixturevalue(fixture)
    repo.extend(L.AnalogValues, stream=_Recorder())

    with pytest.raises(ValueError, match="accepts_filters"):
        repo.from_mRID("P-1").AnalogValues.where(F.value > 3).stream()


def test_filtered_collection_still_filters_the_graph(repo_with_snapshot) -> None:
    """Remembering the origin changes nothing for what the graph stores."""
    repo_with_snapshot.extend(L.AnalogValues, accepts_filters=True, stream=_Recorder())
    values = repo_with_snapshot.from_mRID("P-1").AnalogValues

    assert [v.value for v in values.where(F.value > 3).all()] == [100.0]
    assert values.where(F.value > 200).all() == []


def test_chained_filters_on_a_collection_all_arrive(repo) -> None:
    stream = _Recorder()
    repo.extend(L.AnalogValues, accepts_filters=True, stream=stream)
    above, below = F.value > 3, F.value < 500

    repo.from_mRID("P-1").AnalogValues.where(above).where(below).stream()

    first, second = stream.ctx.filters
    assert first is above
    assert second is below
    assert stream.ctx.owners() == [repo.from_mRID("P-1")]


# ======================================================
# Inheritance and re-registration
# ======================================================


def test_method_on_a_superclass_applies_to_its_subclasses(repo) -> None:
    """Registering on MeasurementValue covers AnalogValue, via the ontology."""
    historic = _Recorder()
    repo.extend(L.MeasurementValues, historic=historic)

    repo.from_mRID("P-1").AnalogValues.historic()
    assert historic.ctx.target_class == "AnalogValue"

    repo.query(L.Analogs).AnalogValues.historic()
    assert len(historic.calls) == 2


def test_the_most_specific_registration_wins(repo) -> None:
    general, specific = _Recorder(["general"]), _Recorder(["specific"])
    repo.extend(L.MeasurementValues, historic=general)
    repo.extend(L.AnalogValues, historic=specific)

    assert repo.from_mRID("P-1").AnalogValues.historic() == ["specific"]


def test_registering_again_replaces_the_method(repo) -> None:
    repo.extend(L.AnalogValues, historic=_Recorder(["old"]))
    repo.extend(L.AnalogValues, historic=_Recorder(["new"]))

    assert repo.from_mRID("P-1").AnalogValues.historic() == ["new"]


def test_a_later_registration_is_seen_after_a_failed_lookup(repo) -> None:
    repo.extend(L.Terminals, historic=_Recorder())
    values = repo.from_mRID("P-1").AnalogValues
    with pytest.raises(AttributeError):
        values.historic

    repo.extend(L.MeasurementValues, historic=_Recorder(["found"]))

    assert values.historic() == ["found"]


def test_invalidating_the_ontology_forgets_resolved_methods(repo) -> None:
    repo.extend(L.MeasurementValues, historic=_Recorder())
    repo.from_mRID("P-1").AnalogValues.historic()
    assert repo._extensions._resolved

    repo.invalidate_caches(ontology=True)

    assert not repo._extensions._resolved


# ======================================================
# What a method returns is up to it
# ======================================================


def test_a_stream_can_yield_one_list_per_message(repo) -> None:
    """Like a Kafka consumer: each message carries readings for several Analogs."""
    messages = [
        [("P-1", T0, 100.0), ("V-1", T0, 400.0)],
        [("P-1", T0 + timedelta(minutes=1), 101.0)],
    ]

    def stream(ctx):
        by_tag = {analog.mRID: analog for analog in ctx.owners()}
        for message in messages:
            yield [
                ctx.new(by_tag[tag], timeStamp=ts, value=value)
                for tag, ts, value in message
                if tag in by_tag
            ]

    repo.extend(L.AnalogValues, stream=stream)

    batches = list(repo.query(L.Analogs).AnalogValues.stream())

    assert [len(batch) for batch in batches] == [2, 1]
    assert _readings(batches[0]) == {("P-1", 100.0), ("V-1", 400.0)}


def test_the_context_type_is_public_for_annotations(repo) -> None:
    import lazycim

    historic = _Recorder()
    repo.extend(L.AnalogValues, historic=historic)
    repo.from_mRID("P-1").AnalogValues.historic()

    assert "CollectionContext" in lazycim.__all__
    assert isinstance(historic.ctx, lazycim.CollectionContext)


# ======================================================
# The registry, directly
# ======================================================


def test_registration_records_what_was_registered(repo) -> None:
    repo.extend(L.AnalogValues, historic=_noop)
    repo.extend(L.Terminals, accepts_filters=True, stream=_noop)

    by_class = repo._extensions._by_class
    assert by_class[(None, "AnalogValue")]["historic"] == _Extension(
        "historic", _noop, "AnalogValue", False
    )
    assert by_class[(None, "Terminal")]["stream"] == _Extension(
        "stream", _noop, "Terminal", True
    )


def test_methods_register_without_filters_unless_asked(repo) -> None:
    """`repo.extend` always passes the flag; the registry's own default matters too."""
    repo._extensions.register(L.AnalogValues, {"historic": _noop})

    assert not repo._extensions.lookup("AnalogValue", "historic").accepts_filters


def test_lookup_resolves_each_class_and_name_on_its_own(repo) -> None:
    repo.extend(L.AnalogValues, historic=_noop)
    registry = repo._extensions

    assert registry.lookup("AnalogValue", "historic").fn is _noop
    assert registry.lookup("Terminal", "historic") is None
    assert registry.lookup("AnalogValue", "other") is None
    assert set(registry._resolved) == {
        ("AnalogValue", "historic"),
        ("Terminal", "historic"),
        ("AnalogValue", "other"),
    }


def test_lookup_without_a_namespace_matches_the_exact_class(repo) -> None:
    bare = CIMRepository(repo.db, namespace_mode="explicit")
    bare.extend(L.AnalogValues, historic=_noop)

    assert bare._extensions.lookup("AnalogValue", "historic").fn is _noop
    assert bare._extensions.lookup("AnalogValue", "other") is None
    assert bare._extensions.lookup("Terminal", "historic") is None


def test_an_exact_registration_does_not_walk_the_ontology(repo, monkeypatch) -> None:
    repo.extend(L.AnalogValues, historic=_noop)

    def chain(*_):
        raise AssertionError("the ontology chain was walked")

    monkeypatch.setattr(repo._ontology, "chain", chain)

    assert repo._extensions.lookup("AnalogValue", "historic").fn is _noop


def test_missing_names_every_class_that_has_the_method(repo) -> None:
    repo.extend(L.Terminals, historic=_noop)
    repo.extend(L.AnalogValues, historic=_noop)

    error = repo._extensions.missing("historic", "Analog")

    assert str(error) == (
        "'historic' is registered for AnalogValue, Terminal collections, "
        "not for a collection of Analog."
    )


def test_reserved_names_are_the_public_names_of_both_collection_types() -> None:
    reserved = _reserved_names()

    assert isinstance(reserved, frozenset)
    assert {"create", "is_loaded", "loaded_count"} <= reserved  # LazyList only
    assert {"count", "first", "all", "where"} <= reserved
    assert not [name for name in reserved if name.startswith("_")]


# ======================================================
# ctx.new, directly
# ======================================================


def test_new_needs_a_namespace(repo) -> None:
    bare = CIMRepository(repo.db, namespace_mode="explicit")
    ctx = CollectionContext(bare, "AnalogValue", None, None)

    with pytest.raises(ValueError) as error:
        ctx.new()

    assert str(error.value) == "Repository has no default_namespace to build objects."


def test_new_lists_every_unknown_field_sorted(repo) -> None:
    ctx = CollectionContext(repo, "AnalogValue", None, None)

    with pytest.raises(TypeError) as error:
        ctx.new(shape=1, colour="red")

    assert str(error.value) == "AnalogValue has no ontology field(s): colour, shape"


@pytest.mark.parametrize(
    "association, shown", [(None, ""), ("AnalogValues", "AnalogValues")]
)
def test_new_names_the_association_when_the_owner_does_not_fit(
    repo, association, shown
) -> None:
    terminal = repo.from_mRID("TERM-1-1")
    ctx = CollectionContext(repo, "AnalogValue", association, None)

    with pytest.raises(ValueError, match=f"for '{shown}' "):
        ctx.new(terminal)


# ======================================================
# Binding to a collection
# ======================================================


def test_filters_the_method_cannot_take_say_what_to_do(telemetry) -> None:
    query = telemetry.query(L.Analogs).AnalogValues.where(F.value > 3)

    with pytest.raises(ValueError) as error:
        query.historic

    assert str(error.value) == (
        "'historic' was given filters on the AnalogValue collection itself. "
        "Register it with accepts_filters=True to receive them in ctx.filters, "
        "or pass them as arguments."
    )


def test_a_collection_without_an_owner_resolves_from_its_elements(repo) -> None:
    inspect = _Recorder()
    repo.extend(L.Analogs, inspect=inspect)
    analog = repo.from_mRID("P-1")

    result = LazyList(repo, [analog.uri]).inspect("x", key=1)

    assert result is inspect.result
    ctx, args, kwargs = inspect.calls[-1]
    assert (args, kwargs) == (("x",), {"key": 1})
    assert ctx.repo is repo
    assert ctx.target_class == "Analog"
    assert ctx.association is None
    assert ctx.owners() is None
    assert ctx.filters == ()


def test_an_empty_collection_without_an_owner_explains_itself(repo) -> None:
    repo.extend(L.Analogs, inspect=_Recorder())

    with pytest.raises(AttributeError) as error:
        LazyList(repo, []).inspect

    assert str(error.value) == (
        "Cannot resolve 'inspect': the collection is empty and has no owner, "
        "so the class of its elements is unknown."
    )


@pytest.mark.parametrize(
    "owner", [{"owner_uri": "urn:x"}, {"field_name": "Measurements"}]
)
def test_half_an_owner_is_no_owner(repo, owner) -> None:
    inspect = _Recorder()
    repo.extend(L.Analogs, inspect=inspect)
    analog = repo.from_mRID("P-1")

    LazyList(repo, [analog.uri], **owner).inspect()

    assert inspect.ctx.target_class == "Analog"
    assert inspect.ctx.association is None
    assert inspect.ctx.owners() is None


def test_a_cached_owner_is_not_loaded_again(repo, monkeypatch) -> None:
    historic = _Recorder()
    repo.extend(L.AnalogValues, historic=historic)
    analog = repo.from_mRID("P-1")

    def fail(uri):
        raise AssertionError(f"{uri} was loaded again")

    monkeypatch.setattr(repo, "from_uri", fail)

    analog.AnalogValues.historic()

    assert historic.ctx.owners() == [analog]


def test_an_owner_that_is_not_cached_is_loaded(repo) -> None:
    uri = repo.from_mRID("P-1").uri
    fresh = _reopen(repo)
    historic = _Recorder()
    fresh.extend(L.AnalogValues, historic=historic)

    LazyList(fresh, [], owner_uri=uri, field_name="AnalogValues").historic()

    (owner,) = historic.ctx.owners()
    assert owner.mRID == "P-1"


def test_the_owner_class_defaults_to_the_type_of_the_owner(repo) -> None:
    """`Analog.Terminal` ranges over ACDCTerminal, which its name alone does not say."""
    inspect = _Recorder()
    repo.extend(L.ACDCTerminals, inspect=inspect)
    analog = repo.from_mRID("P-1")

    LazyList(repo, [], owner_uri=analog.uri, field_name="Terminal").inspect()

    assert inspect.ctx.target_class == "ACDCTerminal"


def test_an_explicit_owner_class_wins_over_the_type_of_the_owner(repo) -> None:
    inspect = _Recorder()
    repo.extend(L.Terminals, accepts_filters=True, inspect=inspect)
    analog = repo.from_mRID("P-1")
    owned = LazyList(
        repo, [], owner_uri=analog.uri, field_name="Terminal", owner_class="Terminal"
    )

    owned.inspect()
    owned.where(F.name == "x").inspect()

    assert [call[0].target_class for call in inspect.calls] == ["Terminal"] * 2


def test_a_query_follows_ontology_ranges_from_its_root(repo) -> None:
    inspect = _Recorder()
    repo.extend(L.ACDCTerminals, inspect=inspect)

    repo.query(L.Analogs).Terminal.inspect()

    assert inspect.ctx.target_class == "ACDCTerminal"
    assert inspect.ctx.association == "Terminal"


# ======================================================
# Following associations through the ontology
# ======================================================


def test_traversal_class_takes_the_range_the_ontology_declares(repo) -> None:
    assert _traversal_class(repo, "Analog", ("Terminal",)) == "ACDCTerminal"


def test_traversal_class_falls_back_to_the_singular_name(repo) -> None:
    assert _traversal_class(repo, "Analog", ("Bars",)) == "Bar"
    assert _traversal_class(repo, None, ("AnalogValues",)) == "AnalogValue"


def test_traversal_class_of_no_segments_is_the_root(repo) -> None:
    assert _traversal_class(repo, "Analog", ()) == "Analog"
    assert _traversal_class(repo, None, ()) == ""


def test_range_class_is_the_local_name_of_the_declared_range(repo) -> None:
    assert _range_class(repo, "Analog", "Terminal") == "ACDCTerminal"
    assert _range_class(repo, "Terminal", "ConnectivityNode") == "ConnectivityNode"


def test_range_class_does_not_consult_the_ontology_without_a_class_or_namespace(
    repo, monkeypatch
) -> None:
    def fail(*_):
        raise AssertionError("the ontology was consulted")

    monkeypatch.setattr(repo._ontology, "ontology_schema_for", fail)

    assert _range_class(repo, None, "Terminal") is None
    assert _range_class(repo, "", "Terminal") is None
    bare = CIMRepository(repo.db, namespace_mode="explicit")
    bare._ontology = repo._ontology
    assert _range_class(bare, "Analog", "Terminal") is None


def test_range_class_is_none_without_a_class_range(repo) -> None:
    assert _range_class(repo, "Analog", "name") is None  # a datatype
    assert _range_class(repo, "Analog", "nothing") is None  # undeclared
    assert _range_class(repo, None, "Terminal") is None
    assert _range_class(repo, "", "Terminal") is None
    bare = CIMRepository(repo.db, namespace_mode="explicit")
    assert _range_class(bare, "Analog", "Terminal") is None


# ======================================================
# LazyList attribute access
# ======================================================


def test_an_unknown_name_on_a_lazy_list_is_a_plain_attribute_error(repo) -> None:
    repo.extend(L.AnalogValues, historic=_noop)
    values = repo.from_mRID("P-1").AnalogValues

    with pytest.raises(AttributeError) as error:
        values.nothing

    assert str(error.value) == "'LazyList' object has no attribute 'nothing'"
    assert not hasattr(values, "nothing")


def test_a_lazy_list_without_a_repository_has_no_extensions() -> None:
    bare = LazyList.__new__(LazyList)

    with pytest.raises(AttributeError) as error:
        bare.historic

    assert str(error.value) == "'LazyList' object has no attribute 'historic'"


def test_private_names_never_resolve_as_extensions(repo) -> None:
    repo._extensions.names.add("_hidden")
    values = repo.from_mRID("P-1").AnalogValues

    with pytest.raises(AttributeError) as error:
        values._hidden

    assert str(error.value) == "'LazyList' object has no attribute '_hidden'"


@pytest.mark.parametrize(
    "owner", [{"owner_uri": "urn:x"}, {"field_name": "AnalogValues"}]
)
def test_filtering_half_an_owner_remembers_no_origin(repo, owner) -> None:
    query = LazyList(repo, ["urn:a"], **owner).where(F.value > 3)

    assert query._origin is None


def test_filtering_a_collection_remembers_where_it_came_from(repo) -> None:
    analog = repo.from_mRID("P-1")

    filtered = analog.AnalogValues.where(F.value > 3)

    assert filtered._origin == _CollectionOrigin(
        analog.uri, "AnalogValues", f"{CIM100}Analog"
    )
    assert LazyList(repo, ["urn:a"]).where(F.value > 3)._origin is None
