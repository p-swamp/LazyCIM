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

from rdflib import BNode, URIRef

from lazycim._rdf import to_sparql, to_term
from lazycim.graphs import GraphLayout, UnownedPredicateError
from lazycim.sparql import values_block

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

#: The most IRIs or quads one history query binds with VALUES.
_QUERY_CHUNK: Final = 1000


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


def _sort_key(q: Quad) -> tuple[str, str, str, str, str]:
    """An order on quads whose objects may be IRIs and literals alike."""
    return (q[0], q[1], type(q[2]).__name__, str(q[2]), q[3])


def _chunks[T](items: list[T]) -> Iterable[list[T]]:
    for start in range(0, len(items), _QUERY_CHUNK):
        yield items[start : start + _QUERY_CHUNK]


class _QuadIndex:
    """Quads by subject and by object, each list in first-seen order, no repeats."""

    def __init__(self) -> None:
        self._by_subject: dict[str, dict[Quad, None]] = {}
        self._by_object: dict[object, dict[Quad, None]] = {}

    def add(self, q: Quad) -> None:
        self._by_subject.setdefault(q[0], {})[q] = None
        self._by_object.setdefault(q[2], {})[q] = None

    def discard(self, q: Quad) -> None:
        self._by_subject.get(q[0], {}).pop(q, None)
        self._by_object.get(q[2], {}).pop(q, None)

    def matching(
        self, subject: str | None, obj: object, graphs: tuple[str, ...]
    ) -> list[Quad]:
        """The quads in ``graphs`` with this subject, or else with this IRI object."""
        found = (
            self._by_subject.get(subject, {})
            if subject is not None
            else self._by_object.get(URIRef(str(obj)), {})
        )
        return [q for q in found if q[3] in graphs]


def _wildcard_query(iris: list[str], graphs: tuple[str, ...]) -> str:
    """The spec's query for every quad with one of ``iris`` as subject or object."""
    body = (
        f"{{ {values_block('?s', iris)} ?s ?p ?o }} "
        f"UNION {{ {values_block('?o', iris)} ?s ?p ?o }}"
    )
    if graphs == (DEFAULT_GRAPH,):
        return f"SELECT ?s ?p ?o WHERE {{ {body} }}"
    return (
        f"SELECT ?s ?p ?o ?g WHERE {{ {values_block('?g', graphs)} "
        f"GRAPH ?g {{ {body} }} }}"
    )


def _stored_matches(
    wildcards: list[tuple], query: QueryFn
) -> dict[tuple[str, ...], _QuadIndex]:
    """What the store holds for each wildcard, per distinct tuple of graphs."""
    iris: dict[tuple[str, ...], dict[str, None]] = {}
    for subject, _predicate, obj, graphs in wildcards:
        iris.setdefault(graphs, {})[str(subject if subject is not None else obj)] = None
    found: dict[tuple[str, ...], _QuadIndex] = {}
    for graphs, group in iris.items():
        index = found[graphs] = _QuadIndex()
        for chunk in _chunks(list(group)):
            for row in query(_wildcard_query(chunk, graphs)):
                graph = str(row["g"]) if "g" in row else DEFAULT_GRAPH
                subject = row["s"]
                # A blank node keeps its N-Triples form, so it is never taken
                # for an IRI.
                name = f"_:{subject}" if isinstance(subject, BNode) else str(subject)
                index.add(quad(name, str(row["p"]), row["o"], graph))
    return found


def expand_wildcards(
    operations: list[tuple[str, tuple]],
    query: QueryFn,
    layout: GraphLayout | None,
) -> list[tuple[str, Quad]]:
    """Replace each wildcard removal by the concrete quads it removes.

    A wildcard is ``(s, None, None, graphs)`` or ``(None, None, o, graphs)``:
    every quad in ``graphs`` with subject ``s``, or with the IRI ``o`` as its
    object. It is replaced in place by the quads that earlier operations
    added, in their order, then by what the store holds, sorted. The store
    is asked once per distinct ``graphs`` and per thousand IRIs; without a
    wildcard it is not asked at all.

    Parameters
    ----------
    operations : list[tuple[str, tuple]]
        ``("add" | "remove", (s, p, o, g))`` operations, placed in graphs.
    query : QueryFn
        Runs the wildcard query; rows hold rdflib terms.
    layout : GraphLayout | None
        Unused; accepted so that every netting step takes the same arguments.

    Returns
    -------
    list[tuple[str, Quad]]
        The operations, each one concrete quad.
    """
    return _expand(operations, query)[0]


def _expand(
    operations: list[tuple[str, tuple]], query: QueryFn
) -> tuple[list[tuple[str, Quad]], set[Quad]]:
    """:func:`expand_wildcards`, and the quads it read from the store."""
    wildcards = [op for _kind, op in operations if op[1] is None]
    stored = _stored_matches(wildcards, query) if wildcards else {}
    read: set[Quad] = set()
    added = _QuadIndex()
    out: list[tuple[str, Quad]] = []
    for kind, op in operations:
        if op[1] is not None:
            q = quad(*op)
            out.append((kind, q))
            if kind == "add":
                added.add(q)
            continue
        subject, _predicate, obj, graphs = op
        in_flight = added.matching(subject, obj, graphs)
        seen = set(in_flight)
        from_store = [
            q for q in stored[graphs].matching(subject, obj, graphs) if q not in seen
        ]
        read.update(from_store)
        out.extend((kind, q) for q in in_flight + sorted(from_store, key=_sort_key))
    return out, read


def _presence_query(numbered: list[tuple[int, Quad]]) -> str:
    """Which of these quads the store holds, answered by their row numbers.

    Rows are matched by number, never by the terms the store returns, because
    a store may spell a literal differently from how it was written (Oxigraph
    reads ``"0.050"^^xsd:double`` back as ``"0.05"``).
    """
    if numbered[0][1][3] == DEFAULT_GRAPH:
        rows = " ".join(
            f"({i} <{s}> <{p}> {to_sparql(o)})" for i, (s, p, o, _g) in numbered
        )
        return f"SELECT ?i WHERE {{ VALUES (?i ?s ?p ?o) {{ {rows} }} ?s ?p ?o }}"
    rows = " ".join(
        f"({i} <{s}> <{p}> {to_sparql(o)} <{g}>)" for i, (s, p, o, g) in numbered
    )
    return (
        f"SELECT ?i WHERE {{ VALUES (?i ?s ?p ?o ?g) {{ {rows} }} "
        "GRAPH ?g { ?s ?p ?o } }"
    )


def _present_before(quads: list[Quad], query: QueryFn) -> dict[Quad, bool]:
    """Whether the store holds each quad, asked a thousand quads at a time."""
    numbered = list(enumerate(quads))
    default = [(i, q) for i, q in numbered if q[3] == DEFAULT_GRAPH]
    named = [(i, q) for i, q in numbered if q[3] != DEFAULT_GRAPH]
    present = dict.fromkeys(quads, False)
    for group in (named, default):
        for chunk in _chunks(group):
            for row in query(_presence_query(chunk)):
                present[quads[int(str(row["i"]))]] = True
    return present


def _simulate(
    operations: list[tuple[str, Quad]], before: Mapping[Quad, bool]
) -> tuple[set[Quad], set[Quad]]:
    """Run the operations in order over ``before``: the quads added and removed.

    Returns
    -------
    tuple[set[Quad], set[Quad]]
        The quads absent before and present after, and the reverse.
    """
    state = dict(before)
    for kind, q in operations:
        state[q] = kind == "add"
    added = {q for q, now in state.items() if now and not before.get(q, False)}
    removed = {q for q, now in state.items() if not now and before.get(q, False)}
    return added, removed


def net_changeset(
    operations: list[tuple[str, Quad]],
    query: QueryFn,
    layout: GraphLayout | None,
    *,
    present: Iterable[Quad] = (),
) -> ChangeSet:
    """The exact change the operations make to the store.

    The store is asked which of the operations' distinct quads it holds; the
    operations are then run in order over that state. A removal of a value
    the store never held, such as a guessed spelling of an old value, and an
    addition of a value it already holds both vanish.

    A quad with a blank node cannot be asked about, since a blank node names
    nothing outside the result it came in: it is taken to be present before
    when the first operation on it removes it, as without a store.

    Parameters
    ----------
    operations : list[tuple[str, Quad]]
        Concrete operations, as :func:`expand_wildcards` returns them.
    query : QueryFn
        Runs the presence query.
    layout : GraphLayout | None
        Maps each graph to its profile.
    present : Iterable[Quad]
        Quads known to be in the store, such as those the store just
        returned for a wildcard; they are not asked about again.

    Returns
    -------
    ChangeSet
    """
    before = dict.fromkeys(present, True)
    first: dict[Quad, str] = {}
    for kind, q in operations:
        first.setdefault(q, kind)
    for q, kind in first.items():
        if q not in before and isinstance(q[2], BNode):
            before[q] = kind == "remove"
    asked = [q for q in first if q not in before]
    if asked:
        before.update(_present_before(asked, query))
    added, removed = _simulate(operations, before)
    return ChangeSet.from_quads(added, removed, layout)


def exact_changeset(
    operations: list[tuple[str, tuple]],
    query: QueryFn,
    layout: GraphLayout | None,
) -> ChangeSet:
    """The exact change placed operations make: wildcards expanded, then netted.

    What the store returns for a wildcard is present by construction, so only
    the other quads are asked about.

    Parameters
    ----------
    operations : list[tuple[str, tuple]]
        Placed operations, wildcards included, as quads.
    query : QueryFn
        Runs the wildcard and presence queries.
    layout : GraphLayout | None
        Maps each graph to its profile.

    Returns
    -------
    ChangeSet
    """
    concrete, read = _expand(operations, query)
    return net_changeset(concrete, query, layout, present=read)


def changeset_from_operations(
    operations: list[tuple[str, tuple]],
    layout: GraphLayout | None,
    known: Iterable[Quad] = (),
) -> ChangeSet:
    """The change the operations make, guessed without asking the store.

    A quad is taken to be present before when it is in ``known``, or when the
    first operation on it removes it; every other quad is taken to be absent.
    The operations then run in order, a wildcard removing every quad present
    at that point (known, or added so far) with its subject or object in its
    graphs. This is exact for what the repository read and wrote; a wildcard
    cannot see what it never read.

    Parameters
    ----------
    operations : list[tuple[str, tuple]]
        Placed operations, wildcards included, as :func:`expand_wildcards`
        takes them.
    layout : GraphLayout | None
        Maps each graph to its profile.
    known : Iterable[Quad]
        Quads known to be in the store, such as those of the deleted objects.

    Returns
    -------
    ChangeSet
    """
    before = set(known)
    first_seen: set[Quad] = set()
    for kind, op in operations:
        if op[1] is None:
            continue
        q = quad(*op)
        if q not in first_seen:
            first_seen.add(q)
            if kind == "remove":
                before.add(q)
    present = set(before)
    index = _QuadIndex()
    for q in present:
        index.add(q)
    for kind, op in operations:
        if op[1] is None:
            subject, _predicate, obj, graphs = op
            gone = index.matching(subject, obj, graphs)
        elif kind == "add":
            q = quad(*op)
            present.add(q)
            index.add(q)
            continue
        else:
            gone = [quad(*op)]
        for q in gone:
            present.discard(q)
            index.discard(q)
    return ChangeSet.from_quads(present - before, before - present, layout)


__all__ = [
    "DEFAULT_GRAPH",
    "DEFAULT_PROFILE",
    "UNOWNED_PROFILE",
    "ChangeSet",
    "ProfileDelta",
    "Quad",
    "QueryFn",
    "changeset_from_operations",
    "exact_changeset",
    "expand_wildcards",
    "net_changeset",
    "profile_of",
    "quad",
]
