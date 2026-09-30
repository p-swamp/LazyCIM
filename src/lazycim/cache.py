"""Per-field cache expiry for repositories over live stores.

A repository caches every object it loads, which is right for a file and wrong
for a store that other writers keep changing: in CGMES the state variables (SV)
of a grid change every second, its steady-state hypothesis (SSH) every few
seconds and its equipment (EQ) hardly ever. A :class:`CachePolicy` says how
long each *field* may be served from the cache before it is read again.

Expiry is lazy. Nothing runs in the background: reading a field whose time is
up refetches the object it belongs to, in place, and loading many objects
refreshes the expired ones in the same batch as the missing ones.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections.abc import Callable, Mapping, Sequence
from datetime import timedelta
from types import MappingProxyType
from typing import Literal

from lazycim.config import MissingSettingError, env_key, env_str
from lazycim.lazy import CIMClass, CIMField
from lazycim.profiles import DEFAULT_PRECEDENCE, ProfileIndex

__all__ = [
    "TTL",
    "CachePolicy",
    "Clock",
    "ObjectDeletedError",
    "normalize_ttl",
]

#: How long a field may be served from the cache: seconds or a duration.
#: ``None`` means for ever, ``0`` means never.
type TTL = timedelta | int | float | None

#: A source of monotonic seconds, such as :func:`time.monotonic`.
type Clock = Callable[[], float]

#: What a rule can be keyed by: a field, a class, a profile or a predicate.
type RuleKey = CIMField | CIMClass | str

#: The environment variable read by :meth:`CachePolicy.from_env`, as a setting.
ENV_SETTING = "CACHE_TTL"


class ObjectDeletedError(LookupError):
    """Raised when reading a field of an object the store no longer holds.

    A :class:`LookupError` rather than an :class:`AttributeError`, so
    ``getattr(obj, name, default)`` and ``hasattr`` cannot swallow it.

    Parameters
    ----------
    uri : str
        The resource that was deleted.
    """

    def __init__(self, uri: str) -> None:
        super().__init__(f"{uri} was deleted from the store")
        self.uri = uri


def normalize_ttl(value: TTL) -> float | None:
    """Turn a TTL into seconds, or ``None`` for "never expires".

    Parameters
    ----------
    value : timedelta | int | float | None
        The TTL as given in a rule.

    Returns
    -------
    float | None
        Seconds, or ``None`` for ``None`` and infinity.

    Raises
    ------
    TypeError
        For anything that is not a number or a duration, including booleans.
    ValueError
        For a negative or NaN TTL.
    """
    if value is None:
        return None
    if isinstance(value, bool) or not isinstance(value, (timedelta, int, float)):
        raise TypeError(f"A TTL is seconds or a timedelta, got {value!r}")

    seconds = value.total_seconds() if isinstance(value, timedelta) else float(value)
    if math.isnan(seconds):
        raise ValueError("A TTL cannot be NaN")
    if seconds < 0:
        raise ValueError(f"A TTL cannot be negative, got {value!r}")
    if math.isinf(seconds):
        return None
    return seconds


def _local_name(uri: str) -> str:
    """``http://...CIM100#Conductor.r`` -> ``Conductor.r``."""
    return uri.rsplit("#", 1)[-1] if "#" in uri else uri.rsplit("/", 1)[-1]


def _looks_like_iri(key: str) -> bool:
    return "://" in key or key.startswith("urn:")


def _shortest(ttls: Sequence[float | None]) -> float | None:
    """The smallest TTL, reading ``None`` as infinitely long."""
    finite = [ttl for ttl in ttls if ttl is not None]
    return min(finite) if finite else None


class CachePolicy:
    """How long each field of a loaded object may be served from the cache.

    A rule is keyed by one of:

    ``L.ACLineSegment.r``, ``"Conductor.r"`` or a predicate IRI
        One field. A token names the field on a class and its subclasses; a
        predicate names every field read from it.
    ``L.ACLineSegment``
        Every field of a class and its subclasses.
    ``"SV"`` or a profile IRI
        Every field read from a predicate that CGMES profile declares. Needs a
        :class:`~lazycim.profiles.ProfileIndex`, see ``profile_index``.

    For each field the most specific rule wins: a field rule, then the class
    rule nearest the object's own class, then a profile rule, then
    ``default``. Among equally specific rules the shorter TTL wins. ``mRID``
    never expires: it is the object's identity.

    The policy is an immutable value, so one can be shared by many
    repositories; to change a repository's policy assign a new one to
    :attr:`CIMRepository.cache_policy <lazycim.repository.CIMRepository.cache_policy>`.

    Parameters
    ----------
    rules : Mapping[CIMField | CIMClass | str, TTL] | None
        TTL per key. A TTL is seconds or a :class:`~datetime.timedelta`;
        ``None`` never expires and ``0`` refetches on every read.
    default : TTL
        TTL of every field no rule matches. ``None``, the default, keeps the
        repository's historical behaviour: nothing ever expires.
    profile_index : ProfileIndex | "store"
        Where profile rules learn which profile declares a predicate.
        ``"store"`` reads it once from the repository's store, which works when
        each vocabulary is loaded into a named graph of its own; otherwise pass
        :meth:`ProfileIndex.from_files(...) <lazycim.profiles.ProfileIndex.from_files>`.
    profile_precedence : Sequence[str]
        Which profile a predicate belongs to when several declare it, such as
        ``IdentifiedObject.name``: the first keyword listed. Keywords not
        listed come after, in alphabetical order.

    Examples
    --------
    >>> from datetime import timedelta
    >>> from lazycim import L
    >>> policy = CachePolicy(
    ...     {"SV": 1, "SSH": timedelta(seconds=10), L.ACLineSegment.r: None},
    ...     default=timedelta(hours=24),
    ... )
    >>> policy.default
    86400.0
    """

    def __init__(
        self,
        rules: Mapping[RuleKey, TTL] | None = None,
        *,
        default: TTL = None,
        profile_index: ProfileIndex | Literal["store"] = "store",
        profile_precedence: Sequence[str] = DEFAULT_PRECEDENCE,
    ) -> None:
        if not (profile_index == "store" or isinstance(profile_index, ProfileIndex)):
            raise TypeError("profile_index must be a ProfileIndex or 'store'")

        self._default = normalize_ttl(default)
        self._profile_index = profile_index
        self._precedence = tuple(profile_precedence)

        normalized: dict[RuleKey, float | None] = {}
        # (class, field) -> ttl; predicate IRI or local name -> ttl; ...
        self._field_rules: dict[tuple[str, str], float | None] = {}
        self._iri_rules: dict[str, float | None] = {}
        self._local_rules: dict[str, float | None] = {}
        self._class_rules: dict[str, float | None] = {}
        self._keyword_rules: dict[str, float | None] = {}

        for key, value in (rules or {}).items():
            ttl = normalize_ttl(value)
            if isinstance(key, CIMField):
                self._field_rules[(key.class_name, key.field_name)] = ttl
                normalized[key] = ttl
            elif isinstance(key, CIMClass):
                # L.ACLineSegments and L.ACLineSegment are one rule.
                self._class_rules[key.class_name] = ttl
                normalized[CIMClass(key.class_name, key.class_name)] = ttl
            elif isinstance(key, str) and _looks_like_iri(key):
                # A predicate or a profile IRI: which one is only known once
                # a field's predicates and the profile index are at hand.
                self._iri_rules[key] = ttl
                normalized[key] = ttl
            elif isinstance(key, str) and "." in key:
                self._local_rules[key] = ttl
                normalized[key] = ttl
            elif isinstance(key, str) and key:
                self._keyword_rules[key] = ttl
                normalized[key] = ttl
            else:
                raise TypeError(
                    "A cache rule is keyed by L.Class, L.Class.field, a "
                    f"'Class.field' name, a profile keyword or an IRI; got {key!r}"
                )

        self._rules = MappingProxyType(normalized)

    # ------------------------------------------------------------------
    # Constructors
    # ------------------------------------------------------------------

    @classmethod
    def from_env(cls, name: str = "lazycim") -> CachePolicy:
        """A policy whose default TTL is read from ``{NAME}_CACHE_TTL``.

        Unset or blank means no expiry, so a repository built without a policy
        behaves as it always has.

        Parameters
        ----------
        name : str
            The settings prefix; ``"lazycim"`` reads ``LAZYCIM_CACHE_TTL``.

        Returns
        -------
        CachePolicy
            A policy with that default and no rules.

        Raises
        ------
        MissingSettingError
            When the variable is not a non-negative number of seconds.
        """
        value = env_str(name, ENV_SETTING)
        if value is None:
            return cls()
        try:
            return cls(default=float(value))
        except ValueError as error:
            raise MissingSettingError(
                f"{env_key(name, ENV_SETTING)} must be a non-negative number "
                f"of seconds, got {value!r}"
            ) from error

    @classmethod
    def cgmes_realtime(
        cls,
        *,
        sv: TTL = 1,
        ssh: TTL = 10,
        tp: TTL = 10,
        default: TTL = None,
        rules: Mapping[RuleKey, TTL] | None = None,
        profile_index: ProfileIndex | Literal["store"] = "store",
        profile_precedence: Sequence[str] = DEFAULT_PRECEDENCE,
    ) -> CachePolicy:
        """A starting point for a CGMES model that a live system keeps updating.

        State variables expire after a second, the steady-state hypothesis and
        the topology it implies after ten; equipment, geography and operation
        data never do.

        Parameters
        ----------
        sv, ssh, tp : TTL
            TTLs of the SV, SSH and TP profiles.
        default : TTL
            TTL of everything else.
        rules : Mapping | None
            More rules, merged over the profile ones.
        profile_index, profile_precedence
            As for :class:`CachePolicy`.

        Returns
        -------
        CachePolicy
            The preset policy.
        """
        merged: dict[RuleKey, TTL] = {"SV": sv, "SSH": ssh, "TP": tp}
        merged.update(rules or {})
        return cls(
            merged,
            default=default,
            profile_index=profile_index,
            profile_precedence=profile_precedence,
        )

    # ------------------------------------------------------------------
    # What the policy is
    # ------------------------------------------------------------------

    @property
    def rules(self) -> dict[RuleKey, float | None]:
        """Every rule, its TTL in seconds."""
        return dict(self._rules)

    @property
    def default(self) -> float | None:
        """The TTL of fields no rule matches, in seconds."""
        return self._default

    @property
    def profile_index(self) -> ProfileIndex | Literal["store"]:
        """Where profile rules look predicates up."""
        return self._profile_index

    @property
    def profile_precedence(self) -> tuple[str, ...]:
        """The profile order that settles a predicate several profiles declare."""
        return self._precedence

    @property
    def active(self) -> bool:
        """Whether anything can ever expire under this policy."""
        return bool(self._rules) or self._default is not None

    @property
    def needs_profiles(self) -> bool:
        """Whether resolving needs a profile index."""
        return bool(self._keyword_rules or self._iri_rules)

    @property
    def needs_classes(self) -> bool:
        """Whether resolving needs class chains beyond the object's own."""
        return bool(self._class_rules)

    # ------------------------------------------------------------------
    # Resolution
    # ------------------------------------------------------------------

    def home_profile(self, predicate: str, index: ProfileIndex) -> str | None:
        """The one profile IRI a predicate belongs to, or ``None``.

        A predicate several vocabularies declare belongs to the first of them
        in :attr:`profile_precedence`.
        """
        candidates = index.profiles_of_predicate(predicate)
        if not candidates:
            return None
        order = self._precedence

        def rank(profile: str) -> tuple[int, str, str]:
            keyword = index.keyword(profile) or ""
            position = order.index(keyword) if keyword in order else len(order)
            return position, keyword, profile

        return min(candidates, key=rank)

    def resolve(
        self,
        field_name: str,
        predicates: frozenset[str],
        chain: Sequence[str],
        *,
        class_chain: Sequence[str] | None = None,
        index: ProfileIndex | None = None,
    ) -> float | None:
        """The TTL of one field, in seconds, or ``None`` if it never expires.

        Parameters
        ----------
        field_name : str
            The field as the object exposes it, e.g. ``"r"`` or ``"Terminals"``.
        predicates : frozenset[str]
            The predicate IRIs the field is read from. For a reverse collection
            such as ``Terminals`` that is the forward predicate,
            ``Terminal.ConductingEquipment``.
        chain : Sequence[str]
            Local class names of the object, its own class first.
        class_chain : Sequence[str] | None
            The chain class rules are matched against, when it is not
            ``chain``: a reverse collection takes the class rules of the
            forward predicate's domain.
        index : ProfileIndex | None
            The index profile rules use; defaults to the policy's own when it
            holds one.

        Returns
        -------
        float | None
            Seconds, or ``None``.
        """
        if field_name == "mRID":
            return None
        if class_chain is None:
            class_chain = chain

        # 1. Field rules. Distance is how far up the chain the rule's class
        #    sits; a predicate rule's class is the prefix of its local name.
        best: tuple[int, float] | None = None
        best_ttl: float | None = None

        def consider(distance: int, ttl: float | None) -> None:
            nonlocal best, best_ttl
            rank = (distance, math.inf if ttl is None else ttl)
            if best is None or rank < best:
                best, best_ttl = rank, ttl

        for distance, cls in enumerate(chain):
            if (cls, field_name) in self._field_rules:
                consider(distance, self._field_rules[(cls, field_name)])

        for predicate in predicates:
            local = _local_name(predicate)
            owner = local.split(".", 1)[0]
            distance = (
                class_chain.index(owner) if owner in class_chain else len(class_chain)
            )
            if predicate in self._iri_rules:
                consider(distance, self._iri_rules[predicate])
            if local in self._local_rules:
                consider(distance, self._local_rules[local])

        if best is not None:
            return best_ttl

        # 2. Class rules, nearest ancestor first.
        for cls in class_chain:
            if cls in self._class_rules:
                return self._class_rules[cls]

        # 3. Profile rules, on each predicate's one home profile.
        if index is None and isinstance(self._profile_index, ProfileIndex):
            index = self._profile_index
        if index is not None and self.needs_profiles:
            matched: list[float | None] = []
            for predicate in predicates:
                home = self.home_profile(predicate, index)
                if home is None:
                    continue
                keyword = index.keyword(home)
                if keyword in self._keyword_rules:
                    matched.append(self._keyword_rules[keyword])
                elif home in self._iri_rules:
                    matched.append(self._iri_rules[home])
            if matched:
                return _shortest(matched)

        # 4. The default.
        return self._default

    def __repr__(self) -> str:
        rules = {
            (
                f"L.{key.class_name}"
                if isinstance(key, CIMClass)
                else f"L.{key.class_name}.{key.field_name}"
                if isinstance(key, CIMField)
                else key
            ): ttl
            for key, ttl in self._rules.items()
        }
        return f"CachePolicy(rules={rules!r}, default={self._default!r})"
