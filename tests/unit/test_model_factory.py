"""Unit tests for DynamicModelFactory, which needs no graph at all."""

import pytest
from pydantic import ValidationError

from lazycim.models import DynamicModelFactory


def test_discovered_field_widens_int_to_float():
    """A non-ontology field first seen as int must widen to float, not raise."""
    factory = DynamicModelFactory()
    factory.get_or_create("Meter", {"mRID": str, "level": int})

    model = factory.get_or_create("Meter", {"mRID": str, "level": float})
    obj = model.model_validate({"mRID": "M1", "level": 3.7})

    assert obj.level == 3.7


def test_ontology_field_never_widens():
    """An ontology-declared int field must never be widened to float."""
    factory = DynamicModelFactory()
    factory.get_or_create(
        "Meter",
        {"mRID": str, "count": int},
        ontology_field_names=frozenset({"mRID", "count"}),
    )

    model = factory.get_or_create(
        "Meter",
        {"mRID": str, "count": float},
        ontology_field_names=frozenset({"mRID", "count"}),
    )

    with pytest.raises(ValidationError):
        model.model_validate({"mRID": "M1", "count": 3.7})


def test_get_or_create_warns_on_new_discovered_fields(captured_logs):
    """A new non-ontology field introduced to a model must trigger a warning."""
    factory = DynamicModelFactory()
    factory.get_or_create("Widget", {"mRID": str, "extra": int})

    # Called directly, the factory knows of no ontology field, mRID included.
    assert captured_logs.messages("WARNING") == [
        (
            "Model 'Widget' has field(s) discovered from graph data, "
            "not declared in the ontology: ['extra', 'mRID']"
        )
    ]


def test_get_or_create_no_warning_for_ontology_only_fields(captured_logs):
    """Fields declared entirely by the ontology must never trigger a warning."""
    factory = DynamicModelFactory()
    factory.get_or_create(
        "Widget",
        {"mRID": str, "count": int},
        ontology_field_names=frozenset({"mRID", "count"}),
    )

    assert not captured_logs.messages("WARNING")


def test_get_or_create_no_duplicate_warning_on_cache_hit(captured_logs):
    """Reloading a class with already-known fields must not re-warn."""
    factory = DynamicModelFactory()
    factory.get_or_create("Widget", {"mRID": str, "extra": int})
    captured_logs.clear()

    factory.get_or_create("Widget", {"mRID": str, "extra": int})

    assert not captured_logs.messages("WARNING")


def test_building_a_model_is_traced(captured_logs):
    factory = DynamicModelFactory()

    factory.get_or_create("Widget", {"mRID": str, "extra": int})

    assert captured_logs.messages("TRACE") == [
        "Built model Widget with fields ['extra', 'mRID']"
    ]


def test_get_or_create_ontology_only_stamps_strict_fields():
    """`get_or_create_ontology_only` marks exactly the ontology fields, plus mRID."""
    factory = DynamicModelFactory()

    model = factory.get_or_create_ontology_only("Analog", {"name": str, "value": float})

    assert model._ontology_fields == frozenset({"name", "value", "mRID"})
    assert factory.ontology_fields["Analog"] == frozenset({"name", "value", "mRID"})


def test_each_class_keeps_its_own_fields():
    factory = DynamicModelFactory()
    factory.get_or_create("A", {"only_a": int})

    model_b = factory.get_or_create("B", {"only_b": int})

    assert set(model_b.model_fields) == {"mRID", "only_b"}


def test_an_ontology_field_of_one_class_does_not_freeze_another():
    """Only the class that declares a field refuses to widen it."""
    factory = DynamicModelFactory()
    factory.get_or_create(
        "A", {"level": int}, ontology_field_names=frozenset({"level"})
    )
    factory.get_or_create("B", {"level": int})

    model_b = factory.get_or_create("B", {"level": float})

    assert model_b.model_validate({"level": 2.5}).level == 2.5


def test_widening_a_field_is_not_reported_as_a_discovery(captured_logs):
    factory = DynamicModelFactory()
    factory.get_or_create("Meter", {"level": int})
    captured_logs.clear()

    factory.get_or_create("Meter", {"level": float})

    assert captured_logs.messages("WARNING") == []


def test_an_ontology_only_field_is_never_widened_or_reported(captured_logs):
    factory = DynamicModelFactory()
    factory.get_or_create_ontology_only("Analog", {"count": int})

    model = factory.get_or_create("Analog", {"count": float})

    assert captured_logs.messages("WARNING") == []
    with pytest.raises(ValidationError):
        model.model_validate({"count": 2.5})


def test_only_a_float_widens_a_discovered_int_field():
    factory = DynamicModelFactory()
    factory.get_or_create("Meter", {"level": int})

    factory.get_or_create("Meter", {"level": str})

    assert factory.known_fields["Meter"]["level"] is int


def test_a_new_field_always_rebuilds_the_model():
    factory = DynamicModelFactory()
    factory.get_or_create("Meter", {"level": int})

    model = factory.get_or_create("Meter", {"label": str})

    assert {"level", "label"} <= set(model.model_fields)
