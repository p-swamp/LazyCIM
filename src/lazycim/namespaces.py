"""What a repository says about the namespaces it works in.

LazyCIM names classes and fields by a short local name. A model that mixes
namespaces -- ``cim:`` with its European extension in ``eu:``, or the Network
Code in ``nc:`` and ``cu:`` -- can use one short name for more than one thing.
This module holds the vocabulary for that: the warnings and error raised when a
short name is ambiguous, and the read-only description a repository gives of
the namespaces it knows (``repo.namespaces``).

Nothing here is needed to use LazyCIM. A model in one namespace never meets
any of it.
"""

from __future__ import annotations

from collections.abc import Callable, Iterator, Mapping, Sequence
from dataclasses import dataclass
from types import MappingProxyType


class NamespaceWarning(UserWarning):
    """Base class of every warning about namespaces.

    Filter on it to silence or escalate all of them at once::

        warnings.simplefilter("error", NamespaceWarning)
    """


class AmbiguousNameWarning(NamespaceWarning):
    """A short name matched candidates in more than one namespace.

    Parameters
    ----------
    name : str
        The short name that was used, e.g. ``"Equipment"``.
    candidates : Sequence[str]
        The IRIs it could mean.
    chosen : str
        The IRI that was used.
    qualified : Sequence[str]
        The candidates spelled with their prefix, which settle the choice when
        written instead of the short name. Defaults to the IRIs themselves.
    """

    def __init__(
        self,
        name: str,
        candidates: Sequence[str],
        chosen: str,
        qualified: Sequence[str] = (),
    ) -> None:
        self.name = name
        self.candidates = tuple(candidates)
        self.chosen = chosen
        self.qualified = tuple(qualified) or self.candidates
        super().__init__(
            f"{name!r} is ambiguous: it matches {', '.join(self.qualified)}. "
            f"Using {chosen}. To choose explicitly, write the qualified name "
            f"({' or '.join(repr(form) for form in self.qualified)}), or set "
            "search_order= or ambiguity= on the CIMRepository."
        )


class NamespaceAliasWarning(NamespaceWarning):
    """Two namespace IRIs were found to name the same things.

    Parameters
    ----------
    alias : NamespaceAlias
        The equivalence, with the evidence for it.
    """

    def __init__(self, alias: NamespaceAlias) -> None:
        self.alias = alias
        same_prefix = "yes" if alias.same_prefix else "no"
        if alias.applied:
            outcome = "so they are treated as the same namespace"
        else:
            outcome = (
                "so they are probably the same namespace (namespace_aliases="
                "'apply' would treat them as one)"
            )
        super().__init__(
            f"{alias.data_uri} is used in the data and {alias.canonical_uri} in "
            f"the ontology; {alias.matched} of {alias.total} names match "
            f"(same prefix: {same_prefix}), {outcome}."
        )


class AmbiguousNameError(LookupError):
    """A short name matched candidates in more than one namespace, in strict mode.

    Attributes
    ----------
    name : str
        The short name that was used.
    candidates : tuple[str, ...]
        The IRIs it could mean.
    """

    def __init__(self, name: str, candidates: Sequence[str]) -> None:
        self.name = name
        self.candidates = tuple(candidates)
        super().__init__(
            f"{name!r} is ambiguous: it matches {', '.join(self.candidates)}. "
            "Name the namespace, e.g. with its prefix, or set ambiguity='warn' "
            "or 'order' on the CIMRepository."
        )


@dataclass(frozen=True)
class NamespaceInfo:
    """One namespace a repository knows.

    Attributes
    ----------
    uri : str
        The namespace IRI, ending in ``#`` or ``/``.
    prefix : str
        The short label for it. A label is not identity: two stores may bind
        the same prefix to different IRIs.
    sources : tuple[str, ...]
        Where it came from: ``"explicit"`` (``namespaces=``), ``"default"``
        (``default_namespace=``), ``"ontology"`` (the RDFS declares names in
        it) and ``"backend"`` (the store binds a prefix for it).
    is_ontology : bool
        Whether the RDFS declares classes or properties in it.
    """

    uri: str
    prefix: str
    sources: tuple[str, ...] = ()
    is_ontology: bool = False


@dataclass(frozen=True)
class NamespaceAlias:
    """Two IRIs that name the same things, as detected from the data.

    Attributes
    ----------
    data_uri : str
        The IRI the data states.
    canonical_uri : str
        The IRI the ontology declares.
    matched, total : int
        How many of the names only the canonical namespace declares are
        stated under the data's IRI, out of how many it declares.
    same_prefix : bool
        Whether both are bound to the same prefix (``eu`` and ``eu1``); always
        true for a detected alias, as only such a pair is looked at.
    applied : bool
        Whether reads and filters treat them as one namespace
        (``namespace_aliases="apply"``) or the alias is only reported.
    """

    data_uri: str
    canonical_uri: str
    matched: int
    total: int
    same_prefix: bool
    applied: bool


class NamespaceView(Mapping):
    """The namespaces a repository knows, read-only (``repo.namespaces``).

    Behaves as a mapping of prefix to :class:`NamespaceInfo`; indexing by the
    namespace IRI works too.

    Examples
    --------
    >>> from lazycim.namespaces import NamespaceInfo, NamespaceView
    >>> view = NamespaceView([NamespaceInfo("http://x/ns#", "x", ("explicit",))])
    >>> view.prefixes
    {'x': 'http://x/ns#'}
    >>> view["x"].uri
    'http://x/ns#'
    """

    def __init__(
        self,
        infos: Sequence[NamespaceInfo] | Callable[[], Sequence[NamespaceInfo]],
        search_order: Sequence[str] | Callable[[], Sequence[str]] = (),
        aliases: Sequence[NamespaceAlias] | Callable[[], Sequence[NamespaceAlias]] = (),
    ) -> None:
        # Each may be given as a function: the view then reads it afresh, which
        # is how it shows a prefix the repository relabelled once it knew two
        # namespaces to be one.
        self._source_infos = infos
        self._source_order = search_order
        self._source_aliases = aliases

    @property
    def _infos(self) -> Mapping[str, NamespaceInfo]:
        source = self._source_infos
        infos = source() if callable(source) else source
        return MappingProxyType({info.prefix: info for info in infos})

    @property
    def prefixes(self) -> dict[str, str]:
        """Prefix to namespace IRI."""
        return {prefix: info.uri for prefix, info in self._infos.items()}

    @property
    def search_order(self) -> tuple[str, ...]:
        """The prefixes tried first when a short name is ambiguous."""
        source = self._source_order
        return tuple(source() if callable(source) else source)

    @property
    def aliases(self) -> tuple[NamespaceAlias, ...]:
        """Namespaces detected to be the same, as ``NamespaceAlias`` objects.

        Looking for them reads what the data states, which is done on the
        first look at this, not when the view is made.
        """
        source = self._source_aliases
        if callable(source):
            self._source_aliases = source = tuple(source())
        return tuple(source)

    def __getitem__(self, key: str) -> NamespaceInfo:
        if key in self._infos:
            return self._infos[key]
        for info in self._infos.values():
            if info.uri == key:
                return info
        raise KeyError(
            f"Unknown namespace {key!r}; known prefixes: "
            f"{', '.join(self._infos) or 'none'}"
        )

    def __iter__(self) -> Iterator[str]:
        return iter(self._infos)

    def __len__(self) -> int:
        return len(self._infos)

    def __repr__(self) -> str:
        # Looked for first: finding an alias can relabel a prefix.
        aliases = self.aliases
        infos = self._infos
        if not infos:
            return "<NamespaceView: no namespaces>"
        width = max(len(prefix) for prefix in infos)
        lines = [
            f"{prefix:<{width}}  {info.uri}  [{', '.join(info.sources)}]"
            for prefix, info in infos.items()
        ]
        if self.search_order:
            lines.append(f"search order: {', '.join(self.search_order)}")
        for alias in aliases:
            lines.append(f"alias: {alias.data_uri} -> {alias.canonical_uri}")
        return "\n".join(lines)


__all__ = [
    "AmbiguousNameError",
    "AmbiguousNameWarning",
    "NamespaceAlias",
    "NamespaceAliasWarning",
    "NamespaceInfo",
    "NamespaceView",
    "NamespaceWarning",
]
