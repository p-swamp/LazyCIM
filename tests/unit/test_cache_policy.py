"""How a cache policy decides one field's time to live.

Resolution is pure -- a field name, the predicates it was read from and its
class chain in, a TTL out -- so every precedence rule is pinned here without a
repository. The rule, most specific first: field, class (nearest in the
chain), profile, default.
"""

from datetime import timedelta

import pytest

from lazycim import L
from lazycim.cache import CachePolicy, normalize_ttl
from lazycim.config import MissingSettingError
from lazycim.profiles import ProfileIndex

from ..fixtures.cgmes_mini import (
    CIM,
    EQ_PROFILE,
    SSH_PROFILE,
    VOCABULARY_FILES,
)

LINE_CHAIN = (
    "ACLineSegment",
    "Conductor",
    "ConductingEquipment",
    "Equipment",
    "PowerSystemResource",
    "IdentifiedObject",
)


def predicate(name: str) -> frozenset[str]:
    return frozenset({f"{CIM}{name}"})


@pytest.fixture(scope="module")
def mini_index() -> ProfileIndex:
    return ProfileIndex.from_files(*VOCABULARY_FILES)


# ======================================================
# TTL values
# ======================================================


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, None),
        (0, 0.0),
        (1, 1.0),
        (2.5, 2.5),
        (timedelta(hours=24), 86400.0),
        (float("inf"), None),
    ],
)
def test_a_ttl_may_be_seconds_or_a_timedelta(value, expected):
    assert normalize_ttl(value) == expected


def test_a_negative_ttl_is_rejected():
    with pytest.raises(ValueError, match="negative"):
        normalize_ttl(-1)
    with pytest.raises(ValueError, match="negative"):
        normalize_ttl(timedelta(seconds=-1))


def test_a_boolean_ttl_is_rejected():
    """``True`` is an int; accepting it as one second would hide a mistake."""
    with pytest.raises(TypeError):
        normalize_ttl(True)


def test_a_non_number_ttl_is_rejected():
    with pytest.raises(TypeError):
        normalize_ttl("10")
    with pytest.raises(ValueError):
        normalize_ttl(float("nan"))


def test_an_unknown_rule_key_is_rejected():
    with pytest.raises(TypeError):
        CachePolicy({42: 1})


# ======================================================
# Precedence
# ======================================================


def test_an_empty_policy_is_inactive_and_nothing_expires():
    policy = CachePolicy()

    assert not policy.active
    assert policy.resolve("r", predicate("ACLineSegment.r"), LINE_CHAIN) is None


def test_the_default_applies_to_fields_without_a_rule():
    policy = CachePolicy(default=30)

    assert policy.active
    assert policy.resolve("r", predicate("ACLineSegment.r"), LINE_CHAIN) == 30


def test_a_field_rule_beats_a_class_rule():
    policy = CachePolicy({L.ACLineSegment: 86400, L.ACLineSegment.r: 60})

    assert policy.resolve("r", predicate("ACLineSegment.r"), LINE_CHAIN) == 60
    assert policy.resolve("x", predicate("ACLineSegment.x"), LINE_CHAIN) == 86400


def test_a_class_rule_applies_to_subclasses():
    policy = CachePolicy({L.Equipment: 10})

    assert policy.resolve("r", predicate("ACLineSegment.r"), LINE_CHAIN) == 10


def test_the_nearest_class_rule_in_the_chain_wins():
    policy = CachePolicy({L.IdentifiedObject: 5, L.Conductor: 50})

    assert policy.resolve("r", predicate("ACLineSegment.r"), LINE_CHAIN) == 50


def test_a_plural_class_token_is_the_same_rule_as_the_singular():
    policy = CachePolicy({L.ACLineSegments: 7})

    assert policy.resolve("r", predicate("ACLineSegment.r"), LINE_CHAIN) == 7


def test_an_explicit_none_rule_stops_a_broader_one():
    """A field rule of None means "never", even under a short class rule."""
    policy = CachePolicy({L.ACLineSegment: 1, L.ACLineSegment.name: None})

    assert (
        policy.resolve("name", predicate("IdentifiedObject.name"), LINE_CHAIN) is None
    )


def test_a_class_rule_beats_a_profile_rule(mini_index):
    policy = CachePolicy({L.Equipment: 60, "SSH": 1}, profile_index=mini_index)

    assert (
        policy.resolve("inService", predicate("Equipment.inService"), LINE_CHAIN) == 60
    )


def test_a_profile_rule_beats_the_default(mini_index):
    policy = CachePolicy({"SSH": 1}, default=3600, profile_index=mini_index)

    assert (
        policy.resolve("inService", predicate("Equipment.inService"), LINE_CHAIN) == 1
    )
    assert policy.resolve("r", predicate("ACLineSegment.r"), LINE_CHAIN) == 3600


def test_a_field_rule_matches_a_predicate_by_local_name_or_iri():
    by_name = CachePolicy({"Conductor.r": 4})
    by_iri = CachePolicy({f"{CIM}Conductor.r": 5})

    assert by_name.resolve("r", predicate("Conductor.r"), LINE_CHAIN) == 4
    assert by_iri.resolve("r", predicate("Conductor.r"), LINE_CHAIN) == 5


def test_a_field_token_on_the_leaf_beats_a_predicate_rule_on_its_parent():
    policy = CachePolicy({"Conductor.r": 4, L.ACLineSegment.r: 9})

    assert policy.resolve("r", predicate("Conductor.r"), LINE_CHAIN) == 9


def test_equally_specific_field_rules_take_the_shorter_ttl():
    policy = CachePolicy({"Conductor.r": 4, f"{CIM}Conductor.r": 2})

    assert policy.resolve("r", predicate("Conductor.r"), LINE_CHAIN) == 2


def test_a_field_rule_for_an_unrelated_class_does_not_apply():
    policy = CachePolicy({L.Terminal.name: 1})

    assert (
        policy.resolve("name", predicate("IdentifiedObject.name"), LINE_CHAIN) is None
    )


def test_a_shared_predicate_belongs_to_the_first_profile_in_precedence(mini_index):
    """``name`` is declared by EQ and TP; EQ comes first, so a TP rule misses it."""
    policy = CachePolicy({"TP": 1}, profile_index=mini_index)

    assert (
        policy.resolve("name", predicate("IdentifiedObject.name"), LINE_CHAIN) is None
    )
    assert policy.home_profile(f"{CIM}IdentifiedObject.name", mini_index) == (
        EQ_PROFILE
    )


def test_the_precedence_can_be_changed(mini_index):
    policy = CachePolicy(
        {"TP": 1}, profile_index=mini_index, profile_precedence=("TP", "EQ")
    )

    assert policy.resolve("name", predicate("IdentifiedObject.name"), LINE_CHAIN) == 1


def test_a_profile_iri_key_is_accepted(mini_index):
    policy = CachePolicy({SSH_PROFILE: 3}, profile_index=mini_index)

    assert (
        policy.resolve("inService", predicate("Equipment.inService"), LINE_CHAIN) == 3
    )


def test_profile_rules_need_an_index_to_apply():
    policy = CachePolicy({"SSH": 1}, profile_index=ProfileIndex({}, {}, {}))

    assert (
        policy.resolve("inService", predicate("Equipment.inService"), LINE_CHAIN)
        is None
    )


def test_mrid_never_expires_whatever_the_rules_say():
    """mRID is identity: equality and the cache's mRID keys depend on it."""
    policy = CachePolicy({L.ACLineSegment: 1, L.ACLineSegment.mRID: 1}, default=1)

    assert (
        policy.resolve("mRID", predicate("IdentifiedObject.mRID"), LINE_CHAIN) is None
    )


def test_a_reverse_field_takes_class_rules_from_the_forward_predicate_domain():
    """``line.Terminals`` is made of ``Terminal.ConductingEquipment`` statements."""
    policy = CachePolicy({L.Terminal: 2, L.ACLineSegment: 9})

    ttl = policy.resolve(
        "Terminals",
        predicate("Terminal.ConductingEquipment"),
        LINE_CHAIN,
        class_chain=("Terminal", "ACDCTerminal", "IdentifiedObject"),
    )

    assert ttl == 2


def test_a_field_token_on_the_owner_still_wins_for_a_reverse_field():
    policy = CachePolicy({L.Terminal: 2, L.ACLineSegment.Terminals: 30})

    ttl = policy.resolve(
        "Terminals",
        predicate("Terminal.ConductingEquipment"),
        LINE_CHAIN,
        class_chain=("Terminal", "ACDCTerminal", "IdentifiedObject"),
    )

    assert ttl == 30


# ======================================================
# What a policy needs to know
# ======================================================


def test_a_policy_says_whether_it_needs_profiles_or_classes():
    assert CachePolicy({"SV": 1}).needs_profiles
    assert not CachePolicy({L.ACLineSegment: 1}).needs_profiles
    assert CachePolicy({L.ACLineSegment: 1}).needs_classes
    assert not CachePolicy({"SV": 1}, default=5).needs_classes


def test_rules_are_exposed_as_given_and_cannot_be_changed_through_the_policy():
    rules = {L.ACLineSegment: timedelta(minutes=1)}
    policy = CachePolicy(rules)
    rules[L.Terminal] = 1

    assert policy.rules == {L.ACLineSegment: 60.0}


# ======================================================
# Presets and environment
# ======================================================


def test_the_cgmes_realtime_preset_expires_sv_fastest_and_eq_never(mini_index):
    policy = CachePolicy.cgmes_realtime(profile_index=mini_index)

    assert policy.rules == {"SV": 1.0, "SSH": 10.0, "TP": 10.0}
    assert policy.default is None
    assert policy.resolve("r", predicate("ACLineSegment.r"), LINE_CHAIN) is None
    assert (
        policy.resolve("inService", predicate("Equipment.inService"), LINE_CHAIN) == 10
    )


def test_the_preset_takes_overrides_and_extra_rules():
    policy = CachePolicy.cgmes_realtime(
        sv=timedelta(milliseconds=500), rules={L.ACLineSegment.r: 3600}
    )

    assert policy.rules["SV"] == 0.5
    assert policy.rules[L.ACLineSegment.r] == 3600


def test_from_env_reads_lazycim_cache_ttl_as_the_default(monkeypatch):
    monkeypatch.setenv("LAZYCIM_CACHE_TTL", "2.5")

    assert CachePolicy.from_env().default == 2.5


def test_an_unset_environment_means_no_expiry():
    policy = CachePolicy.from_env()

    assert policy.default is None
    assert not policy.active


def test_an_invalid_environment_value_is_reported(monkeypatch):
    monkeypatch.setenv("LAZYCIM_CACHE_TTL", "soon")

    with pytest.raises(MissingSettingError, match="LAZYCIM_CACHE_TTL"):
        CachePolicy.from_env()


def test_a_negative_environment_value_is_reported(monkeypatch):
    monkeypatch.setenv("LAZYCIM_CACHE_TTL", "-3")

    with pytest.raises(MissingSettingError, match="LAZYCIM_CACHE_TTL"):
        CachePolicy.from_env()


def test_a_policy_describes_itself():
    assert repr(CachePolicy({"SV": 1}, default=60)) == (
        "CachePolicy(rules={'SV': 1.0}, default=60.0)"
    )
