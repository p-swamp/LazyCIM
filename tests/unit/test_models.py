"""Unit tests for DynamicCIMObject's attribute resolution and identity."""

import pytest

from lazycim import CIMRepository
from lazycim.models import DynamicCIMObject, DynamicModelFactory

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import sample_cim_graph

LINE_URI = "http://grid/Line_1"
POINT_1_URI = "http://grid/Point_1"


@pytest.fixture
def repo() -> CIMRepository:
    return CIMRepository(RecordingRDFStore(sample_cim_graph()))


# ======================================================
# Attribute resolution
# ======================================================


def test_exact_field_lookup(repo):
    assert repo.from_uri(LINE_URI).mRID == "LINE-NIDAROS-STJORDAL"


def test_case_insensitive_lookup(repo):
    line = repo.from_uri(LINE_URI)

    assert line.mrid == line.mRID
    assert line.MRID == line.mRID


def test_singular_and_plural_lookup(repo):
    line = repo.from_uri(LINE_URI)

    assert line.Terminal is line.Terminals


@pytest.mark.parametrize(
    ("alias", "field"),
    [
        ("x", "xPosition"),
        ("y", "yPosition"),
        ("seq", "sequenceNumber"),
        ("sequence_number", "sequenceNumber"),
    ],
)
def test_cim_abbreviation_aliases(repo, alias, field):
    point = repo.from_uri(POINT_1_URI)

    assert getattr(point, alias) == getattr(point, field)


@pytest.mark.parametrize("alias", ["points", "position", "positions"])
def test_position_point_aliases(repo, alias):
    location = repo.from_uri(LINE_URI).Location.load()

    assert getattr(location, alias) is location.PositionPoints


def test_unknown_attribute_raises(repo):
    with pytest.raises(
        AttributeError, match=r"^'ACLineSegment' object has no attribute 'nonsense'$"
    ):
        repo.from_uri(LINE_URI).nonsense


def test_private_attribute_raises(repo):
    with pytest.raises(AttributeError, match="_not_a_field"):
        repo.from_uri(LINE_URI)._not_a_field


@pytest.mark.parametrize(
    ("name", "expected"),
    [
        ("Switches", "switch"),  # asked for the plural of a singular field
        ("Lines", "line"),
        ("Terminal", "terminals"),  # asked for the singular of a plural field
        ("Box", "boxes"),
    ],
)
def test_plural_and_singular_resolve_in_both_directions(name, expected):
    model = DynamicModelFactory().get_or_create(
        "Thing", {"Switch": str, "Line": str, "Terminals": str, "Boxes": str}
    )
    thing = model.model_validate(
        {"Switch": "switch", "Line": "line", "Terminals": "terminals", "Boxes": "boxes"}
    )

    assert getattr(thing, name) == expected


@pytest.mark.parametrize(
    ("field", "alias"),
    [
        ("xposition", "x"),
        ("PositionPoint", "points"),
        ("positionPoint", "position"),
        ("positionpoints", "positions"),
    ],
)
def test_aliases_ignore_the_case_and_number_of_the_field(field, alias):
    model = DynamicModelFactory().get_or_create("Holder", {field: str})

    assert getattr(model.model_validate({field: "value"}), alias) == "value"


def test_tracking_attributes_default_to_none():
    """The tracking slots read as None on a detached object rather than raising."""
    obj = DynamicCIMObject()

    assert obj._repo is None
    assert obj._uri is None
    assert obj._rdf_type is None


def test_z_alias_resolves_when_present():
    factory = DynamicModelFactory()
    model = factory.get_or_create("PositionPoint", {"zPosition": float})
    point = model.model_validate({"zPosition": 1.5})

    assert point.z == 1.5


# ======================================================
# Identity and representation
# ======================================================


def test_uri_and_repo_properties(repo):
    line = repo.from_uri(LINE_URI)

    assert line.uri == LINE_URI
    assert line.repo is repo


def test_detached_object_has_no_uri_or_repo():
    obj = DynamicCIMObject()

    assert obj.uri is None
    assert obj.repo is None


def test_a_validated_object_has_no_uri_or_repo_either():
    """model_validate builds the object without calling __init__."""
    obj = DynamicModelFactory().get_or_create("Analog", {}).model_validate({})

    assert obj.uri is None
    assert obj.repo is None
    assert obj._rdf_type is None


def test_repr_prefers_mrid_then_name_then_uri():
    assert repr(DynamicCIMObject(mRID="M1")) == "DynamicCIMObject(mRID='M1')"

    named = DynamicCIMObject(name="Named")
    assert repr(named) == "DynamicCIMObject(mRID='Named')"

    assert repr(DynamicCIMObject()) == "DynamicCIMObject(mRID=None)"

    located = DynamicCIMObject()
    located._uri = "http://grid/x"
    assert repr(located) == "DynamicCIMObject(mRID='http://grid/x')"


def test_objects_compare_by_uri(repo):
    assert repo.from_uri(LINE_URI) == repo.from_uri(LINE_URI)


def _identified(mrid: str | None, uri: str | None) -> DynamicCIMObject:
    obj = DynamicCIMObject(mRID=mrid)
    obj._uri = uri
    return obj


@pytest.mark.parametrize(
    ("left", "right", "equal"),
    [
        (("A", "http://grid/1"), ("B", "http://grid/1"), True),
        (("A", "http://grid/1"), ("A", "http://grid/2"), False),
        (("A", "http://grid/1"), ("A", None), True),
        ((None, "http://grid/1"), ("A", "http://grid/1"), True),
    ],
    ids=["same-uri", "different-uri", "one-uri-same-mrid", "one-mrid-same-uri"],
)
def test_a_uri_on_both_sides_decides_equality_before_the_mrid(left, right, equal):
    assert (_identified(*left) == _identified(*right)) is equal


def test_objects_compare_by_mrid_when_uris_are_absent():
    factory = DynamicModelFactory()
    model = factory.get_or_create("Analog", {"mRID": str})

    assert model(mRID="A") == model(mRID="A")
    assert model(mRID="A") != model(mRID="B")


def test_objects_fall_back_to_field_equality_without_identity():
    factory = DynamicModelFactory()
    model = factory.get_or_create("Analog", {"value": float})

    assert model(value=1.0) == model(value=1.0)
    assert model(value=1.0) != model(value=2.0)


def test_object_compares_equal_to_a_lazy_proxy(repo):
    line = repo.from_uri(LINE_URI)
    terminal = line.Terminals[0]

    # terminal.ConductingEquipment is a LazyObject pointing back at the line.
    assert line == terminal.ConductingEquipment


def test_object_is_not_equal_to_an_unrelated_value(repo):
    assert repo.from_uri(LINE_URI) != "LINE-NIDAROS-STJORDAL"


# ======================================================
# refresh
# ======================================================


def test_refresh_returns_the_same_object(repo):
    line = repo.from_uri(LINE_URI)

    assert line.refresh() is line


def test_refresh_works_for_an_object_without_an_mrid(repo):
    point = repo.from_uri(POINT_1_URI)
    assert point.mRID is None

    assert point.refresh() is point


def test_refresh_reloads_a_detached_copy_by_mrid(repo):
    copy = DynamicCIMObject(mRID="LINE-NIDAROS-STJORDAL")
    copy._repo = repo

    refreshed = copy.refresh()

    assert refreshed is repo.from_uri(LINE_URI)
    assert refreshed is not copy


def test_refresh_reloads_a_detached_copy_by_uri(repo):
    copy = DynamicCIMObject()
    copy._repo = repo
    copy._uri = POINT_1_URI

    assert copy.refresh() is repo.from_uri(POINT_1_URI)


def test_refresh_is_a_no_op_when_detached():
    obj = DynamicCIMObject(mRID="M1")

    assert obj.refresh() is obj


def test_refresh_is_a_no_op_without_identity(repo):
    obj = DynamicCIMObject()
    obj._repo = repo

    assert obj.refresh() is obj


# ======================================================
# delete
# ======================================================


def test_delete_marks_the_object_on_its_repository(repo):
    line = repo.from_uri(LINE_URI)

    line.delete()

    assert repo.status().deleted == [line]


def test_delete_requires_a_repository():
    with pytest.raises(ValueError, match=r"^Object is not attached to a repository\.$"):
        DynamicCIMObject(mRID="M1").delete()


def test_each_object_has_its_own_terms_and_values_by_predicate():
    first = DynamicCIMObject()
    second = DynamicCIMObject()

    first._terms["p"] = ()
    first._values_by_predicate["p"] = 1

    assert second._terms == {}
    assert second._values_by_predicate == {}
