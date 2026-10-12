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
import warnings
from collections.abc import Callable, Iterable, Mapping, Sequence
from datetime import timedelta
from types import MappingProxyType
from typing import TYPE_CHECKING, Any, Literal

from lazycim._names import property_name
from lazycim.config import MissingSettingError, env_key, env_str
from lazycim.export import DEFAULT_PRECEDENCE, ProfileIndex
from lazycim.lazy import CIMClass, CIMField

if TYPE_CHECKING:
    from lazycim.models import DynamicCIMObject
    from lazycim.repository import CIMRepository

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


#: Reads an attribute without going through ``DynamicCIMObject.__getattribute__``,
#: so bookkeeping never triggers the expiry check it is part of.
def _peek(obj: object, name: str) -> Any:
    """Read an attribute of an object, bypassing its expiry and reverse hooks.

    The cache bookkeeping is a pydantic private attribute, which lives in the
    private store rather than the instance dict.
    """
    private = object.__getattribute__(obj, "__pydantic_private__")
    if private is not None and name in private:
        return private[name]
    return object.__getattribute__(obj, name)


def _poke(obj: object, name: str, value: Any) -> None:
    """Set one of an object's private cache attributes, bypassing its hooks."""
    object.__getattribute__(obj, "__pydantic_private__")[name] = value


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
        :class:`~lazycim.export.ProfileIndex`, see ``profile_index``.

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
        :meth:`ProfileIndex.from_files(...) <lazycim.export.ProfileIndex.from_files>`.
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


# ======================================================
# Runtime: what each loaded object may still serve
# ======================================================


class FieldTTLs(dict[str, float]):
    """TTL per field of one class, holding only fields that can expire.

    One table is shared by every loaded object of a class and changed in
    place when the policy changes, so objects never need re-stamping. Reading
    a field that is not in the table costs one dictionary miss.
    """

    __slots__ = ("shortest",)

    def __init__(self, ttls: Mapping[str, float] | None = None) -> None:
        super().__init__(ttls or {})
        self.shortest = min(self.values(), default=math.inf)

    def refill(self, ttls: Mapping[str, float]) -> None:
        """Replace every entry, in place."""
        self.clear()
        self.update(ttls)
        self.shortest = min(self.values(), default=math.inf)


class _Tombstone(FieldTTLs):
    """The table of an object the store no longer holds: every field is gone."""

    __slots__ = ()

    def __contains__(self, name: object) -> bool:
        return isinstance(name, str) and not name.startswith("_")


#: The table of an object nothing can expire on: the class default.
NO_EXPIRY = FieldTTLs()

#: The table of an object deleted from the store.
TOMBSTONE = _Tombstone()


def _data_fields(obj: DynamicCIMObject) -> set[str]:
    """The names of the values an object holds, model fields and extras."""
    extra = _peek(obj, "__pydantic_extra__") or {}
    return set(type(obj).model_fields) | set(extra)


def _class_local_names(chain: Iterable[str]) -> tuple[str, ...]:
    return tuple(_local_name(cls) for cls in chain)


class _ExpiryTracker:
    """A repository's view of which loaded fields have expired.

    Kept apart from the policy so the policy stays a pure value: the tracker
    holds what depends on the store -- class chains, the predicates each field
    was read from, the profile index -- and the clock.

    Every loaded object carries three attributes, stamped here:
    ``_fetched_at`` (clock reading when it was fetched), ``_ttl_fields`` (the
    shared :class:`FieldTTLs` of its class) and ``_fetch_group`` (the URIs it
    was fetched with). A refetch reloads the whole object, so one timestamp
    serves every field: a field expires ``ttl`` seconds after ``_fetched_at``.
    """

    def __init__(self, repo: CIMRepository, policy: CachePolicy, clock: Clock) -> None:
        self.repo = repo
        self.clock = clock
        self._policy = policy
        self._tables: dict[str | None, FieldTTLs] = {}
        self._names: dict[str | None, set[str]] = {}
        self._predicates: dict[str | None, dict[str, set[str]]] = {}
        self._reverse: dict[str | None, set[str]] = {}
        self._classes: dict[str | None, type] = {}
        self._dirty: set[str | None] = set()
        self._memo: dict[tuple, float | None] = {}
        self._index: ProfileIndex | None = None
        self._index_loaded = False
        #: URIs being refreshed right now; reads of them never re-enter.
        self.refreshing: set[str] = set()

    # ------------------------------------------------------------------
    # Policy
    # ------------------------------------------------------------------

    @property
    def policy(self) -> CachePolicy:
        return self._policy

    @policy.setter
    def policy(self, policy: CachePolicy) -> None:
        if policy.profile_index is not self._policy.profile_index:
            self._index, self._index_loaded = None, False
        self._policy = policy
        self._memo.clear()
        for rdf_type, table in self._tables.items():
            self._fill(rdf_type, table)

    def forget_resolution(self) -> None:
        """Drop everything learned from the ontology; tables rebuild on next use."""
        self._memo.clear()
        if self._policy.profile_index == "store":
            self._index, self._index_loaded = None, False
        self._dirty = set(self._tables)

    # ------------------------------------------------------------------
    # Stamping
    # ------------------------------------------------------------------

    def stamp(
        self,
        obj: DynamicCIMObject,
        *,
        group: tuple[str, ...] | None = None,
        field_predicates: Mapping[str, set[str]] | None = None,
        reverse_fields: Iterable[str] = (),
    ) -> None:
        """Record that ``obj`` was just fetched, and give it its class's table."""
        table = self._table_for(
            obj._rdf_type,
            type(obj),
            field_predicates or {},
            reverse_fields,
        )
        _poke(obj, "_fetched_at", self.clock())
        _poke(obj, "_fetch_group", group)
        _poke(obj, "_ttl_fields", table)

    def _table_for(
        self,
        rdf_type: str | None,
        cls: type,
        field_predicates: Mapping[str, set[str]],
        reverse_fields: Iterable[str],
    ) -> FieldTTLs:
        changed = rdf_type in self._dirty
        table = self._tables.get(rdf_type)
        if table is None:
            table = self._tables[rdf_type] = FieldTTLs()
            changed = True

        known = self._predicates.setdefault(rdf_type, {})
        for name, predicates in field_predicates.items():
            bucket = known.setdefault(name, set())
            if not predicates <= bucket:
                bucket |= predicates
                changed = True

        reverse = self._reverse.setdefault(rdf_type, set())
        for name in reverse_fields:
            if name not in reverse:
                reverse.add(name)
                changed = True

        names = self._names.setdefault(rdf_type, set())
        # The model only ever widens, so its fields need re-reading only when
        # the class object itself changed.
        if self._classes.get(rdf_type) is not cls:
            self._classes[rdf_type] = cls
            fields = set(cls.model_fields) | set(known)
        else:
            fields = set(known)
        if not fields <= names:
            names |= fields
            changed = True

        if changed:
            self._dirty.discard(rdf_type)
            self._fill(rdf_type, table)
        return table

    def _fill(self, rdf_type: str | None, table: FieldTTLs) -> None:
        if not self._policy.active:
            table.refill({})
            return

        chain = self._chain(rdf_type)
        ontology = self._ontology_predicates(rdf_type)
        known = self._predicates.get(rdf_type, {})
        reverse = self._reverse.get(rdf_type, set())
        ttls: dict[str, float] = {}
        for name in self._names.get(rdf_type, ()):
            predicates = frozenset(known.get(name, set()) | ontology.get(name, set()))
            ttl = self._resolve(rdf_type, name, predicates, chain, name in reverse)
            if ttl is not None:
                ttls[name] = ttl
        table.refill(ttls)

    def _chain(self, rdf_type: str | None) -> tuple[str, ...]:
        if rdf_type is None:
            return ()
        return _class_local_names(self.repo._ontology.chain(rdf_type))

    def _ontology_predicates(self, rdf_type: str | None) -> dict[str, set[str]]:
        """Field -> predicates, from domain declarations already discovered.

        Read from the repository's cache only: schema discovery has asked
        these questions by the time an object exists, so this costs nothing
        and gives a TTL to fields the store has no value for yet.
        """
        if rdf_type is None:
            return {}
        found: dict[str, set[str]] = {}
        ontology = self.repo._ontology
        for cls in ontology.chain(rdf_type):
            for predicate, _range in ontology.discovered_domain(cls):
                name = property_name(predicate)
                found.setdefault(name, set()).add(predicate)
        return found

    def _resolve(
        self,
        rdf_type: str | None,
        name: str,
        predicates: frozenset[str],
        chain: tuple[str, ...],
        is_reverse: bool,
    ) -> float | None:
        key = (rdf_type, name, predicates, is_reverse)
        if key in self._memo:
            return self._memo[key]

        policy = self._policy
        class_chain: Sequence[str] | None = None
        if is_reverse:
            # A reverse collection is made of the forward predicate's
            # statements, so class rules come from that predicate's domain.
            class_chain = ()
            if policy.needs_classes and predicates:
                predicate = min(predicates)
                local = _local_name(predicate)
                if "." in local:
                    domain = predicate[: -len(local)] + local.split(".", 1)[0]
                    class_chain = _class_local_names(self.repo._ontology.chain(domain))

        index = self.profile_index() if policy.needs_profiles else None
        ttl = policy.resolve(
            name, predicates, chain, class_chain=class_chain, index=index
        )
        self._memo[key] = ttl
        return ttl

    def profile_index(self) -> ProfileIndex:
        """The index profile rules use, read from the store at most once."""
        if not self._index_loaded:
            source = self._policy.profile_index
            if source == "store":
                index = ProfileIndex.from_store(self.repo)
                if not index and self._policy.needs_profiles:
                    warnings.warn(
                        "The cache policy has profile rules, but the store holds "
                        "no vocabulary named graphs, so no field matches them. "
                        "Load each CGMES vocabulary into its own named graph, or "
                        "pass profile_index=ProfileIndex.from_files(...).",
                        UserWarning,
                        stacklevel=2,
                    )
            else:
                index = source
            self._index, self._index_loaded = index, True
        assert self._index is not None
        return self._index

    # ------------------------------------------------------------------
    # Questions
    # ------------------------------------------------------------------

    def is_stale(self, obj: DynamicCIMObject, now: float | None = None) -> bool:
        """Whether any field of ``obj`` has expired, so a batch should reload it."""
        table = _peek(obj, "_ttl_fields")
        if not table:
            return False
        if now is None:
            now = self.clock()
        if now - _peek(obj, "_fetched_at") < table.shortest:
            return False
        uri = obj._uri
        return uri not in self.repo._deleted and uri not in self.repo._created

    def on_read(self, obj: DynamicCIMObject, name: str) -> None:
        """Refetch ``obj`` if ``name`` has expired; raise if the store dropped it.

        Called by ``DynamicCIMObject.__getattribute__`` only for names in the
        object's table, so this is the slow path.
        """
        uri = obj._uri
        if uri is None or uri in self.refreshing:
            return

        table = _peek(obj, "_ttl_fields")
        if table is TOMBSTONE:
            if name in _data_fields(obj):
                raise ObjectDeletedError(uri)
            return

        ttl = table.get(name)
        repo = self.repo
        if ttl is None or uri in repo._created or uri in repo._deleted:
            return
        now = self.clock()
        if now - _peek(obj, "_fetched_at") < ttl:
            return

        batch = [obj, *self._expired_siblings(obj, name, now)]
        repo.stats.objects_expired += len(batch)
        repo._refresh_objects(batch)
        if _peek(obj, "_ttl_fields") is TOMBSTONE:
            raise ObjectDeletedError(uri)

    def _expired_siblings(
        self, obj: DynamicCIMObject, name: str, now: float
    ) -> list[DynamicCIMObject]:
        """Objects fetched in the same batch as ``obj`` whose ``name`` expired too.

        A loop reading one field across a result list then costs one batch
        after expiry instead of one refetch per object.
        """
        group = _peek(obj, "_fetch_group")
        if not group:
            return []
        repo = self.repo
        siblings: list[DynamicCIMObject] = []
        for uri in group:
            other = repo.object_cache.get(uri)
            if other is None or other is obj:
                continue
            if _peek(other, "_fetch_group") is not group:
                continue
            ttl = _peek(other, "_ttl_fields").get(name)
            if ttl is None or uri in repo._created or uri in repo._deleted:
                continue
            if now - _peek(other, "_fetched_at") >= ttl:
                siblings.append(other)
        return siblings

    # ------------------------------------------------------------------
    # Forcing expiry
    # ------------------------------------------------------------------

    def class_names(self, obj: DynamicCIMObject) -> tuple[str, ...]:
        """The local class names ``obj`` is an instance of, its own first."""
        rdf_type = obj._rdf_type
        return self._chain(rdf_type) if rdf_type else (type(obj).__name__,)

    def expire(
        self,
        selected: Iterable[tuple[DynamicCIMObject, set[str] | None]],
        profile: str | None = None,
    ) -> None:
        """Mark fields expired now; ``None`` names every field of the object.

        The object gets a private copy of its table with those fields at zero,
        so its next read refetches it; the refetch stamps the shared table back.
        """
        repo = self.repo
        for obj, names in selected:
            table = _peek(obj, "_ttl_fields")
            uri = obj._uri
            if table is TOMBSTONE or uri in repo._created or uri in repo._deleted:
                continue
            chosen = _data_fields(obj) if names is None else set(names)
            if profile is not None:
                chosen &= self._profile_fields(obj, profile)
            chosen.discard("mRID")
            if not chosen:
                continue
            marked = FieldTTLs(table)
            marked.update(dict.fromkeys(chosen, 0.0))
            marked.shortest = 0.0
            _poke(obj, "_ttl_fields", marked)

    def _profile_fields(self, obj: DynamicCIMObject, profile: str) -> set[str]:
        """The fields of ``obj`` whose home profile is ``profile`` (keyword or IRI)."""
        index = self.profile_index()
        rdf_type = obj._rdf_type
        known = self._predicates.get(rdf_type, {})
        ontology = self._ontology_predicates(rdf_type)
        fields: set[str] = set()
        for name in _data_fields(obj):
            for predicate in known.get(name, set()) | ontology.get(name, set()):
                home = self._policy.home_profile(predicate, index)
                if home is not None and profile in (home, index.keyword(home)):
                    fields.add(name)
        return fields
