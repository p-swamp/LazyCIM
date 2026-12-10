"""Triple-level changes: what a commit adds to and removes from each profile's graph.

A :class:`ChangeSet` holds, per profile, the exact quads a commit added and
removed. Its objects are always the rdflib terms the backend writes, made by
:func:`quad`, so two change sets compare equal exactly when they describe the
same triples.
"""

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import dataclass
from typing import Final

from lazycim._rdf import to_term
from lazycim.graphs import GraphLayout, UnownedPredicateError

#: A subject IRI, a predicate IRI, an rdflib object term and a graph IRI.
Quad = tuple[str, str, object, str]

#: Runs a SELECT and returns its rows, each cell an rdflib term.
QueryFn = Callable[[str], list[dict[str, object]]]

#: The graph of quads written without a graph layout.
DEFAULT_GRAPH: Final = ""

#: The profile of quads written without a graph layout.
DEFAULT_PROFILE: Final = "DEFAULT"

#: The profile of the layout's graph for values no profile owns.
UNOWNED_PROFILE: Final = "UNOWNED"


def quad(subject: str, predicate: str, obj: object, graph: str) -> Quad:
    """A quad whose object is the rdflib term the backend writes for ``obj``.

    Parameters
    ----------
    subject, predicate : str
        The subject and predicate IRIs.
    obj : object
        An rdflib term, or a Python value (a ``str`` IRI for ``rdf:type``).
    graph : str
        The graph IRI, or :data:`DEFAULT_GRAPH`.

    Returns
    -------
    Quad
        The quad, with ``obj`` passed through :func:`lazycim._rdf.to_term`.
    """
    return (subject, predicate, to_term(obj), graph)


def profile_of(graph: str, layout: GraphLayout | None) -> str | None:
    """The profile keyword whose data graph is ``graph``.

    Parameters
    ----------
    graph : str
        A graph IRI, or :data:`DEFAULT_GRAPH`.
    layout : GraphLayout | None
        The store's layout; ``None`` when the store has no named graphs.

    Returns
    -------
    str | None
        The first keyword in sorted order whose model graph is ``graph``,
        :data:`UNOWNED_PROFILE` for the layout's unowned graph,
        :data:`DEFAULT_PROFILE` for the default graph without a layout, or
        ``None`` for a graph outside the layout.
    """
    if layout is None:
        return DEFAULT_PROFILE if graph == DEFAULT_GRAPH else None
    for keyword, model_graph in sorted(layout.model.items()):
        if model_graph == graph:
            return keyword
    if graph == layout.unowned:
        return UNOWNED_PROFILE
    return None


@dataclass(frozen=True)
class ProfileDelta:
    """The quads one commit added to and removed from one profile's graph.

    Attributes
    ----------
    profile : str
        The layout keyword, such as ``"SSH"``.
    graph : str
        The data graph of that profile.
    added, removed : frozenset[Quad]
        The quads added and removed.
    """

    profile: str
    graph: str
    added: frozenset[Quad]
    removed: frozenset[Quad]

    def inverse(self) -> ProfileDelta:
        """The delta that undoes this one: added and removed swapped."""
        return ProfileDelta(self.profile, self.graph, self.removed, self.added)

    def is_empty(self) -> bool:
        """True when nothing was added or removed."""
        return not self.added and not self.removed


@dataclass(frozen=True)
class ChangeSet:
    """The quads a commit added and removed, grouped by profile.

    Attributes
    ----------
    deltas : Mapping[str, ProfileDelta]
        One delta per profile that changed, sorted by profile. Empty deltas
        are dropped on construction.
    """

    deltas: Mapping[str, ProfileDelta]

    def __post_init__(self) -> None:
        kept = {
            key: delta
            for key, delta in sorted(self.deltas.items())
            if not delta.is_empty()
        }
        object.__setattr__(self, "deltas", kept)

    def inverse(self) -> ChangeSet:
        """The change set that undoes this one."""
        return ChangeSet({key: delta.inverse() for key, delta in self.deltas.items()})

    def is_empty(self) -> bool:
        """True when no profile changed."""
        return not self.deltas

    def profiles(self) -> tuple[str, ...]:
        """The profiles that changed, sorted."""
        return tuple(self.deltas)

    def then(self, later: ChangeSet) -> ChangeSet:
        """The net change of this change set followed by ``later``.

        Per profile, a quad added by one and removed by the other cancels
        out: ``added = (a1 - r2) | (a2 - r1)`` and
        ``removed = (r1 - a2) | (r2 - a1)``.

        Raises
        ------
        ValueError
            If a profile is in a different graph in the two change sets.
        """
        deltas = dict(self.deltas)
        for profile, second in later.deltas.items():
            first = deltas.get(profile)
            if first is None:
                deltas[profile] = second
                continue
            if first.graph != second.graph:
                raise ValueError(
                    f"profile {profile} is in graph {first.graph} and then in "
                    f"{second.graph}"
                )
            a1, r1, a2, r2 = first.added, first.removed, second.added, second.removed
            deltas[profile] = ProfileDelta(
                profile, first.graph, (a1 - r2) | (a2 - r1), (r1 - a2) | (r2 - a1)
            )
        return ChangeSet(deltas)

    @classmethod
    def from_quads(
        cls,
        added: Iterable[Quad],
        removed: Iterable[Quad],
        layout: GraphLayout | None,
    ) -> ChangeSet:
        """Group added and removed quads by the profile of their graph.

        Parameters
        ----------
        added, removed : Iterable[Quad]
            The quads added and removed. No quad may be in both.
        layout : GraphLayout | None
            Maps each graph to its profile; ``None`` puts every quad of the
            default graph in :data:`DEFAULT_PROFILE`.

        Returns
        -------
        ChangeSet

        Raises
        ------
        ValueError
            If a quad is both added and removed.
        UnownedPredicateError
            If a quad's graph belongs to no profile of ``layout``.
        """
        added, removed = frozenset(added), frozenset(removed)
        if both := added & removed:
            raise ValueError(f"quads both added and removed: {sorted(map(str, both))}")
        graphs: dict[str, str] = {}
        sides: dict[str, tuple[set[Quad], set[Quad]]] = {}
        for is_removal, quads in ((False, added), (True, removed)):
            for q in quads:
                profile = profile_of(q[3], layout)
                if profile is None:
                    raise UnownedPredicateError(
                        q[1], layout.data_graphs if layout else ()
                    )
                graphs.setdefault(profile, q[3])
                sides.setdefault(profile, (set(), set()))[is_removal].add(q)
        return cls(
            {
                profile: ProfileDelta(
                    profile, graphs[profile], frozenset(a), frozenset(r)
                )
                for profile, (a, r) in sides.items()
            }
        )


__all__ = [
    "DEFAULT_GRAPH",
    "DEFAULT_PROFILE",
    "UNOWNED_PROFILE",
    "ChangeSet",
    "ProfileDelta",
    "Quad",
    "QueryFn",
    "profile_of",
    "quad",
]
