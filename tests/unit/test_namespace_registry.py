"""The namespace registry on its own: configuration, discovery and ambiguity."""

from __future__ import annotations

import warnings

import pytest

from lazycim import (
    AmbiguousNameError,
    AmbiguousNameWarning,
    NamespaceInfo,
    NamespaceView,
    NamespaceWarning,
)
from lazycim._namespaces import (
    NamespaceRegistry,
    derive_prefix,
    namespace_and_local,
    normalize_namespace,
)

from ..conftest import RecordingRDFStore, reported_outside_lazycim
from ..fixtures.namespaces import CIM, CU, EU, NC, multi_namespace_graph

CIM16 = "http://iec.ch/TC57/2013/CIM-schema-cim16#"


class Bindings:
    """A backend that only says which prefixes it binds."""

    def __init__(self, bindings):
        self._bindings = bindings

    def namespaces(self):
        return self._bindings


def querying(store):
    """The rows of a query, as the repository would hand them over."""

    def query(sparql, *, kind="other", **_):
        result = store.execute(sparql)
        return [
            {key: value["value"] for key, value in row.items()}
            for row in result["results"]["bindings"]
        ]

    return query


@pytest.fixture
def store():
    return RecordingRDFStore(multi_namespace_graph())


@pytest.fixture
def registry(store):
    return NamespaceRegistry(
        querying(store),
        Bindings({"cim": CIM, "eu": EU, "nc": NC, "cu": CU, "xsd": "http://x/xsd#"}),
        default_namespace=CIM,
    )


# ======================================================
# Configuration
# ======================================================


@pytest.mark.parametrize(
    ("keyword", "value"),
    [
        ("mode", "everything"),
        ("ambiguity", "ignore"),
        ("aliases", "maybe"),
    ],
)
def test_a_choice_outside_the_options_is_refused(keyword, value):
    with pytest.raises(ValueError, match="must be one of"):
        NamespaceRegistry(lambda *a, **k: [], None, **{keyword: value})


@pytest.mark.parametrize(
    ("namespaces", "message"),
    [
        (["cim"], "must map prefix to namespace IRI"),
        ({"": CIM}, "not a valid namespace prefix"),
        ({"1x": CIM}, "not a valid namespace prefix"),
        ({"cim": ""}, "non-empty IRI"),
        ({"cim": None}, "non-empty IRI"),
        ({"a": CIM, "b": CIM}, "a namespace has one prefix"),
    ],
)
def test_namespaces_must_map_a_prefix_to_an_iri(namespaces, message):
    with pytest.raises(ValueError, match=message):
        NamespaceRegistry(lambda *a, **k: [], None, namespaces=namespaces)


@pytest.mark.parametrize(
    ("search_order", "message"),
    [
        ("cim", "list of prefixes"),
        ([""], "is not a prefix"),
        ([1], "is not a prefix"),
        (["cim", "cim"], "repeats 'cim'"),
    ],
)
def test_the_search_order_must_be_a_list_of_distinct_prefixes(search_order, message):
    with pytest.raises(ValueError, match=message):
        NamespaceRegistry(lambda *a, **k: [], None, search_order=search_order)


def test_an_explicit_repository_checks_the_search_order_at_once():
    with pytest.raises(ValueError, match="'eu', which no namespace has"):
        NamespaceRegistry(
            lambda *a, **k: [],
            None,
            namespaces={"cim": CIM},
            search_order=["cim", "eu"],
            mode="explicit",
        )


def test_a_namespace_is_normalised_like_the_default_namespace():
    registry = NamespaceRegistry(
        lambda *a, **k: [], None, namespaces={"x": "http://x/ns", "y": "http://y/"}
    )

    assert registry.view().prefixes == {"x": "http://x/ns#", "y": "http://y/"}


def test_the_options_are_readable():
    registry = NamespaceRegistry(
        lambda *a, **k: [], None, mode="discover", ambiguity="order", aliases="off"
    )

    assert (registry.mode, registry.ambiguity, registry.alias_policy) == (
        "discover",
        "order",
        "off",
    )


# ======================================================
# Discovery
# ======================================================


def test_nothing_is_read_until_a_lookup_needs_it(store, registry):
    registry.split(f"{CIM}ACLineSegment")
    registry.is_empty()
    registry.qualify(f"{CIM}ACLineSegment")

    assert store.query_count == 0


def test_discovery_costs_one_query_and_is_cached(store, registry):
    registry.classes_named("ACLineSegment")
    registry.classes_named("Equipment")
    registry.view()

    assert store.query_count == 1


def test_discovery_is_one_ontology_query_even_for_the_view(store):
    kinds = []

    def query(sparql, *, kind="other", **_):
        kinds.append(kind)
        return querying(store)(sparql)

    NamespaceRegistry(query, None, default_namespace=CIM).view()

    assert kinds == ["ontology"]


def test_the_ontology_namespaces_are_registered_with_their_bound_prefixes(registry):
    assert registry.view().prefixes == {"cim": CIM, "cu": CU, "eu": EU, "nc": NC}


def test_a_binding_nothing_uses_is_dropped(registry):
    """rdflib binds a dozen prefixes of its own; none of them is a CIM namespace."""
    assert "xsd" not in registry.view().prefixes


def test_a_namespace_without_a_binding_gets_a_prefix_from_its_iri(store):
    registry = NamespaceRegistry(querying(store), None, default_namespace=CIM)

    prefixes = registry.view().prefixes

    assert prefixes[derive_prefix(EU)] == EU
    assert prefixes["cim"] == CIM


def test_every_source_of_a_namespace_is_recorded(registry):
    view = registry.view()

    assert view["cim"].sources == ("default", "ontology", "backend")
    assert view["eu"].sources == ("ontology", "backend")
    assert view["eu"].is_ontology


def test_an_explicit_prefix_wins_a_clash_with_a_bound_one(store):
    registry = NamespaceRegistry(
        querying(store),
        Bindings({"eu": EU, "cim": CIM}),
        namespaces={"eu": "http://other/eu#"},
        default_namespace=CIM,
    )

    prefixes = registry.view().prefixes

    assert prefixes["eu"] == "http://other/eu#"
    # The discovered namespace keeps a label, just not the taken one.
    assert prefixes["eu1"] == EU


def test_one_namespace_under_a_prefix_of_its_own_is_not_duplicated(store):
    registry = NamespaceRegistry(
        querying(store),
        Bindings({"cim": CIM, "eu": EU}),
        namespaces={"mycim": CIM},
        default_namespace=CIM,
    )

    prefixes = registry.view().prefixes

    assert list(prefixes.values()).count(CIM) == 1
    assert prefixes["mycim"] == CIM


def test_two_cim_versions_keep_the_prefixes_the_store_gave_them():
    rows = [
        {"iri": f"{CIM}Terminal", "kind": "class"},
        {"iri": f"{CIM16}Terminal", "kind": "class"},
    ]
    registry = NamespaceRegistry(
        lambda *a, **k: rows,
        Bindings({"cim": CIM, "cim1": CIM16}),
    )

    assert registry.view().prefixes == {"cim": CIM, "cim1": CIM16}
    assert registry.classes_named("Terminal") == sorted(
        [f"{CIM}Terminal", f"{CIM16}Terminal"]
    )


def test_a_failing_ontology_query_leaves_only_what_was_named(store):
    def failing(sparql, *, kind="other", **_):
        raise ValueError("no ontology here")

    registry = NamespaceRegistry(failing, None, default_namespace=CIM)

    assert registry.view().prefixes == {"cim": CIM}
    assert registry.classes_named("ACLineSegment") == []


def test_a_dropped_connection_is_not_taken_for_an_empty_ontology(store):
    answer = querying(store)
    outcomes = [ConnectionError("dropped")]

    def flaky(sparql, *, kind="other", **_):
        if outcomes:
            raise outcomes.pop()
        return answer(sparql, kind=kind)

    registry = NamespaceRegistry(flaky, None, default_namespace=CIM)

    with pytest.raises(ConnectionError):
        registry.classes_named("ACLineSegment")
    # The failure was not cached as "nothing declared": the next lookup asks again.
    assert registry.classes_named("ACLineSegment") == [f"{CIM}ACLineSegment"]


@pytest.mark.parametrize("result", [object(), 3, {"a": 1}])
def test_a_backend_that_answers_namespaces_oddly_is_ignored(store, result):
    class Odd:
        def namespaces(self):
            return result

    registry = NamespaceRegistry(querying(store), Odd(), default_namespace=CIM)

    assert registry.view()["cim"].prefix == "cim"


def test_a_backend_may_answer_with_pairs(store):
    class Pairs:
        def namespaces(self):
            return iter([("eu", EU)])

    registry = NamespaceRegistry(querying(store), Pairs())

    assert registry.view()["eu"].uri == EU


def test_invalidating_reads_the_store_again(store, registry):
    registry.classes_named("ACLineSegment")

    registry.invalidate()
    registry.classes_named("ACLineSegment")

    assert store.query_count == 2


def test_the_explicit_mode_reads_nothing(store):
    registry = NamespaceRegistry(
        querying(store),
        Bindings({"eu": EU}),
        namespaces={"cim": CIM},
        default_namespace=CIM,
        mode="explicit",
    )

    assert registry.classes_named("BoundaryPoint") == []
    assert registry.view().prefixes == {"cim": CIM}
    assert store.query_count == 0


def test_the_discover_mode_ignores_what_was_named(store):
    registry = NamespaceRegistry(
        querying(store),
        Bindings({"cim": CIM}),
        namespaces={"mine": "http://mine/ns#"},
        mode="discover",
    )

    assert "mine" not in registry.view().prefixes
    assert registry.view()["cim"].uri == CIM


def test_the_classes_are_found_by_local_name(registry):
    assert registry.classes_named("Equipment") == [f"{CIM}Equipment", f"{CU}Equipment"]
    assert registry.classes_named("BoundaryPoint") == [f"{EU}BoundaryPoint"]
    assert registry.classes_named("Nothing") == []


def test_a_row_naming_no_namespace_or_no_name_is_skipped():
    rows = [
        {"kind": "class"},
        {"iri": "", "kind": "class"},
        {"iri": "Thing", "kind": "class"},
        {"iri": "http://x/ns#", "kind": "class"},
        {"iri": "http://x/ns#A", "kind": "class"},
    ]
    registry = NamespaceRegistry(lambda *a, **k: rows, None)

    assert registry.view().prefixes == {"ns": "http://x/ns#"}
    assert registry.classes_named("A") == ["http://x/ns#A"]
    assert registry.classes_named("Thing") == []


def test_a_property_is_not_a_class(registry):
    assert registry.classes_named("IdentifiedObject.name") == []


# ======================================================
# is_empty
# ======================================================


def test_a_repository_that_names_nothing_and_will_not_discover_is_empty():
    registry = NamespaceRegistry(lambda *a, **k: [], None, mode="explicit")

    assert registry.is_empty()


def test_a_repository_that_can_still_discover_is_not_empty_yet():
    registry = NamespaceRegistry(lambda *a, **k: [], None)

    assert not registry.is_empty()


def test_a_repository_is_empty_once_discovery_found_nothing():
    registry = NamespaceRegistry(lambda *a, **k: [], None)
    registry.view()

    assert registry.is_empty()


def test_a_default_namespace_is_a_namespace():
    registry = NamespaceRegistry(
        lambda *a, **k: [], None, default_namespace=CIM, mode="explicit"
    )

    assert not registry.is_empty()


# ======================================================
# split and expand
# ======================================================


def test_split_takes_the_longest_registered_namespace():
    registry = NamespaceRegistry(
        lambda *a, **k: [],
        None,
        namespaces={"a": "http://x/ns/", "b": "http://x/ns/sub/"},
        mode="explicit",
    )

    assert registry.split("http://x/ns/sub/Thing") == ("http://x/ns/sub/", "Thing")
    assert registry.split("http://x/ns/Thing") == ("http://x/ns/", "Thing")


def test_split_does_not_cut_inside_a_longer_namespace():
    """``http://x/ns/`` must not claim the ``nc#`` namespace beneath it."""
    registry = NamespaceRegistry(
        lambda *a, **k: [], None, namespaces={"a": "http://x/ns/"}, mode="explicit"
    )

    assert registry.split("http://x/ns/nc#Contingency") == (
        "http://x/ns/nc#",
        "Contingency",
    )


@pytest.mark.parametrize(
    ("iri", "expected"),
    [
        ("http://x/ns#Thing", ("http://x/ns#", "Thing")),
        ("http://x/ns/Thing", ("http://x/ns/", "Thing")),
        ("http://x/a/b#C.d", ("http://x/a/b#", "C.d")),
        ("Thing", ("", "Thing")),
    ],
)
def test_split_falls_back_to_the_last_separator(iri, expected):
    registry = NamespaceRegistry(lambda *a, **k: [], None, mode="explicit")

    assert registry.split(iri) == expected
    assert namespace_and_local(iri) == expected


def test_a_namespace_that_is_the_whole_iri_is_not_split_by_itself():
    registry = NamespaceRegistry(
        lambda *a, **k: [], None, namespaces={"a": "http://x/ns#"}, mode="explicit"
    )

    assert registry.split("http://x/ns#") == ("http://x/ns#", "")


def test_expand_writes_a_qualified_name_in_full(registry):
    assert registry.expand("eu:BoundaryPoint") == f"{EU}BoundaryPoint"
    assert registry.expand("eu:IdentifiedObject.shortName") == (
        f"{EU}IdentifiedObject.shortName"
    )


@pytest.mark.parametrize(
    "iri", ["http://x/y#Z", "https://x/y/Z", "urn:uuid:1234", "urn:x:y"]
)
def test_expand_keeps_a_full_iri(registry, iri):
    assert registry.expand(iri) == iri


def test_expand_leaves_a_bare_name_alone(registry):
    assert registry.expand("ACLineSegment") is None
    assert registry.expand("IdentifiedObject.name") is None


def test_expand_names_the_prefixes_it_knows_for_an_unknown_one(registry):
    with pytest.raises(KeyError, match=r"Unknown namespace prefix 'zz'.*cim.*eu"):
        registry.expand("zz:Thing")


def test_namespace_for_reads_a_prefix_or_an_iri(registry):
    assert registry.namespace_for("eu") == EU
    assert registry.namespace_for(EU) == EU
    assert registry.namespace_for("http://x/ns") == "http://x/ns#"
    assert registry.namespace_for("nothing") is None


def test_qualify_writes_a_registered_iri_with_its_prefix(registry):
    registry.view()

    assert registry.qualify(f"{EU}BoundaryPoint") == "eu:BoundaryPoint"
    assert registry.qualify("http://elsewhere/ns#Thing") == "http://elsewhere/ns#Thing"


def test_a_prefix_is_derived_from_the_namespace_iri():
    assert derive_prefix(CIM) == "cim"
    assert derive_prefix(NC) == "nc"
    assert derive_prefix(CU) == "ns"
    assert derive_prefix("http://iec.ch/TC57/CIM100-European#") == "cim100_european"
    assert derive_prefix("urn:") == "ns"
    assert derive_prefix("http://x/9#") == "ns"
    assert derive_prefix("http://x/c1#") == "c1"


def test_a_namespace_is_ended_in_a_separator():
    assert normalize_namespace("http://x/ns") == "http://x/ns#"
    assert normalize_namespace("http://x/ns#") == "http://x/ns#"
    assert normalize_namespace("http://x/ns/") == "http://x/ns/"


# ======================================================
# Ambiguity
# ======================================================

CANDIDATES = [f"{CIM}Equipment", f"{CU}Equipment"]
LEGACY = f"{CIM}Equipment"


def registry_with(store, **options):
    return NamespaceRegistry(
        querying(store),
        Bindings({"cim": CIM, "eu": EU, "nc": NC, "cu": CU}),
        default_namespace=CIM,
        **options,
    )


def test_no_candidate_is_no_choice(registry):
    assert registry.choose("Nothing", []) is None


def test_one_candidate_is_chosen_without_a_word(registry):
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert registry.choose("X", [f"{EU}X"]) == f"{EU}X"


def test_candidates_in_one_namespace_are_not_ambiguous(registry):
    """``name`` is ``IdentifiedObject.name`` and ``Terminal.name``, both ``cim:``."""
    both = [f"{CIM}Terminal.name", f"{CIM}IdentifiedObject.name"]

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        chosen = registry.choose(
            "name", both, legacy_pick=f"{CIM}IdentifiedObject.name"
        )

    assert chosen == f"{CIM}IdentifiedObject.name"


def test_candidates_in_one_namespace_without_a_legacy_pick_are_sorted():
    registry = NamespaceRegistry(lambda *a, **k: [], None, mode="explicit")
    both = [f"{CIM}Terminal.name", f"{CIM}IdentifiedObject.name"]

    assert registry.choose("name", both) == f"{CIM}IdentifiedObject.name"


def test_warn_without_an_order_keeps_the_legacy_pick_and_warns(store):
    registry = registry_with(store)

    with pytest.warns(AmbiguousNameWarning) as caught:
        chosen = registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY)

    assert chosen == LEGACY
    warning = caught[0].message
    assert warning.name == "Equipment"
    assert warning.candidates == tuple(sorted(CANDIDATES))
    assert warning.chosen == LEGACY


def test_the_warning_suggests_the_qualified_form_to_use(store):
    registry = registry_with(store)

    with pytest.warns(AmbiguousNameWarning) as caught:
        registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY)

    message = str(caught[0].message)
    assert "cim:Equipment" in message
    assert "cu:Equipment" in message
    assert "write the qualified name" in message
    assert caught[0].message.qualified == ("cim:Equipment", "cu:Equipment")


def test_warn_with_an_order_uses_the_first_in_it_and_warns(store):
    registry = registry_with(store, search_order=["cu", "cim"])

    with pytest.warns(AmbiguousNameWarning):
        chosen = registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY)

    assert chosen == f"{CU}Equipment"


def test_warn_falls_back_to_the_legacy_pick_when_the_order_names_none_of_them(store):
    registry = registry_with(store, search_order=["eu"])

    with pytest.warns(AmbiguousNameWarning):
        chosen = registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY)

    assert chosen == LEGACY


def test_warn_without_a_legacy_pick_takes_the_first_sorted(store):
    registry = registry_with(store)

    with pytest.warns(AmbiguousNameWarning):
        chosen = registry.choose("Equipment", list(reversed(CANDIDATES)))

    assert chosen == min(CANDIDATES)


def test_order_resolves_by_the_search_order_silently(store):
    registry = registry_with(store, ambiguity="order", search_order=["cu"])

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        chosen = registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY)

    assert chosen == f"{CU}Equipment"


def test_order_without_an_order_keeps_the_legacy_pick_silently(store):
    registry = registry_with(store, ambiguity="order")

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        assert registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY) == LEGACY


@pytest.mark.parametrize("ambiguity", ["warn", "order"])
def test_the_legacy_pick_wins_over_sort_order_when_it_sorts_last(store, ambiguity):
    registry = registry_with(store, ambiguity=ambiguity)
    legacy = f"{CU}Equipment"
    assert legacy != min(CANDIDATES)

    with warnings.catch_warnings():
        warnings.simplefilter("ignore")
        assert registry.choose("Equipment", CANDIDATES, legacy_pick=legacy) == legacy


def test_order_without_a_legacy_pick_takes_the_first_sorted(store):
    registry = registry_with(store, ambiguity="order")

    assert registry.choose("Equipment", CANDIDATES) == min(CANDIDATES)


@pytest.mark.parametrize("order", [None, ["cim"], ["cu", "cim"]])
def test_strict_raises_whatever_the_order(store, order):
    registry = registry_with(store, ambiguity="strict", search_order=order)

    with pytest.raises(AmbiguousNameError) as error:
        registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY)

    assert error.value.name == "Equipment"
    assert error.value.candidates == tuple(sorted(CANDIDATES))
    assert isinstance(error.value, LookupError)


def test_strict_does_not_raise_for_one_namespace():
    registry = NamespaceRegistry(
        lambda *a, **k: [], None, ambiguity="strict", mode="explicit"
    )

    assert registry.choose("name", [f"{CIM}A.name", f"{CIM}B.name"]) == f"{CIM}A.name"


def test_an_order_may_name_a_namespace_by_iri(store):
    registry = registry_with(store, ambiguity="order", search_order=[CU])

    assert (
        registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY) == f"{CU}Equipment"
    )


def test_an_order_entry_no_namespace_has_is_reported_once(store):
    registry = registry_with(store, search_order=["nope", "cu"])

    with pytest.warns(NamespaceWarning, match="search_order names 'nope'"):
        registry.view()
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        registry.invalidate()
        registry.view()


def test_an_ambiguity_is_reported_once_per_name_and_candidates(store):
    registry = registry_with(store)

    with pytest.warns(AmbiguousNameWarning):
        registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY)
    with warnings.catch_warnings():
        warnings.simplefilter("error")
        registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY)
        registry.choose("Equipment", list(reversed(CANDIDATES)), legacy_pick=LEGACY)


def test_another_name_or_other_candidates_warn_again(store):
    registry = registry_with(store)

    with pytest.warns(AmbiguousNameWarning):
        registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY)
    with pytest.warns(AmbiguousNameWarning):
        registry.choose("Thing", [f"{CIM}Thing", f"{EU}Thing"])
    with pytest.warns(AmbiguousNameWarning):
        registry.choose(
            "Equipment", [*CANDIDATES, f"{EU}Equipment"], legacy_pick=LEGACY
        )


def test_a_warning_is_reported_in_the_code_that_asked_not_in_lazycim(store):
    registry = registry_with(store)

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        registry.choose("Equipment", CANDIDATES, legacy_pick=LEGACY)

    assert len(caught) == 1
    assert issubclass(caught[0].category, NamespaceWarning)
    assert issubclass(caught[0].category, UserWarning)
    assert not issubclass(caught[0].category, DeprecationWarning)
    assert reported_outside_lazycim(caught[0])


# ======================================================
# Aliases (none yet) and the view
# ======================================================


def test_a_namespace_is_its_own_equivalent_and_canonical_form(registry):
    iri = f"{EU}BoundaryPoint"

    assert registry.equivalents(iri) == (iri,)
    assert registry.canonical(iri) == iri
    assert registry.aliases() == ()


def test_the_view_describes_the_namespaces(registry):
    view = registry.view()

    assert isinstance(view, NamespaceView)
    assert view["eu"] == NamespaceInfo(EU, "eu", ("ontology", "backend"), True)
    assert view[EU] is view["eu"]
    assert "eu" in view
    assert len(view) == len(list(view))
    assert view.aliases == ()


def test_the_view_lists_the_search_order_by_prefix(store):
    registry = registry_with(store, search_order=["cu", CIM, "nope"])

    with pytest.warns(NamespaceWarning):
        view = registry.view()

    assert view.search_order == ("cu", "cim")


def test_an_unknown_namespace_is_a_key_error_listing_the_known_ones(registry):
    with pytest.raises(KeyError, match=r"Unknown namespace 'zz'.*cim"):
        registry.view()["zz"]


def test_the_view_prints_as_a_table(registry):
    text = repr(registry.view())

    assert "eu   http://iec.ch/TC57/CIM100-European#  [ontology, backend]" in text
    assert text.count("\n") == len(registry.view()) - 1


def test_the_view_prints_the_order_and_aliases():
    from lazycim import NamespaceAlias

    alias = NamespaceAlias("http://d/ns#", "http://c/ns#", 3, 3, False, True)
    view = NamespaceView(
        [NamespaceInfo("http://c/ns#", "c", ("explicit",))], ["c"], [alias]
    )

    assert "search order: c" in repr(view)
    assert "alias: http://d/ns# -> http://c/ns#" in repr(view)
    assert view.aliases == (alias,)


def test_an_empty_view_says_so():
    assert repr(NamespaceView([])) == "<NamespaceView: no namespaces>"


def test_the_view_cannot_be_changed(registry):
    with pytest.raises(TypeError):
        registry.view()._infos["x"] = None


def test_the_warning_classes_are_importable_from_the_package():
    from lazycim import NamespaceAliasWarning

    assert issubclass(NamespaceAliasWarning, NamespaceWarning)
    assert issubclass(AmbiguousNameWarning, NamespaceWarning)
