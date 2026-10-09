"""The namespaces a repository works in, and how it settles a short name.

A repository knows its namespaces from up to three places: the ones the user
named (``namespaces=`` and ``default_namespace=``), the ones the store's RDFS
declares names in, and the prefixes the backend binds for those. The last two
are *discovered*, which costs one query, so it is done the first time something
needs it and cached until :meth:`NamespaceRegistry.invalidate`.

Prefixes are labels, not identity: two stores may bind ``cim`` to different
IRIs, and a store loaded from several CIM versions binds ``cim`` and ``cim1``
in load order. Everything here therefore works on namespace IRIs and treats a
prefix only as a way to write one.
"""

from __future__ import annotations

import os
import re
import warnings
from collections.abc import Callable, Mapping, Sequence
from typing import Any

from lazycim.constants import CIMS_STEREOTYPE, UML_ENUMERATION
from lazycim.namespaces import (
    AmbiguousNameError,
    NamespaceAlias,
    NamespaceAliasWarning,
    NamespaceInfo,
    NamespaceView,
    NamespaceWarning,
)

#: Warnings skip every frame under this directory to reach the user's code.
_PACKAGE_DIR = os.path.dirname(__file__)

NAMESPACE_MODES = ("auto", "explicit")
ALIAS_POLICIES = ("apply", "off")

_PREFIX = re.compile(r"^[A-Za-z_][\w.-]*$")

#: A namespace is taken for another's alias only on evidence: at least this
#: many of the names only that other namespace declares are stated under it.
ALIAS_MIN_NAMES = 3

_RDF = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"
_RDFS = "http://www.w3.org/2000/01/rdf-schema#"
_OWL = "http://www.w3.org/2002/07/owl#"

#: Every class and property IRI the ontology mentions, with what it is. The
#: classes are found as declared, as either end of a subclass link, and as a
#: property's domain, because an RDFS file rarely declares all of them. The
#: values of an enumeration (``LimitKind.highVoltage``) are individuals of a
#: class stereotyped so; they are names the ontology declares, not classes.
_DISCOVERY_QUERY = f"""
SELECT DISTINCT ?iri ?kind
WHERE {{
    {{ VALUES ?type {{ <{_RDFS}Class> <{_OWL}Class> }} ?iri a ?type .
      BIND("class" AS ?kind) }}
    UNION {{ ?iri <{_RDFS}subClassOf> ?parent . BIND("class" AS ?kind) }}
    UNION {{ ?child <{_RDFS}subClassOf> ?iri . BIND("class" AS ?kind) }}
    UNION {{ ?property <{_RDFS}domain> ?iri . BIND("class" AS ?kind) }}
    UNION {{ ?iri <{_RDFS}domain> ?class . BIND("property" AS ?kind) }}
    UNION {{ VALUES ?type {{ <{_RDF}Property> <{_OWL}ObjectProperty>
                            <{_OWL}DatatypeProperty> }}
            ?iri a ?type . BIND("property" AS ?kind) }}
    UNION {{ ?enumeration <{CIMS_STEREOTYPE}> <{UML_ENUMERATION}> .
            ?iri a ?enumeration . BIND("value" AS ?kind) }}
    FILTER(isIRI(?iri))
}}
"""


def is_iri(text: str) -> bool:
    """Whether `text` is written as a full IRI rather than ``prefix:local``."""
    return "://" in text or text.startswith("urn:")


def normalize_namespace(namespace: str) -> str:
    """End a namespace in ``#`` unless it already ends in ``#`` or ``/``."""
    if namespace.endswith(("#", "/")):
        return namespace
    return f"{namespace}#"


def namespace_and_local(iri: str) -> tuple[str, str]:
    """Split an IRI at its last ``#``, else its last ``/``.

    The fallback for an IRI no registered namespace claims; the namespace is
    returned with its separator, so ``namespace + local`` is the IRI again.
    """
    separator = "#" if "#" in iri else "/"
    head, sep, local = iri.rpartition(separator)
    return (head + sep, local) if sep else ("", iri)


def derive_prefix(uri: str) -> str:
    """A readable prefix for a namespace IRI that has none bound.

    The last path segment, lower-cased, without a trailing version number:
    ``http://iec.ch/TC57/CIM100#`` becomes ``cim``, ``https://cim4.eu/ns/nc#``
    becomes ``nc``.
    """
    head = uri.rstrip("#/")
    segment = re.split(r"[#/:]", head)[-1].lower()
    segment = re.sub(r"[^a-z0-9]+", "_", segment).strip("_")
    trimmed = segment.rstrip("0123456789")
    label = trimmed if len(trimmed) >= 2 else segment
    if not label or not label[0].isalpha():
        return "ns"
    return label


class NamespaceRegistry:
    """The namespaces of one repository, and the policy for ambiguous names.

    Parameters
    ----------
    query : Callable
        Runs a SPARQL query and returns its rows (``CIMRepository._query``);
        used for the one discovery query.
    backend : Any
        The store. Only an optional ``namespaces()`` method is read from it.
    namespaces : Mapping[str, str] | None
        Explicit ``{prefix: namespace IRI}``.
    default_namespace : str | None
        The namespace short names fall back to; registered like any other.
    search_order : Sequence[str] | None
        Prefixes (or namespace IRIs), most preferred first.
    mode : {"auto", "explicit"}
        ``explicit`` knows only `namespaces` and `default_namespace`; ``auto``
        also what the store declares, an explicit prefix winning a clash.
    aliases : {"apply", "off"} | Mapping[str, str]
        ``apply`` looks for namespaces the data states under another IRI than
        the ontology's and treats each pair as one; ``off`` does not look. A
        mapping ``{data IRI: ontology IRI}`` names the pairs outright, for a
        store that binds no prefixes to find them by; nothing is looked for.

    Raises
    ------
    ValueError
        For a value outside the choices above, a malformed prefix or IRI, a
        prefix repeated or one IRI under two prefixes, or (in ``explicit``
        mode, where it can be checked) a `search_order` entry no namespace has.
    """

    def __init__(
        self,
        query: Callable[..., list[dict[str, Any]]],
        backend: Any = None,
        *,
        namespaces: Mapping[str, str] | None = None,
        default_namespace: str | None = None,
        search_order: Sequence[str] | None = None,
        mode: str = "auto",
        aliases: str | Mapping[str, str] = "apply",
    ) -> None:
        self._named_aliases = self._validate_aliases(aliases)
        if self._named_aliases is not None:
            aliases = "apply"
        for label, value, choices in (
            ("namespace_mode", mode, NAMESPACE_MODES),
            ("namespace_aliases", aliases, ALIAS_POLICIES),
        ):
            if value not in choices:
                raise ValueError(
                    f"{label} must be one of {', '.join(map(repr, choices))}, "
                    f"got {value!r}"
                )
        self._query = query
        self._backend = backend
        self._mode = mode
        self._alias_policy = aliases
        self.default_namespace = default_namespace
        self._explicit = self._validate_namespaces(namespaces)
        self._order_spec = self._validate_order(search_order)

        self._warned: set[tuple[str, tuple[str, ...]]] = set()
        self._discovered = False
        self._infos: dict[str, NamespaceInfo] = {}
        self._classes: dict[str, tuple[str, ...]] = {}
        #: Namespace -> the local names the ontology declares in it.
        self._ontology_names: dict[str, frozenset[str]] = {}
        #: Namespace -> the prefix the store binds for it, used or not.
        self._bound_prefixes: dict[str, str] = {}
        #: The bindings the namespaces were labelled from, prefix -> namespace.
        self._bindings: dict[str, str] = {}
        #: Prefix a data file uses for a namespace that is an alias -> its canonical one.
        self._spellings: dict[str, str] = {}
        self._alias_cache: tuple[NamespaceAlias, ...] | None = None
        self._detecting = False
        self._order: tuple[str, ...] = ()
        self._rebuild({}, set(), {})

        if mode == "explicit":
            unknown = [e for e in self._order_spec if not self._knows(e)]
            if unknown:
                raise ValueError(
                    f"search_order names {', '.join(map(repr, unknown))}, which "
                    f"no namespace has; known prefixes: {', '.join(self._infos)}"
                )

    # ======================================================
    # Configuration
    # ======================================================

    @staticmethod
    def _validate_namespaces(
        namespaces: Mapping[str, str] | None,
    ) -> dict[str, str]:
        if namespaces is None:
            return {}
        if not isinstance(namespaces, Mapping):
            # ValueError like every other bad setting, not TypeError.
            raise ValueError(  # noqa: TRY004
                "namespaces must map prefix to namespace IRI, got "
                f"{type(namespaces).__name__}"
            )
        explicit: dict[str, str] = {}
        for prefix, uri in namespaces.items():
            if not isinstance(prefix, str) or not _PREFIX.match(prefix):
                raise ValueError(f"{prefix!r} is not a valid namespace prefix")
            if not isinstance(uri, str) or not uri.strip():
                raise ValueError(
                    f"The namespace for prefix {prefix!r} must be a non-empty "
                    f"IRI, got {uri!r}"
                )
            explicit[prefix] = normalize_namespace(uri.strip())
        owners: dict[str, str] = {}
        for prefix, uri in explicit.items():
            if uri in owners:
                raise ValueError(
                    f"Prefixes {owners[uri]!r} and {prefix!r} both name {uri}; "
                    "a namespace has one prefix"
                )
            owners[uri] = prefix
        return explicit

    @staticmethod
    def _validate_aliases(aliases: object) -> dict[str, str] | None:
        """The aliases a mapping names, normalized; None for a policy name."""
        if isinstance(aliases, str) or not isinstance(aliases, Mapping):
            return None
        named: dict[str, str] = {}
        for data_uri, canonical in aliases.items():
            if not (
                isinstance(data_uri, str)
                and isinstance(canonical, str)
                and data_uri.strip()
                and canonical.strip()
            ):
                raise ValueError(
                    f"namespace_aliases maps {data_uri!r} to {canonical!r}; "
                    "both must be namespace IRIs"
                )
            data_uri = normalize_namespace(data_uri.strip())
            canonical = normalize_namespace(canonical.strip())
            if data_uri == canonical:
                raise ValueError(f"namespace_aliases maps {data_uri} to itself")
            named[data_uri] = canonical
        return named

    @staticmethod
    def _validate_order(search_order: Sequence[str] | None) -> tuple[str, ...]:
        if search_order is None:
            return ()
        if isinstance(search_order, str) or not isinstance(search_order, Sequence):
            raise ValueError(  # noqa: TRY004
                "search_order must be a list of prefixes or namespace IRIs, "
                f"got {type(search_order).__name__}"
            )
        order = tuple(search_order)
        for entry in order:
            if not isinstance(entry, str) or not entry.strip():
                raise ValueError(f"search_order entry {entry!r} is not a prefix")
        duplicates = sorted({e for e in order if order.count(e) > 1})
        if duplicates:
            raise ValueError(f"search_order repeats {', '.join(map(repr, duplicates))}")
        return order

    def _knows(self, entry: str) -> bool:
        return entry in self._infos or any(
            info.uri == normalize_namespace(entry) for info in self._infos.values()
        )

    @property
    def mode(self) -> str:
        return self._mode

    @property
    def alias_policy(self) -> str:
        return self._alias_policy

    # ======================================================
    # Discovery
    # ======================================================

    def invalidate(self) -> None:
        """Forget what was discovered, so the next lookup reads the store again."""
        self._discovered = False
        self._classes = {}
        self._ontology_names = {}
        self._bound_prefixes = {}
        self._bindings = {}
        self._spellings = {}
        self._alias_cache = None
        self._rebuild({}, set(), {})

    def _ensure(self) -> None:
        """Run discovery once, on the first lookup that needs it."""
        if self._discovered:
            return
        if self._mode == "explicit":
            self._discovered = True
            return
        # Only a completed read counts: a store that failed (a dropped
        # connection) is asked again, not taken to have no ontology.
        classes, used, names = self._read_ontology()
        self._discovered = True
        self._classes = {local: tuple(sorted(iris)) for local, iris in classes.items()}
        self._ontology_names = {ns: frozenset(found) for ns, found in names.items()}
        self._bindings = self._read_bindings(used)
        self._rebuild(self._bindings, used, self._classes)

    def _read_ontology(
        self,
    ) -> tuple[dict[str, set[str]], set[str], dict[str, set[str]]]:
        """What the ontology declares: class IRIs by local name, the namespaces
        it uses, and the local names it declares in each."""
        classes: dict[str, set[str]] = {}
        used: set[str] = set()
        names: dict[str, set[str]] = {}
        try:
            rows = self._query(_DISCOVERY_QUERY, kind="ontology")
        except (ValueError, KeyError):
            return classes, used, names
        for row in rows:
            iri = row.get("iri")
            if not iri:
                continue
            namespace, local = namespace_and_local(iri)
            if not namespace or not local:
                continue
            names.setdefault(namespace, set()).add(local)
            if row.get("kind") == "value":
                continue
            used.add(namespace)
            if row.get("kind") == "class":
                classes.setdefault(local, set()).add(iri)
        return classes, used, names

    def _read_bindings(self, used: set[str]) -> dict[str, str]:
        """The backend's prefix bindings for namespaces that are actually used.

        A graph binds a dozen prefixes of its own (``owl``, ``xsd``, ...) that
        nothing in the model uses; keeping only the used ones drops them.
        """
        probe = getattr(self._backend, "namespaces", None)
        if probe is None:
            return {}
        try:
            result = probe()
            pairs = result.items() if isinstance(result, Mapping) else list(result)
            bound = {str(prefix): str(uri) for prefix, uri in pairs}
        except (TypeError, ValueError, AttributeError):
            return {}
        self._bound_prefixes = {uri: prefix for prefix, uri in sorted(bound.items())}
        wanted = set(used) | set(self._explicit.values())
        if self.default_namespace:
            wanted.add(self.default_namespace)
        return {
            prefix: uri
            for prefix, uri in sorted(bound.items())
            if uri in wanted and _PREFIX.match(prefix)
        }

    def _rebuild(
        self,
        bindings: Mapping[str, str],
        used: set[str],
        classes: Mapping[str, tuple[str, ...]],
    ) -> None:
        """Merge the explicit, default, bound and discovered namespaces."""
        entries: dict[str, tuple[str, set[str]]] = {}  # uri -> (prefix, sources)
        taken: set[str] = set()

        def add(uri: str, prefix: str | None, source: str) -> None:
            if uri in entries:
                entries[uri][1].add(source)
                return
            label = prefix or derive_prefix(uri)
            candidate, n = label, 0
            while candidate in taken:
                n += 1
                candidate = f"{label}{n}"
            taken.add(candidate)
            entries[uri] = (candidate, {source})

        for prefix, uri in self._explicit.items():
            add(uri, prefix, "explicit")
        bound_by_uri: dict[str, str] = {}
        for prefix, uri in bindings.items():
            bound_by_uri.setdefault(uri, prefix)
        # Explicit prefixes are claimed first, so a bound one that clashes with
        # them is relabelled by `add` rather than shadowing them.
        default = self.default_namespace
        if default:
            add(default, bound_by_uri.get(default), "default")
        for uri in sorted(used | set(bound_by_uri)):
            add(uri, bound_by_uri.get(uri), "ontology" if uri in used else "backend")
            if uri in used and uri in bound_by_uri:
                entries[uri][1].add("backend")

        self._infos = {
            prefix: NamespaceInfo(
                uri,
                prefix,
                tuple(s for s in _SOURCE_ORDER if s in sources),
                uri in used,
            )
            for uri, (prefix, sources) in entries.items()
        }
        self._by_uri = {info.uri: info.prefix for info in self._infos.values()}
        self._order = self._resolve_order()

    def _resolve_order(self) -> tuple[str, ...]:
        """The search order as namespace IRIs; entries nothing matches are reported."""
        order: list[str] = []
        for entry in self._order_spec:
            if entry in self._infos:
                order.append(self._infos[entry].uri)
            elif is_iri(entry):
                order.append(normalize_namespace(entry))
            elif self._discovered:
                self._warn_once(
                    ("search_order", (entry,)),
                    f"search_order names {entry!r}, which no known namespace has "
                    f"(known prefixes: {', '.join(self._infos) or 'none'}); ignored.",
                    NamespaceWarning,
                )
        return tuple(order)

    # ======================================================
    # Names
    # ======================================================

    def is_empty(self) -> bool:
        """Whether no namespace is known at all, so legacy behaviour applies.

        Answered from what is known now; it never triggers discovery. Before
        discovery, a repository that can still discover is not empty.
        """
        if self._infos:
            return False
        return self._mode == "explicit" or self._discovered

    def is_legacy(self) -> bool:
        """Whether the repository runs as it did before namespaces were tracked.

        True when no namespace is known: none named, and (once discovery has
        run, which this triggers when it can still change the answer) none
        declared by the store either. A repository with any namespace is not.
        """
        if self._infos:
            return False
        self._ensure()
        return self.is_empty()

    def has_ontology(self) -> bool:
        """Whether the store's RDFS declares names in any namespace."""
        self._ensure()
        return any(info.is_ontology for info in self._infos.values())

    def warn_once(
        self, key: tuple[str, tuple[str, ...]], message: str, category: type[Warning]
    ) -> None:
        """Warn at the caller's code, once per `key`."""
        self._warn_once(key, message, category)

    def split(self, iri: str) -> tuple[str, str]:
        """Split an IRI into ``(namespace, local name)``.

        The longest known namespace that is a prefix of the IRI, provided the
        rest is a single name; else at the last ``#``, or the last ``/``. Never
        triggers discovery, so it is safe on every hot path.
        """
        best = ""
        for uri in self._by_uri:
            if len(uri) > len(best) and iri.startswith(uri):
                rest = iri[len(uri) :]
                if rest and "#" not in rest and "/" not in rest:
                    best = uri
        if best:
            return best, iri[len(best) :]
        return namespace_and_local(iri)

    def expand(self, name: str) -> str | None:
        """Write ``eu:X``, ``eu:X.y`` or a full IRI as a full IRI.

        A bare name is not qualified, so it gives ``None``.

        Raises
        ------
        KeyError
            For a prefix no namespace has; the message lists the known ones.
        """
        if is_iri(name):
            return name
        prefix, colon, local = name.partition(":")
        if not colon:
            return None
        return f"{self.prefix_namespace(prefix, name)}{local}"

    def prefix_namespace(self, prefix: str, written: str | None = None) -> str:
        """The namespace IRI a registered prefix stands for.

        Raises
        ------
        KeyError
            For a prefix no namespace has; the message lists the known ones.
        """
        self._ensure()
        info = self._infos.get(prefix)
        if info is None:
            # A prefix only the data uses, for a namespace that is an alias.
            self.aliases()
            if prefix in self._spellings:
                return self._spellings[prefix]
            info = self._infos.get(prefix)
        if info is None:
            where = f" in {written!r}" if written else ""
            raise KeyError(
                f"Unknown namespace prefix {prefix!r}{where}; known prefixes: "
                f"{', '.join(self._infos) or 'none'}"
            )
        return info.uri

    def prefix_of(self, namespace: str) -> str:
        """The prefix a namespace is written with; one is derived when it has none."""
        self._ensure()
        return self._by_uri.get(namespace) or derive_prefix(namespace)

    def namespace_for(self, text: str) -> str | None:
        """The namespace IRI a user wrote as a prefix or an IRI, else ``None``."""
        if is_iri(text) or "#" in text or "/" in text:
            return normalize_namespace(text)
        self._ensure()
        info = self._infos.get(text)
        return info.uri if info else None

    def qualify(self, iri: str) -> str:
        """Write an IRI with its prefix (``eu:X``) when its namespace has one."""
        namespace, local = self.split(iri)
        prefix = self._by_uri.get(namespace)
        return f"{prefix}:{local}" if prefix else iri

    def classes_named(self, local: str) -> list[str]:
        """The class IRIs the ontology declares with this local name."""
        self._ensure()
        return list(self._classes.get(local, ()))

    def equivalents(self, iri: str) -> tuple[str, ...]:
        """The IRIs that mean the same as `iri`, itself first.

        Only itself unless `iri` is in a namespace that an applied alias merges
        with another: then the same name in each of them. Finding that out reads
        the data's names, once.
        """
        applied = [alias for alias in self.aliases() if alias.applied]
        if not applied:
            return (iri,)
        namespace, local = self.split(iri)
        for alias in applied:
            if namespace in (alias.data_uri, alias.canonical_uri):
                same = {
                    f"{member}{local}"
                    for member in self._members(alias.canonical_uri, applied)
                }
                return (iri, *sorted(same - {iri}))
        return (iri,)

    def canonical(self, iri: str) -> str:
        """The IRI new data is written with for `iri`; itself unless it is an alias."""
        applied = [alias for alias in self.aliases() if alias.applied]
        if not applied:
            return iri
        namespace, local = self.split(iri)
        for alias in applied:
            if namespace == alias.data_uri:
                return f"{alias.canonical_uri}{local}"
        return iri

    def ontology_form(self, iri: str) -> str:
        """The IRI the ontology declares `iri` under.

        `iri` itself unless it is in a namespace the data states beside the
        ontology's (an applied alias). Meant for what the ontology does not
        mention: a name in a namespace the ontology declares is answered
        without looking for aliases, which costs the predicate catalog.
        """
        if self._alias_policy == "off" or self._mode == "explicit":
            return iri
        self._ensure()
        # An alias is a namespace that stands for one of the ontology's, so a
        # store with no ontology has none, and a name the ontology declares is
        # not one.
        if not self.has_ontology() or self._is_ontology_name(iri):
            return iri
        return self.canonical(iri)

    def known_ontology_form(self, iri: str) -> str:
        """:meth:`ontology_form` from what is already known: never reads the store."""
        if self._alias_cache is None:
            return iri
        return self.canonical(iri)

    def _is_ontology_name(self, iri: str) -> bool:
        namespace = self.split(iri)[0]
        return any(
            info.is_ontology and info.uri == namespace for info in self._infos.values()
        )

    @staticmethod
    def _members(canonical: str, applied: Sequence[NamespaceAlias]) -> list[str]:
        """A namespace and every namespace aliased to it."""
        return [
            canonical,
            *(a.data_uri for a in applied if a.canonical_uri == canonical),
        ]

    # ======================================================
    # Ambiguity
    # ======================================================

    def choose(
        self,
        name: str,
        candidates: Sequence[str],
        *,
        legacy_pick: str | None = None,
    ) -> str | None:
        """Pick one of several IRIs a short name could mean.

        Only candidates from *different* namespaces are ambiguous; several in
        one namespace are not, and `legacy_pick` (what LazyCIM chose before
        namespaces were tracked) settles them. Across namespaces, in order: the
        first namespace of the search order that has one; else the default
        namespace's (`legacy_pick` among them first); else it is an error. The
        answer depends on the configuration and the candidates only, never on
        their order or on what was read before.

        Returns
        -------
        str | None
            The chosen IRI, or None when there are no candidates.

        Raises
        ------
        AmbiguousNameError
            When the candidates span namespaces and neither the search order
            nor the default namespace has one; it lists the qualified spellings.
        """
        unique = sorted(set(candidates))
        if not unique:
            return None
        legacy = legacy_pick if legacy_pick in unique else None
        if len({self.split(c)[0] for c in unique}) < 2:
            return legacy or unique[0]

        self._ensure()
        ordered = self._first_in_order(unique)
        if ordered is not None:
            return ordered
        default = self.default_namespace
        in_default = [c for c in unique if default and self.split(c)[0] == default]
        if in_default:
            return legacy if legacy in in_default else in_default[0]
        raise AmbiguousNameError(name, unique, [self.qualify(c) for c in unique])

    def _first_in_order(self, candidates: Sequence[str]) -> str | None:
        """The candidate whose namespace comes first in the search order."""
        rank = {uri: n for n, uri in enumerate(self._order)}
        ranked = [
            (rank[namespace], candidate)
            for candidate in candidates
            if (namespace := self.split(candidate)[0]) in rank
        ]
        return min(ranked)[1] if ranked else None

    def _warn_once(
        self,
        key: tuple[str, tuple[str, ...]],
        message: str | Warning,
        category: type[Warning] | None = None,
    ) -> None:
        """Warn at the caller's code, once per `key`."""
        if key in self._warned:
            return
        self._warned.add(key)
        # Skips every frame in the package: the lookup can be many calls deep.
        warnings.warn(message, category, skip_file_prefixes=(_PACKAGE_DIR,))

    # ======================================================
    # Introspection
    # ======================================================

    def aliases(self) -> tuple[NamespaceAlias, ...]:
        """The namespaces the data states under another IRI than the ontology's.

        Detected once, the first time anything asks, by at most one bounded
        query (see :meth:`_detect`). Each is reported by one
        ``NamespaceAliasWarning``.
        """
        if self._alias_cache is not None:
            return self._alias_cache
        if self._named_aliases is not None:
            # Named by the user: used as given, with nothing looked for or said.
            self._alias_cache = tuple(
                NamespaceAlias(data_uri, canonical, 0, 0, False, True)
                for data_uri, canonical in sorted(self._named_aliases.items())
            )
            return self._alias_cache
        if self._alias_policy == "off" or self._mode == "explicit" or self._detecting:
            return ()
        self._ensure()
        self._detecting = True
        try:
            try:
                found = self._detect()
            except (ValueError, KeyError):
                return ()
        finally:
            self._detecting = False
        self._alias_cache = found
        self._adopt_prefixes(found)
        for alias in found:
            self._warn_once(
                ("alias", (alias.data_uri, alias.canonical_uri)),
                NamespaceAliasWarning(alias),
            )
        return found

    def _adopt_prefixes(self, found: Sequence[NamespaceAlias]) -> None:
        """Let the prefix the data's files use name the namespace it is an alias of.

        The data's ``eu`` and the ontology's ``eu`` cannot both be bound by a
        store, so the second was numbered (``eu1``). Once they are known to be
        one namespace, it takes the plain label the data's files use, when that
        is free; and the data's prefix is accepted for it either way.
        """
        relabel = dict(self._bindings)
        changed = False
        for alias in found:
            if not alias.applied:
                continue
            prefix = self._bound_prefixes.get(alias.data_uri)
            if not prefix:
                continue
            self._spellings[prefix] = alias.canonical_uri
            taken = (
                prefix in self._infos and self._infos[prefix].uri != alias.canonical_uri
            )
            # Only a plain label is taken over: when the data's is the
            # numbered one (eu1), the ontology namespace already has eu.
            plain = prefix == prefix.rstrip("0123456789")
            if alias.same_prefix and plain and not taken and prefix not in relabel:
                for label in [
                    p for p, uri in relabel.items() if uri == alias.canonical_uri
                ]:
                    del relabel[label]
                relabel[prefix] = alias.canonical_uri
                changed = True
        if changed:
            self._rebuild(
                relabel,
                {i.uri for i in self._infos.values() if i.is_ontology},
                self._classes,
            )

    def _same_prefix(self, first: str, second: str) -> bool:
        """Whether the store binds both namespaces to the same prefix.

        A graph cannot bind one prefix to two namespaces: the second file to
        declare ``eu`` gets ``eu1``. So the prefixes agree when they agree
        before a trailing number.
        """
        stems = {
            self._bound_prefixes.get(uri, "").rstrip("0123456789")
            for uri in (first, second)
        }
        return len(stems) == 1 and "" not in stems

    def _detect(self) -> tuple[NamespaceAlias, ...]:
        """The data namespaces that state another ontology namespace's names.

        A candidate is a namespace the store binds a prefix for, beside the
        ontology namespace of the same prefix (``eu`` and ``eu1``: a store
        cannot bind one prefix to two IRIs). The evidence is the names only
        that ontology namespace declares -- a name two of them declare says
        nothing -- of which at least ``ALIAS_MIN_NAMES`` must be stated under
        the candidate. All candidates are asked about in one query, whose
        every lookup fixes a predicate, a type or an object: it costs what the
        vocabulary is, never what the store is. A namespace the ontology
        declares names in is never an alias, so two ontology namespaces (CIM100
        and the CIM18 one) are never merged.
        """
        ontology = sorted(info.uri for info in self._infos.values() if info.is_ontology)
        pairs = [
            (data_uri, canonical, names)
            for data_uri in sorted(self._bound_prefixes)
            if data_uri not in ontology
            for canonical in ontology
            if self._same_prefix(data_uri, canonical)
            and (names := self._own_names(canonical, ontology))
        ]
        if not pairs:
            return ()
        stated = self._stated(
            {f"{data_uri}{name}" for data_uri, _c, names in pairs for name in names}
        )
        best: dict[str, NamespaceAlias] = {}
        for data_uri, canonical, names in pairs:
            matched = sum(f"{data_uri}{name}" in stated for name in names)
            if matched < ALIAS_MIN_NAMES:
                continue
            if data_uri in best and best[data_uri].matched >= matched:
                continue
            best[data_uri] = NamespaceAlias(
                data_uri,
                canonical,
                matched,
                len(names),
                True,
                self._alias_policy == "apply",
            )
        return tuple(best[uri] for uri in sorted(best))

    def _own_names(self, namespace: str, ontology: Sequence[str]) -> frozenset[str]:
        """The names `namespace` declares and no other ontology namespace does."""
        others: set[str] = set()
        for uri in ontology:
            if uri != namespace:
                others |= self._ontology_names.get(uri, frozenset())
        return self._ontology_names.get(namespace, frozenset()) - others

    def _stated(self, iris: set[str]) -> set[str]:
        """Which of `iris` the data states, as a predicate, a type or an object."""
        values = " ".join(f"<{iri}>" for iri in sorted(iris))
        rows = self._query(
            f"""
            SELECT ?iri WHERE {{
                VALUES ?iri {{ {values} }}
                FILTER EXISTS {{
                    {{ ?s ?iri ?o }} UNION {{ ?s a ?iri }} UNION {{ ?s ?p ?iri }}
                }}
            }}
            """,
            kind="catalog",
        )
        return {row["iri"] for row in rows if "iri" in row}

    def view(self) -> NamespaceView:
        """A read-only description of the namespaces known now."""
        self._ensure()

        def infos() -> list[NamespaceInfo]:
            return list(self._infos.values())

        def order() -> tuple[str, ...]:
            return tuple(self._by_uri[u] for u in self._order if u in self._by_uri)

        return NamespaceView(infos, order, self.aliases)


#: The order sources are listed in.
_SOURCE_ORDER = ("explicit", "default", "ontology", "backend")
