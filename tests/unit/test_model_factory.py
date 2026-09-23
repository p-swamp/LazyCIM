"""Unit tests for DynamicModelFactory, which needs no graph at all."""

import pytest
from loguru import logger
from pydantic import ValidationError

from lazycim.models import DynamicModelFactory


@pytest.fixture
def captured_warnings():
    """Collect loguru WARNING messages emitted inside the ``with`` block."""
    messages: list[str] = []
    sink_id = logger.add(
        lambda msg: messages.append(msg.record["message"]), level="WARNING"
    )
    try:
        yield messages
    finally:
        logger.remove(sink_id)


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


def test_get_or_create_warns_on_new_discovered_fields(captured_warnings):
    """A new non-ontology field introduced to a model must trigger a warning."""
    factory = DynamicModelFactory()
    factory.get_or_create("Widget", {"mRID": str, "extra": int})

    assert any("Widget" in m and "extra" in m for m in captured_warnings)


def test_get_or_create_no_warning_for_ontology_only_fields(captured_warnings):
    """Fields declared entirely by the ontology must never trigger a warning."""
    factory = DynamicModelFactory()
    factory.get_or_create(
        "Widget",
        {"mRID": str, "count": int},
        ontology_field_names=frozenset({"mRID", "count"}),
    )

    assert not captured_warnings


def test_get_or_create_no_duplicate_warning_on_cache_hit():
    """Reloading a class with already-known fields must not re-warn."""
    factory = DynamicModelFactory()
    factory.get_or_create("Widget", {"mRID": str, "extra": int})

    messages: list[str] = []
    sink_id = logger.add(
        lambda msg: messages.append(msg.record["message"]), level="WARNING"
    )
    try:
        factory.get_or_create("Widget", {"mRID": str, "extra": int})
    finally:
        logger.remove(sink_id)

    assert not messages


def test_get_or_create_ontology_only_stamps_strict_fields():
    """`get_or_create_ontology_only` marks exactly the ontology fields, plus mRID."""
    factory = DynamicModelFactory()

    model = factory.get_or_create_ontology_only("Analog", {"name": str, "value": float})

    assert model._ontology_fields == frozenset({"name", "value", "mRID"})
    assert factory.ontology_fields["Analog"] == frozenset({"name", "value", "mRID"})
