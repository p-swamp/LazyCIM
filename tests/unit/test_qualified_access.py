"""Naming a field, class or namespace with its prefix, where a short name is not enough.

Short names stay the main API: a field of another namespace that conflicts with
nothing is reached by its short name. Qualified access settles the conflicts, and
is there for whoever wants to be explicit:

* ``obj["eu:IdentifiedObject.shortName"]``, a full IRI, or ``obj["IdentifiedObject.shortName"]``
* ``F["eu:IdentifiedObject.shortName"]``, ``F.eu.shortName``
* ``repo.query("eu:BoundaryPoint")``, ``L.eu.BoundaryPoints``, ``repo.L.eu.BoundaryPoint(...)``
"""

from __future__ import annotations

import warnings
from contextlib import contextmanager

import pytest
from rdflib import Literal, URIRef

from lazycim import (
    AmbiguousNameError,
    CIMRepository,
    F,
    L,
    NamespaceWarning,
    debug_object,
)
from lazycim.lazy import CIMClass, CIMField

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import RDF_TYPE, add_property
from ..fixtures.namespaces import (
    BOUNDARY_POINT,
    CIM,
    CU,
    EU,
    LINE,
    LINE_2,
    NODE,
    TERMINAL,
    bound_multi_namespace_graph,
    eu_only_short_name_graph,
)

CIM_SHORT = f"{CIM}IdentifiedObject.shortName"
EU_SHORT = f"{EU}IdentifiedObject.shortName"
CIM_NAME = f"{CIM}IdentifiedObject.name"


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
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        yield


def both_stated():
    """LINE states ``shortName`` in cim: and in eu:, a real conflict."""
    graph = bound_multi_namespace_graph()
    graph.add((URIRef(LINE), URIRef(CIM_SHORT), Literal("from cim")))
    return graph


@pytest.fixture
def conflicted():
    """Both stated on LINE; the search order puts eu: first, silently."""
    return make(both_stated(), search_order=["eu", "cim"])


@pytest.fixture
def transparent():
    return make(eu_only_short_name_graph())


# ======================================================
# obj[...]: reading
# ======================================================


def test_a_value_is_read_by_a_prefixed_name(transparent):
    repo, _ = transparent

    assert repo.from_uri(LINE)["eu:IdentifiedObject.shortName"] == "L1"


def test_a_value_is_read_by_a_full_iri(transparent):
    repo, _ = transparent

    assert repo.from_uri(LINE)[EU_SHORT] == "L1"


def test_a_value_is_read_by_owner_and_field(transparent):
    repo, _ = transparent

    assert repo.from_uri(LINE)["IdentifiedObject.name"] == "Line 1"


def test_a_name_without_a_namespace_or_owner_reads_the_field(transparent):
    repo, _ = transparent

    assert repo.from_uri(LINE)["name"] == "Line 1"


def test_a_name_that_is_no_field_is_a_key_error(transparent):
    repo, _ = transparent

    with pytest.raises(KeyError):
        repo.from_uri(LINE)["noSuchField"]


def test_qualified_access_reaches_the_value_the_short_name_hides(conflicted):
    repo, _ = conflicted
    line = repo.from_uri(LINE)

    assert line.shortName == "L1"
    assert line["cim:IdentifiedObject.shortName"] == "from cim"
    assert line["eu:IdentifiedObject.shortName"] == "L1"


def test_qualified_access_reads_what_a_refresh_brought_in(conflicted):
    repo, store = conflicted
    line = repo.from_uri(LINE)
    store.graph.set((URIRef(LINE), URIRef(CIM_SHORT), Literal("changed elsewhere")))

    repo.refresh(line)

    assert line["cim:IdentifiedObject.shortName"] == "changed elsewhere"


def test_a_pending_qualified_edit_survives_a_refresh(conflicted):
    repo, store = conflicted
    line = repo.from_uri(LINE)
    line["cim:IdentifiedObject.shortName"] = "edited here"
    store.graph.set((URIRef(LINE), URIRef(CIM_SHORT), Literal("changed elsewhere")))

    repo.refresh(line)

    assert line["cim:IdentifiedObject.shortName"] == "edited here"


def test_a_declared_predicate_the_object_does_not_state_reads_as_none(transparent):
    repo, _ = transparent

    assert repo.from_uri(NODE)["eu:IdentifiedObject.shortName"] is None


def test_a_predicate_nothing_declares_or_states_is_a_key_error(transparent):
    repo, _ = transparent

    with pytest.raises(KeyError, match=r"Nothing\.here"):
        repo.from_uri(LINE)["eu:Nothing.here"]


def test_an_unknown_prefix_is_a_key_error_that_lists_the_known_ones(transparent):
    repo, _ = transparent

    with pytest.raises(KeyError, match=r"zz.*known prefixes: .*eu"):
        repo.from_uri(LINE)["zz:IdentifiedObject.shortName"]


def test_an_owner_and_field_nothing_has_is_a_key_error(transparent):
    repo, _ = transparent

    with pytest.raises(KeyError, match="qualify it with its namespace"):
        repo.from_uri(LINE)["Nothing.here"]


def test_an_owner_and_field_two_namespaces_declare_is_settled_by_the_policy(
    conflicted,
):
    repo, _ = conflicted

    assert repo.from_uri(LINE)["IdentifiedObject.shortName"] == "L1"


def test_an_owner_and_field_two_namespaces_declare_raises_with_no_order_or_default():
    repo, _ = make(default_namespace=None)
    node = repo.from_uri(NODE)

    with pytest.raises(AmbiguousNameError):
        node["IdentifiedObject.shortName"]


def test_a_key_is_a_string(transparent):
    repo, _ = transparent
    line = repo.from_uri(LINE)

    with pytest.raises(TypeError, match="indexed by a field name"):
        line[0]
    with pytest.raises(TypeError, match="indexed by a field name"):
        line[0] = 1


def test_an_object_that_belongs_to_no_repository_reads_by_iri_only(transparent):
    repo, _ = transparent
    line = repo.from_uri(LINE)
    detached = type(line)(mRID="X")

    with pytest.raises(KeyError):
        detached[EU_SHORT]
    with pytest.raises(ValueError, match="not attached"):
        detached[EU_SHORT] = "v"


def test_a_linked_object_forwards_the_key(transparent):
    repo, _ = transparent
    terminal = repo.from_uri(TERMINAL)

    assert terminal.ConductingEquipment["eu:IdentifiedObject.shortName"] == "L1"
    terminal.ConductingEquipment["eu:IdentifiedObject.shortName"] = "via link"
    repo.commit()
    assert repo.from_uri(LINE)["eu:IdentifiedObject.shortName"] == "via link"


# ======================================================
# obj[...] = ...: writing
# ======================================================


def test_a_qualified_edit_is_tracked_under_the_predicate_iri(transparent):
    repo, _ = transparent

    repo.from_uri(LINE)["eu:IdentifiedObject.shortName"] = "X"

    assert repo.status().modified == {LINE: {EU_SHORT: ("L1", "X")}}


def test_a_qualified_edit_replaces_the_stored_value(transparent):
    repo, store = transparent
    line = repo.from_uri(LINE)

    line["eu:IdentifiedObject.shortName"] = "X"
    repo.commit()

    assert stated(store, LINE, EU_SHORT) == {Literal("X")}
    assert line.shortName == "X"
    assert line["eu:IdentifiedObject.shortName"] == "X"


def test_a_qualified_edit_shows_in_the_short_name_before_it_is_committed(transparent):
    repo, _ = transparent
    line = repo.from_uri(LINE)

    line["eu:IdentifiedObject.shortName"] = "X"

    assert line.shortName == "X"
    assert line["eu:IdentifiedObject.shortName"] == "X"


def test_a_short_name_edit_shows_in_the_qualified_read_before_it_is_committed(
    transparent,
):
    repo, _ = transparent
    line = repo.from_uri(LINE)

    line.shortName = "X"

    assert line["eu:IdentifiedObject.shortName"] == "X"


def test_a_short_name_edit_shows_in_the_qualified_read_after_it_is_committed(
    transparent,
):
    repo, _ = transparent
    line = repo.from_uri(LINE)

    line.shortName = "X"
    repo.commit()

    assert line["eu:IdentifiedObject.shortName"] == "X"


def test_a_qualified_edit_never_asks_the_rule():
    """With no default, ``node.shortName`` raises; naming the namespace is the answer."""
    repo, store = make(default_namespace=None)
    node = repo.from_uri(NODE)

    with no_warnings():
        node["cim:IdentifiedObject.shortName"] = "N"
        repo.commit()

    assert stated(store, NODE, CIM_SHORT) == {Literal("N")}
    assert not stated(store, NODE, EU_SHORT)


def test_a_qualified_edit_of_one_predicate_leaves_the_other_alone(conflicted):
    repo, store = conflicted
    line = repo.from_uri(LINE)

    line["cim:IdentifiedObject.shortName"] = "changed"
    repo.commit()

    assert stated(store, LINE, CIM_SHORT) == {Literal("changed")}
    assert stated(store, LINE, EU_SHORT) == {Literal("L1")}
    assert line.shortName == "L1"
    assert line["cim:IdentifiedObject.shortName"] == "changed"


def test_a_qualified_edit_sets_a_value_the_object_did_not_have(transparent):
    repo, store = transparent

    repo.from_uri(NODE)["eu:IdentifiedObject.shortName"] = "N"
    repo.commit()

    assert stated(store, NODE, EU_SHORT) == {Literal("N")}


def test_a_qualified_edit_can_clear_a_value(transparent):
    repo, store = transparent
    line = repo.from_uri(LINE)

    line["eu:IdentifiedObject.shortName"] = None
    repo.commit()

    assert not stated(store, LINE, EU_SHORT)
    assert EU_SHORT not in line._values_by_predicate


def test_a_short_name_and_a_qualified_edit_of_one_predicate_keep_the_last(transparent):
    repo, store = transparent
    line = repo.from_uri(LINE)

    line.shortName = "first"
    line["eu:IdentifiedObject.shortName"] = "second"
    repo.commit()

    assert stated(store, LINE, EU_SHORT) == {Literal("second")}


def test_a_qualified_edit_then_a_short_name_edit_keeps_the_last(transparent):
    repo, store = transparent
    line = repo.from_uri(LINE)

    line["eu:IdentifiedObject.shortName"] = "first"
    line.shortName = "second"
    repo.commit()

    assert stated(store, LINE, EU_SHORT) == {Literal("second")}


def test_a_short_name_edited_again_after_a_qualified_edit_keeps_the_last(transparent):
    repo, store = transparent
    line = repo.from_uri(LINE)

    line.shortName = "first"
    line["eu:IdentifiedObject.shortName"] = "second"
    line.shortName = "third"
    repo.commit()

    assert line.shortName == "third"
    assert stated(store, LINE, EU_SHORT) == {Literal("third")}


def test_a_qualified_edit_repeated_after_a_short_name_edit_keeps_the_last(transparent):
    repo, store = transparent
    line = repo.from_uri(LINE)

    line["eu:IdentifiedObject.shortName"] = "first"
    line.shortName = "second"
    line["eu:IdentifiedObject.shortName"] = "third"
    repo.commit()

    assert stated(store, LINE, EU_SHORT) == {Literal("third")}


def test_a_rollback_after_three_edits_by_two_spellings_restores_the_original(
    transparent,
):
    repo, _ = transparent
    line = repo.from_uri(LINE)

    line.shortName = "first"
    line["eu:IdentifiedObject.shortName"] = "second"
    line.shortName = "third"
    repo.rollback()

    assert line.shortName == "L1"


def test_a_rollback_restores_a_qualified_edit(transparent):
    repo, store = transparent
    line = repo.from_uri(LINE)

    line["eu:IdentifiedObject.shortName"] = "X"
    repo.rollback()

    assert line.shortName == "L1"
    assert line["eu:IdentifiedObject.shortName"] == "L1"
    assert stated(store, LINE, EU_SHORT) == {Literal("L1")}


def test_a_rollback_of_a_short_name_edit_then_a_qualified_one_restores_the_original(
    transparent,
):
    repo, _ = transparent
    line = repo.from_uri(LINE)

    line.shortName = "first"
    line["eu:IdentifiedObject.shortName"] = "second"
    repo.rollback()

    assert line.shortName == "L1"


def test_a_rollback_restores_a_qualified_edit_of_a_hidden_predicate(conflicted):
    repo, _ = conflicted
    line = repo.from_uri(LINE)

    line["cim:IdentifiedObject.shortName"] = "changed"
    repo.rollback()

    assert line["cim:IdentifiedObject.shortName"] == "from cim"


def test_a_value_set_by_predicate_on_a_new_object_is_written(transparent):
    repo, store = transparent
    line = repo.L.ACLineSegment(name="New")

    line["eu:IdentifiedObject.shortName"] = "S"
    assert line.shortName == "S"
    assert line["eu:IdentifiedObject.shortName"] == "S"
    repo.commit()

    assert stated(store, line.uri, EU_SHORT) == {Literal("S")}
    assert (
        len(list(store.graph.triples((URIRef(line.uri), URIRef(EU_SHORT), None)))) == 1
    )


def test_a_hidden_predicate_set_on_a_new_object_is_written_beside_the_field():
    repo, store = make(search_order=["eu", "cim"])
    line = repo.L.ACLineSegment(name="New", shortName="eu one")

    line["cim:IdentifiedObject.shortName"] = "cim one"
    repo.commit()

    assert stated(store, line.uri, EU_SHORT) == {Literal("eu one")}
    assert stated(store, line.uri, CIM_SHORT) == {Literal("cim one")}


def test_a_value_set_by_predicate_that_is_none_is_not_written(transparent):
    repo, store = transparent
    line = repo.L.ACLineSegment(name="New")

    line["eu:IdentifiedObject.shortName"] = None
    repo.commit()

    assert not stated(store, line.uri, EU_SHORT)


def test_only_an_ontology_field_can_be_set(transparent):
    repo, _ = transparent

    with pytest.raises(AttributeError, match="no ontology field 'fromEndName'"):
        repo.from_uri(LINE)["eu:BoundaryPoint.fromEndName"] = "x"


def test_a_name_that_is_a_field_is_set_as_an_attribute(transparent):
    repo, store = transparent

    repo.from_uri(LINE)["name"] = "Renamed"
    repo.commit()

    assert stated(store, LINE, CIM_NAME) == {Literal("Renamed")}


def test_a_reference_is_set_by_predicate(transparent):
    repo, store = transparent
    terminal = repo.from_uri(TERMINAL)
    line_2 = repo.from_uri(LINE_2)

    terminal["cim:Terminal.ConductingEquipment"] = line_2
    repo.commit()

    assert stated(store, TERMINAL, f"{CIM}Terminal.ConductingEquipment") == {
        URIRef(LINE_2)
    }


# ======================================================
# F[...] and F.eu.name
# ======================================================


def test_a_filter_names_its_field_with_its_namespace(transparent):
    repo, _ = transparent

    query = repo.query(L.ACLineSegments).where(
        F["eu:IdentifiedObject.shortName"] == "L1"
    )

    assert [line.uri for line in query.all()] == [LINE]
    assert f"<{EU}IdentifiedObject.shortName>" in query._compile_plan().patterns


def test_a_qualified_filter_matches_only_the_namespace_it_names():
    repo, _ = make(both_stated())

    by_cim = repo.query(L.ACLineSegments).where(
        F["cim:IdentifiedObject.shortName"] == "L1"
    )
    by_eu = repo.query(L.ACLineSegments).where(
        F["eu:IdentifiedObject.shortName"] == "L1"
    )

    assert by_cim.count() == 0
    assert by_eu.count() == 1


def test_a_filter_by_prefix_attribute_reads_the_short_name_in_that_namespace():
    repo, _ = make(both_stated())

    cim = repo.query(L.ACLineSegments).where(F.cim.shortName == "from cim")
    eu = repo.query(L.ACLineSegments).where(F.eu.shortName == "L1")

    assert [line.uri for line in cim.all()] == [LINE]
    assert [line.uri for line in eu.all()] == [LINE]
    assert repo.query(L.ACLineSegments).where(F.eu.shortName == "from cim").count() == 0


def test_a_prefix_attribute_filter_binds_only_the_predicates_of_its_namespace():
    repo, _ = make(both_stated())

    plan = repo.query(L.ACLineSegments).where(F.eu.shortName == "L1")._compile_plan()

    assert f"<{EU}IdentifiedObject.shortName>" in plan.patterns
    assert CIM_SHORT not in plan.patterns


def test_a_prefix_attribute_filter_on_a_property_the_namespace_lacks_matches_nothing(
    transparent,
):
    repo, _ = transparent

    assert repo.query(L.ACLineSegments).where(F.eu.name == "Line 1").count() == 0


def test_a_field_named_like_a_prefix_wins_and_says_so():
    graph = bound_multi_namespace_graph()
    # A field the vocabulary declares, as a property of an unrelated class.
    add_property(graph, f"{CIM}Thing.eu", f"{CIM}Thing")
    graph.add((URIRef(LINE), URIRef(f"{CIM}Thing.eu"), Literal("x")))
    repo, _ = make(graph)

    with pytest.warns(NamespaceWarning, match="both a namespace prefix and a field"):
        plan = (
            repo.query(L.ACLineSegments).where(F.eu.shortName == "L1")._compile_plan()
        )

    assert f"{CIM}Thing.eu" in plan.patterns


def test_a_field_named_like_a_prefix_warns_once():
    graph = bound_multi_namespace_graph()
    # A field the vocabulary declares, as a property of an unrelated class.
    add_property(graph, f"{CIM}Thing.eu", f"{CIM}Thing")
    graph.add((URIRef(LINE), URIRef(f"{CIM}Thing.eu"), Literal("x")))
    repo, _ = make(graph)
    query = repo.query(L.ACLineSegments).where(F.eu.shortName == "L1")

    with pytest.warns(NamespaceWarning):
        query._compile_plan()
    with no_warnings():
        query._compile_plan()


def test_a_name_that_is_no_prefix_stays_a_field_path(transparent):
    repo, _ = transparent

    plan = (
        repo.query(L.ACLineSegments).where(F.Terminals.name == "Terminal 1")
    )._compile_plan()

    assert f"<{CIM}IdentifiedObject.name>" in plan.patterns


def test_a_qualified_name_is_a_step_of_a_path():
    path = F["eu:BoundaryPoints"]["eu:fromEndName"]

    assert path.segments == ("eu:BoundaryPoints", "eu:fromEndName")


def test_a_qualified_name_after_a_field_is_a_step_of_the_path():
    path = F.Terminals["eu:x.y"]

    assert path.segments == ("Terminals", "eu:x.y")
    assert path.indices == (None, None)


def test_a_path_index_is_still_an_integer_or_a_qualified_name():
    with pytest.raises(
        TypeError, match=r"^CIM relationship indexes must be integers\.$"
    ):
        F.Terminals["0"]
    with pytest.raises(TypeError, match="must be integers"):
        F.Terminals[True]
    assert F.Terminals[0].indices == (0,)


def test_the_field_builder_takes_a_name():
    assert F["name"].segments == ("name",)
    with pytest.raises(TypeError, match="field name"):
        F[0]
    with pytest.raises(TypeError, match="field name"):
        F[""]


# ======================================================
# L.eu.BoundaryPoints, query("eu:BoundaryPoint")
# ======================================================


def test_a_class_token_carries_its_namespace():
    token = L.eu.BoundaryPoints

    assert token == CIMClass("BoundaryPoints", "BoundaryPoint", "eu")
    assert (token.requested_name, token.class_name, token.namespace) == (
        "BoundaryPoints",
        "BoundaryPoint",
        "eu",
    )


def test_a_class_token_without_a_namespace_is_what_it_was():
    token = L.ACLineSegments

    assert token == CIMClass("ACLineSegments", "ACLineSegment")
    assert token.namespace is None
    assert hash(token) == hash(CIMClass("ACLineSegments", "ACLineSegment", None))


def test_only_a_lowercase_name_chains_as_a_prefix():
    # After a class, a name is one of its fields -- what a cache rule targets --
    # however it is spelled; never another class.
    assert L.ACLineSegments.BoundaryPoints == CIMField(
        "ACLineSegment", "BoundaryPoints"
    )
    assert L.eu.BoundaryPoints.Other == CIMField("BoundaryPoint", "Other")
    with pytest.raises(AttributeError):
        L.eu._private


def test_a_class_is_queried_by_prefix_attribute(transparent):
    repo, _ = transparent

    assert repo.query(L.eu.BoundaryPoints).count() == 1


@pytest.mark.parametrize(
    "form", ["eu:BoundaryPoint", f"{EU}BoundaryPoint"], ids=["prefixed", "iri"]
)
def test_a_class_is_queried_by_a_qualified_name(transparent, form):
    repo, _ = transparent

    assert [o.uri for o in repo.query(form).all()] == [BOUNDARY_POINT]


def test_a_class_is_queried_with_a_prefix_as_its_namespace(transparent):
    repo, _ = transparent

    assert repo.query(L.BoundaryPoints, namespace="eu").count() == 1


def test_a_namespace_that_agrees_with_the_class_is_accepted(transparent):
    repo, _ = transparent

    assert repo.query(L.eu.BoundaryPoints, namespace=EU).count() == 1
    assert repo.query(L.eu.BoundaryPoints, namespace="eu").count() == 1


def test_a_namespace_that_disagrees_with_the_class_is_a_value_error(transparent):
    repo, _ = transparent

    with pytest.raises(ValueError, match="give one or the other"):
        repo.query(L.eu.BoundaryPoints, namespace="cim")


def test_an_unknown_prefix_is_a_key_error_in_a_query(transparent):
    repo, _ = transparent

    with pytest.raises(KeyError, match="zz"):
        repo.query(L.zz.BoundaryPoints)
    with pytest.raises(KeyError, match="zz"):
        repo.query("zz:BoundaryPoint")


@pytest.mark.parametrize("bad", ["ACLineSegment", 5, None])
def test_a_bare_name_or_anything_else_is_not_a_query(transparent, bad):
    repo, _ = transparent

    with pytest.raises(
        TypeError, match=r"^query\(\) expects a CIM class token from L\.$"
    ):
        repo.query(bad)


def test_a_prefixed_class_does_not_match_the_same_name_elsewhere(transparent):
    repo, _ = transparent

    # Exactly typed: a polymorphic cim:Equipment is the lines too.
    assert repo.query("cim:Equipment", polymorphic=False).count() == 1
    assert repo.query("cim:Equipment").count() == 3
    assert repo.query("cu:Equipment").count() == 1


def test_a_prefixed_query_names_its_namespace_without_a_default():
    repo, _ = make(default_namespace=None)

    assert repo.query("eu:BoundaryPoint").count() == 1


def test_a_class_is_created_by_prefix_attribute(transparent):
    repo, store = transparent

    point = repo.L.eu.BoundaryPoint(name="B")
    repo.commit()

    assert stated(store, point.uri, RDF_TYPE) == {URIRef(f"{EU}BoundaryPoint")}


def test_a_chained_class_agrees_with_an_explicit_namespace(transparent):
    repo, _ = transparent

    assert repo.L.eu.BoundaryPoint(namespace="eu", name="B")._rdf_type == (
        f"{EU}BoundaryPoint"
    )
    assert repo.L.eu.BoundaryPoint(namespace=EU, name="B")._rdf_type == (
        f"{EU}BoundaryPoint"
    )


def test_a_chained_class_with_another_namespace_is_a_value_error(transparent):
    repo, _ = transparent

    with pytest.raises(ValueError, match="give one or the other"):
        repo.L.eu.BoundaryPoint(namespace="cim", name="B")


def test_a_chained_class_with_an_unknown_prefix_is_a_key_error(transparent):
    repo, _ = transparent

    with pytest.raises(KeyError, match="zz"):
        repo.L.zz.BoundaryPoint(name="B")


def test_a_bound_class_is_a_class_not_a_prefix(transparent):
    repo, _ = transparent

    assert repr(repo.L.eu.BoundaryPoint) == "<BoundCIMClass eu.BoundaryPoint>"
    assert repr(repo.L.ACLineSegment) == "<BoundCIMClass ACLineSegment>"
    with pytest.raises(AttributeError, match="is a class, not a namespace prefix"):
        repo.L.ACLineSegment.BoundaryPoint
    with pytest.raises(AttributeError):
        repo.L.eu.BoundaryPoint.Other
    with pytest.raises(AttributeError):
        repo.L._private


def test_a_method_is_attached_to_a_class_in_a_namespace(transparent):
    repo, _ = transparent

    repo.extend(L.eu.BoundaryPoints, kind=lambda ctx: ctx.target_class_iri)

    assert repo.query(L.eu.BoundaryPoints).kind() == f"{EU}BoundaryPoint"


def test_a_method_attached_to_a_class_in_a_namespace_skips_the_same_name_elsewhere(
    transparent,
):
    repo, _ = transparent
    repo.extend(L.eu.Equipments, kind=lambda ctx: "eu")

    with pytest.raises(AttributeError, match="registered for Equipment"):
        repo.query("cim:Equipment").kind()


def test_a_method_attached_to_a_class_in_a_namespace_needs_a_known_prefix(transparent):
    repo, _ = transparent

    with pytest.raises(KeyError, match="zz"):
        repo.extend(L.zz.BoundaryPoints, ends=lambda ctx: [])


# ======================================================
# debug_object marks the fields of another namespace
# ======================================================


def test_debug_object_marks_a_field_of_another_namespace(transparent, capsys):
    repo, _ = transparent

    debug_object(repo.from_uri(LINE))

    marked = [line for line in capsys.readouterr().out.splitlines() if "[" in line]
    assert len(marked) == 1
    assert marked[0].startswith("shortName  [eu]")
    assert "L1" in marked[0]


def test_debug_object_marks_only_the_fields_of_another_namespace(capsys):
    repo, _ = make(eu_only_short_name_graph())

    debug_object(repo.from_uri(TERMINAL))

    marked = [line for line in capsys.readouterr().out.splitlines() if "[" in line]
    assert [line.split()[0] for line in marked] == ["shortName"]


def test_debug_object_marks_the_field_by_the_predicate_it_shows(conflicted, capsys):
    repo, _ = conflicted

    debug_object(repo.from_uri(LINE))

    assert any(
        line.startswith("shortName  [eu]")
        for line in capsys.readouterr().out.splitlines()
    )


def test_debug_object_marks_a_field_whose_predicate_is_only_declared(
    transparent, capsys
):
    repo, _ = transparent
    node = repo.from_uri(NODE)
    node._values_by_predicate.clear()
    node.__pydantic_extra__["shortName"] = "N"

    debug_object(node)

    assert "shortName  [eu]" in capsys.readouterr().out


def test_debug_object_prints_an_object_with_no_repository(capsys):
    repo, _ = make(eu_only_short_name_graph())
    line = repo.from_uri(LINE)
    detached = type(line)(mRID="X")

    debug_object(detached)

    assert "[" not in capsys.readouterr().out.replace("[]", "")


# ======================================================
# The ambiguity message names the qualified forms
# ======================================================


def set_short_name(node, repo):
    node.shortName = "N"
    repo.commit()


def test_the_ambiguity_error_suggests_the_qualified_forms():
    repo, _ = make(default_namespace=None)
    node = repo.from_uri(NODE)

    with pytest.raises(AmbiguousNameError) as raised:
        set_short_name(node, repo)

    message = str(raised.value)
    assert "'cim:IdentifiedObject.shortName'" in message
    assert "'eu:IdentifiedObject.shortName'" in message


def test_the_suggested_form_settles_the_conflict_without_a_warning():
    repo, store = make()
    node = repo.from_uri(NODE)

    with no_warnings():
        node["eu:IdentifiedObject.shortName"] = "N"
        repo.commit()

    assert stated(store, NODE, EU_SHORT) == {Literal("N")}


# ======================================================
# Edges
# ======================================================


def test_a_collection_is_stepped_through_by_its_qualified_name(transparent):
    repo, _ = transparent

    nodes = repo.query(L.ConnectivityNodes).where(
        F["eu:BoundaryPoints"]["eu:fromEndName"] == "North"
    )

    assert [node.uri for node in nodes.all()] == [NODE]


def test_a_collection_in_another_namespace_is_stepped_through_unqualified(transparent):
    repo, _ = transparent

    nodes = repo.query(L.ConnectivityNodes).where(
        F.BoundaryPoints.fromEndName == "North"
    )

    assert [node.uri for node in nodes.all()] == [NODE]


def test_a_predicate_in_another_namespace_can_be_set_by_naming_it(transparent):
    repo, store = transparent
    line = repo.from_uri(LINE)

    line["cu:IdentifiedObject.name"] = "in cu"
    repo.commit()

    assert stated(store, LINE, f"{CU}IdentifiedObject.name") == {Literal("in cu")}
    assert stated(store, LINE, CIM_NAME) == {Literal("Line 1")}


def test_an_edit_by_a_predicate_the_class_has_no_field_for_writes_nothing(transparent):
    repo, store = transparent

    operations = repo._modification_operations(LINE, f"{CIM}Nothing.field", None, "x")

    assert operations == []
    assert not stated(store, LINE, f"{CIM}Nothing.field")


def test_a_field_the_ontology_fails_to_read_has_no_predicates(transparent):
    repo, _ = transparent

    def failing(_class_iri):
        raise KeyError("no such class")

    repo._ontology.field_predicates_for = failing

    assert repo._field_predicates_of(f"{CIM}ACLineSegment") == {}


def test_a_new_object_reads_by_predicate_the_field_it_was_made_with(transparent):
    repo, _ = transparent

    line = repo.L.ACLineSegment(name="New", shortName="S")

    assert line["eu:IdentifiedObject.shortName"] == "S"
