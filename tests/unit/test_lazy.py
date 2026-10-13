"""Unit tests for the lazy proxy containers and the CIM class tokens."""

import pytest

from lazycim.lazy import (
    CIMClass,
    CIMField,
    LazyGraphClasses,
    LazyList,
    LazyObject,
    _BoundCIMClass,
    _RepoBoundClasses,
)

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import CIM, sample_cim_graph

LINE_URI = "http://grid/Line_1"
TERM_1_URI = "http://grid/Term_1"
TERM_2_URI = "http://grid/Term_2"


@pytest.fixture
def repo():
    from lazycim import CIMRepository

    return CIMRepository(RecordingRDFStore(sample_cim_graph()))


# ======================================================
# LazyGraphClasses
# ======================================================


@pytest.mark.parametrize(
    ("requested", "expected"),
    [
        # Plain plural.
        ("ACLineSegments", "ACLineSegment"),
        ("Terminals", "Terminal"),
        # Already singular.
        ("ACLineSegment", "ACLineSegment"),
        # -ies -> -y.
        ("Batteries", "Battery"),
        # -ses -> drop "es", for stems that already end in s.
        ("Buses", "Bus"),
        ("Losses", "Loss"),
        # -ches, -shes and -xes -> drop "es", the inverse of pluralize().
        ("Switches", "Switch"),
        ("ProtectedSwitches", "ProtectedSwitch"),
        ("Bushes", "Bush"),
        ("Boxes", "Box"),
        # A trailing "ss" is part of the stem, not a plural.
        ("Class", "Class"),
    ],
)
def test_singularization(requested, expected):
    """`L.X` accepts both spellings; only the singular reaches the query."""
    token = getattr(LazyGraphClasses(), requested)

    assert isinstance(token, CIMClass)
    assert token.requested_name == requested
    assert token.class_name == expected


def test_class_catalog_rejects_private_names():
    with pytest.raises(AttributeError, match=r"^_private$"):
        LazyGraphClasses()._private


# ======================================================
# CIMField
# ======================================================


def test_a_class_token_names_a_field_by_attribute():
    token = LazyGraphClasses().ACLineSegment.r

    assert token == CIMField(class_name="ACLineSegment", field_name="r")


def test_a_field_token_on_a_plural_class_uses_the_singular_class():
    """`L.ACLineSegments.r` and `L.ACLineSegment.r` are the same rule key."""
    classes = LazyGraphClasses()

    assert classes.ACLineSegments.r == classes.ACLineSegment.r


def test_field_tokens_are_hashable_and_compare_by_value():
    classes = LazyGraphClasses()
    rules = {classes.ACLineSegment.r: 1}

    assert rules[classes.ACLineSegment.r] == 1
    assert classes.ACLineSegment.r != classes.ACLineSegment.x


def test_private_names_on_a_class_token_still_raise():
    """Copy, pickle and dataclass machinery probe dunders; they must not get fields."""
    with pytest.raises(AttributeError):
        LazyGraphClasses().ACLineSegment._private
    with pytest.raises(AttributeError):
        LazyGraphClasses().ACLineSegment.__deepcopy__


# ======================================================
# LazyObject
# ======================================================


def test_lazy_object_defers_loading_until_used(repo):
    proxy = LazyObject(repo, LINE_URI)

    assert proxy._cached is None
    assert repr(proxy) == f"<LazyObject uri={LINE_URI}>"
    assert str(proxy) == f"<LazyObject uri={LINE_URI}>"


def test_lazy_object_loads_once(repo):
    proxy = LazyObject(repo, LINE_URI)

    first = proxy.load()

    assert proxy._cached is first
    assert proxy.load() is first
    assert proxy() is first


def test_lazy_object_reprs_the_target_once_loaded(repo):
    proxy = LazyObject(repo, LINE_URI)
    proxy.load()

    assert repr(proxy) == repr(proxy.load())
    assert str(proxy) == str(proxy.load())


def test_lazy_object_forwards_attribute_reads(repo):
    assert LazyObject(repo, LINE_URI).name == "LINE-NIDAROS-STJORDAL"


def test_lazy_object_rejects_private_attribute_reads(repo):
    with pytest.raises(AttributeError, match=r"^_missing$"):
        LazyObject(repo, LINE_URI)._missing


def test_lazy_object_forwards_attribute_writes(repo):
    proxy = LazyObject(repo, LINE_URI)

    proxy.name = "RENAMED"

    assert proxy.load().name == "RENAMED"


def test_lazy_object_keeps_private_attributes_local(repo):
    proxy = LazyObject(repo, LINE_URI)

    proxy._marker = "local"

    assert proxy.__dict__["_marker"] == "local"
    assert proxy._cached is None  # Setting a private name must not force a load.


def test_lazy_object_dir_reflects_the_target(repo):
    assert "mRID" in dir(LazyObject(repo, LINE_URI))


def test_lazy_objects_compare_by_target_uri(repo):
    assert LazyObject(repo, LINE_URI) == LazyObject(repo, LINE_URI)
    assert LazyObject(repo, LINE_URI) != LazyObject(repo, TERM_1_URI)


def test_lazy_object_compares_equal_to_its_loaded_target(repo):
    proxy = LazyObject(repo, LINE_URI)

    assert proxy == repo.from_uri(LINE_URI)


def test_loaded_lazy_object_compares_against_plain_values(repo):
    proxy = LazyObject(repo, LINE_URI)
    proxy.load()

    assert proxy != "not an object"


def test_unloaded_lazy_object_is_unequal_to_a_value_without_a_uri(repo):
    assert LazyObject(repo, LINE_URI) != object()


# ======================================================
# LazyList
# ======================================================


def test_lazy_list_reports_its_size_without_loading(repo):
    collection = LazyList(repo, [TERM_1_URI, TERM_2_URI])

    assert len(collection) == 2
    assert collection.loaded_count == 0
    assert collection.is_loaded is False
    assert repr(collection) == "<LazyList count=2>"
    assert str(collection) == "<LazyList count=2>"


def test_lazy_list_loads_elements_individually(repo):
    collection = LazyList(repo, [TERM_1_URI, TERM_2_URI])

    collection[0]

    assert collection.loaded_count == 1
    assert collection.is_loaded is False


def test_lazy_list_reports_fully_loaded(repo):
    collection = LazyList(repo, [TERM_1_URI, TERM_2_URI])

    collection.load()

    assert collection.loaded_count == 2
    assert collection.is_loaded is True


def test_an_empty_lazy_list_is_never_loaded(repo):
    """`is_loaded` on an empty collection is False, not vacuously True."""
    assert LazyList(repo, []).is_loaded is False


def test_lazy_list_caches_each_element(repo):
    collection = LazyList(repo, [TERM_1_URI, TERM_2_URI])

    assert collection[0] is collection[0]


def test_lazy_list_supports_slicing_and_iteration(repo):
    collection = LazyList(repo, [TERM_1_URI, TERM_2_URI])

    assert len(collection[0:1]) == 1
    assert [item.uri for item in collection] == [TERM_1_URI, TERM_2_URI]
    assert [item.uri for item in collection()] == [TERM_1_URI, TERM_2_URI]


def test_lazy_lists_compare_by_uri(repo):
    assert LazyList(repo, [TERM_1_URI]) == LazyList(repo, [TERM_1_URI])
    assert LazyList(repo, [TERM_1_URI]) != LazyList(repo, [TERM_2_URI])


def test_lazy_list_compares_against_a_plain_list(repo):
    collection = LazyList(repo, [TERM_1_URI])

    assert collection == [repo.from_uri(TERM_1_URI)]
    assert collection != "not a list"


@pytest.mark.parametrize(
    "owner",
    [{}, {"owner_uri": LINE_URI}, {"field_name": "Terminals"}],
    ids=["no-owner", "no-field", "no-owner-uri"],
)
def test_unattached_collection_cannot_accept_relationships(repo, owner):
    """Without both an owner and a field there is no predicate to write."""
    collection = LazyList(repo, [TERM_1_URI], **owner)

    with pytest.raises(
        ValueError, match=r"^This collection cannot accept new relationships\.$"
    ):
        collection.add(repo.from_uri(TERM_2_URI))


# ======================================================
# Repository-bound class tokens
# ======================================================


def test_bound_cim_class_repr(repo):
    assert repr(_BoundCIMClass(repo, "Analog")) == "<BoundCIMClass Analog>"


def test_repo_bound_classes_singularize(repo):
    bound = _RepoBoundClasses(repo).Analogs

    assert isinstance(bound, _BoundCIMClass)
    assert bound.class_name == "Analog"


def test_repo_bound_classes_reject_private_names(repo):
    with pytest.raises(AttributeError, match=r"^_private$"):
        _RepoBoundClasses(repo)._private


def test_repository_exposes_bound_classes(repo):
    assert repo.L.Terminals.class_name == "Terminal"


def test_cim_namespace_constant_is_used_by_the_fixtures():
    assert CIM.endswith("#")
