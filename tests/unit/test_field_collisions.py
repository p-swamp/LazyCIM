"""A short name two predicates can mean: when it is a choice, and when it is not.

A field of another namespace that conflicts with nothing is just a field: on a
``cim:ACLineSegment``, ``line.shortName`` is ``eu:IdentifiedObject.shortName``
with no prefix and no warning. A choice arises only on a real conflict: two
predicates of that name, in different namespaces, both applicable to the class.
"""

from __future__ import annotations

import warnings
from contextlib import contextmanager

import pytest
from rdflib import Literal, URIRef

from lazycim import AmbiguousNameError, AmbiguousNameWarning, CIMRepository, F, L

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import RDF_TYPE
from ..fixtures.namespaces import (
    CIM,
    EU,
    EU_DATA,
    LINE,
    LINE_2,
    NODE,
    TERMINAL,
    bound_multi_namespace_graph,
    eu_only_short_name_graph,
)

CIM_SHORT = f"{CIM}IdentifiedObject.shortName"
EU_SHORT = f"{EU}IdentifiedObject.shortName"


def make(graph=None, **options):
    graph = graph if graph is not None else bound_multi_namespace_graph()
    store = RecordingRDFStore(graph)
    options.setdefault("default_namespace", CIM)
    # The graph states eu: under a second IRI too, which has its own warning
    # (test_namespace_aliases.py); these are about the short name alone.
    options.setdefault("namespace_aliases", "off")
    return CIMRepository(store, **options), store


def stated(store, subject, predicate):
    return set(store.graph.objects(URIRef(subject), URIRef(predicate)))


@contextmanager
def no_warnings():
    """Fail the test on any warning raised inside the block."""
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


# ======================================================
# What the ontology says a name can mean
# ======================================================


def test_the_ontology_lists_every_predicate_a_short_name_can_mean():
    repo, _ = make()

    fields = repo._ontology.field_predicates_for(f"{CIM}ACLineSegment")

    # Leaf first, ancestors after; the last is what the name always meant.
    assert fields["shortName"] == (CIM_SHORT, EU_SHORT)
    assert fields["name"] == (f"{CIM}IdentifiedObject.name",)
    assert fields["mRID"] == (f"{CIM}IdentifiedObject.mRID",)


def test_a_name_two_classes_of_one_namespace_declare_lists_both():
    repo, _ = make()

    fields = repo._ontology.field_predicates_for(f"{CIM}Terminal")

    assert fields["name"] == (f"{CIM}Terminal.name", f"{CIM}IdentifiedObject.name")


def test_a_class_the_ontology_does_not_know_still_has_an_mrid():
    repo, _ = make()

    assert repo._ontology.field_predicates_for(f"{CIM}Nothing") == {
        "mRID": (f"{CIM}IdentifiedObject.mRID",)
    }


def test_the_field_predicates_are_cached_and_dropped_with_the_ontology():
    repo, _ = make()
    repo._ontology.field_predicates_for(f"{CIM}ACLineSegment")

    with repo.measure() as work:
        repo._ontology.field_predicates_for(f"{CIM}ACLineSegment")
    assert work.queries == 0

    repo.invalidate_caches()
    with repo.measure() as work:
        repo._ontology.field_predicates_for(f"{CIM}ACLineSegment")
    assert work.queries > 0


def test_a_model_knows_the_predicates_of_its_fields():
    repo, _ = make()

    line = repo.from_uri(LINE)

    assert type(line)._field_predicates["shortName"] == (CIM_SHORT, EU_SHORT)
    assert type(line)._field_predicates["r"] == (f"{CIM}Conductor.r",)


def test_an_object_knows_what_each_predicate_holds():
    repo, _ = make()

    line = repo.from_uri(LINE)

    assert line._values_by_predicate[EU_SHORT] == "L1"
    assert line._values_by_predicate[f"{CIM}IdentifiedObject.name"] == "Line 1"
    terminal = repo.from_uri(TERMINAL)
    assert terminal._values_by_predicate[f"{CIM}Terminal.ConductingEquipment"] == line


# ======================================================
# No conflict: transparent
# ======================================================


@pytest.fixture
def transparent():
    return make(eu_only_short_name_graph())


def test_a_field_of_another_namespace_reads_by_its_short_name(transparent):
    repo, _ = transparent

    with no_warnings():
        assert repo.from_uri(LINE).shortName == "L1"


def test_a_field_of_another_namespace_is_written_in_its_own_namespace(transparent):
    repo, store = transparent

    with no_warnings():
        repo.from_uri(LINE).shortName = "X"
        repo.commit()

    assert stated(store, LINE, EU_SHORT) == {Literal("X")}
    assert not stated(store, LINE, CIM_SHORT)


def test_a_field_of_another_namespace_is_set_for_the_first_time_in_its_own_namespace(
    transparent,
):
    repo, store = transparent

    with no_warnings():
        repo.from_uri(NODE).shortName = "N"
        repo.commit()

    assert stated(store, NODE, EU_SHORT) == {Literal("N")}


def test_an_object_is_created_with_a_field_of_another_namespace(transparent):
    repo, store = transparent

    with no_warnings():
        line = repo.L.ACLineSegment(name="New", shortName="S")
        repo.commit()

    assert stated(store, line.uri, EU_SHORT) == {Literal("S")}
    assert stated(store, line.uri, RDF_TYPE) == {URIRef(f"{CIM}ACLineSegment")}


def test_a_field_of_another_namespace_is_filtered_by_its_short_name(transparent):
    repo, _ = transparent

    with no_warnings():
        found = repo.query(L.ACLineSegments).where(F.shortName == "L1").all()

    assert [line.uri for line in found] == [LINE]


def test_a_second_edit_replaces_the_first(transparent):
    repo, store = transparent
    line = repo.from_uri(LINE)

    line.shortName = "X"
    repo.commit()
    line.shortName = "Y"
    repo.commit()

    assert stated(store, LINE, EU_SHORT) == {Literal("Y")}


# ======================================================
# A real conflict: the policy decides
# ======================================================


def set_short_name(repo):
    repo.from_uri(NODE).shortName = "N"
    repo.commit()


def test_a_new_value_for_a_name_two_namespaces_declare_warns_and_keeps_todays_pick():
    repo, store = make()

    with pytest.warns(AmbiguousNameWarning) as caught:
        set_short_name(repo)

    # What the name always meant: the last declared, eu:'s.
    assert stated(store, NODE, EU_SHORT) == {Literal("N")}
    message = str(caught[0].message)
    assert "cim:IdentifiedObject.shortName" in message
    assert "eu:IdentifiedObject.shortName" in message
    assert "write the qualified name" in message


def test_the_search_order_settles_a_conflict_silently_in_order_mode():
    repo, store = make(search_order=["cim", "eu"], ambiguity="order")

    with no_warnings():
        repo.from_uri(NODE).shortName = "N"
        repo.commit()

    assert stated(store, NODE, CIM_SHORT) == {Literal("N")}
    assert not stated(store, NODE, EU_SHORT)


def test_the_search_order_settles_a_conflict_with_a_warning_in_warn_mode():
    repo, store = make(search_order=["cim", "eu"])

    with pytest.warns(AmbiguousNameWarning):
        set_short_name(repo)

    assert stated(store, NODE, CIM_SHORT) == {Literal("N")}


def test_a_conflict_raises_in_strict_mode():
    repo, store = make(ambiguity="strict")
    node = repo.from_uri(NODE)

    node.shortName = "N"
    with pytest.raises(AmbiguousNameError, match="shortName"):
        repo.commit()

    assert not stated(store, NODE, EU_SHORT)


def test_an_object_that_states_one_of_them_keeps_that_one_without_a_word():
    """LINE states eu:'s, so replacing the value is not a choice."""
    repo, store = make()

    with no_warnings():
        repo.from_uri(LINE).shortName = "X"
        repo.commit()

    assert stated(store, LINE, EU_SHORT) == {Literal("X")}
    assert not stated(store, LINE, CIM_SHORT)


def test_an_object_created_with_a_conflicting_name_follows_the_policy():
    repo, store = make(ambiguity="strict")

    repo.L.ACLineSegment(name="N", shortName="S")
    with pytest.raises(AmbiguousNameError):
        repo.commit()
    assert not list(store.graph.triples((None, URIRef(EU_SHORT), Literal("S"))))


def both_stated():
    graph = bound_multi_namespace_graph()
    graph.add((URIRef(LINE), URIRef(CIM_SHORT), Literal("from cim")))
    return graph


def test_reading_an_object_that_states_both_follows_the_policy():
    repo, _ = make(both_stated())

    with pytest.warns(AmbiguousNameWarning, match="cim:IdentifiedObject.shortName"):
        line = repo.from_uri(LINE)

    assert line.shortName == "L1"
    assert line._values_by_predicate[CIM_SHORT] == "from cim"
    assert line._values_by_predicate[EU_SHORT] == "L1"


def test_reading_an_object_that_states_both_takes_the_search_order_first():
    repo, _ = make(both_stated(), search_order=["cim"], ambiguity="order")

    assert repo.from_uri(LINE).shortName == "from cim"


def test_reading_an_object_that_states_both_raises_in_strict_mode():
    repo, _ = make(both_stated(), ambiguity="strict")

    with pytest.raises(AmbiguousNameError):
        repo.from_uri(LINE)


def test_the_edit_of_an_object_that_states_both_follows_the_policy_it_was_read_with():
    repo, store = make(both_stated(), search_order=["cim"], ambiguity="order")
    line = repo.from_uri(LINE)

    line.shortName = "X"
    repo.commit()

    assert stated(store, LINE, CIM_SHORT) == {Literal("X")}
    assert stated(store, LINE, EU_SHORT) == {Literal("L1")}


# ======================================================
# One namespace, two predicates: not a conflict
# ======================================================


def test_two_predicates_of_one_namespace_never_warn_and_read_the_ancestors():
    repo, _ = make()

    with no_warnings():
        terminal = repo.from_uri(TERMINAL)

    # IdentifiedObject.name and Terminal.name are both stated: the name has
    # always been the ancestor's, whatever order the rows arrive in.
    assert terminal.name == "Terminal 1"
    assert terminal._values_by_predicate[f"{CIM}Terminal.name"] == "T1 (Terminal.name)"


def test_the_only_predicate_stated_is_the_value_whatever_its_namespace():
    repo, _ = make()

    assert repo.from_uri(LINE_2).shortName == "L2"


# ======================================================
# The decision itself
# ======================================================


def test_no_predicate_is_known_for_a_name_the_class_does_not_have():
    repo, _ = make()

    assert repo._field_predicate(f"{CIM}ACLineSegment", "nosuch") is None
    assert repo._field_predicate(None, "nosuch") is None


def test_held_predicates_of_an_unknown_class_prefer_the_default_namespace_then_the_last():
    repo, _ = make()
    other = "http://other/ns#Thing.name"
    zzz = "http://zzz/ns#Thing.name"

    assert repo._field_predicate(None, "name", [other, f"{CIM}Thing.name"]) == (
        f"{CIM}Thing.name"
    )
    assert repo._field_predicate(None, "name", [other, zzz]) == zzz
    assert repo._field_predicate(None, "name", [other]) == other


def test_a_predicate_held_but_not_declared_does_not_decide():
    """A predicate of a namespace the ontology never declares is not applicable."""
    repo, _ = make()
    stray = f"{EU_DATA}IdentifiedObject.shortName"

    picked = repo._field_predicate(f"{CIM}ACLineSegment", "shortName", [stray])

    assert picked in (CIM_SHORT, EU_SHORT)
