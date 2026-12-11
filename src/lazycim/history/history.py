"""A repository's history: what ``repo.history`` returns."""

from __future__ import annotations

from collections.abc import Iterable
from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Final, Literal

from loguru import logger

from lazycim.graphs import GraphLayout
from lazycim.history.changeset import UNOWNED_PROFILE, ChangeSet, Quad
from lazycim.history.config import HistoryConfig
from lazycim.history.errors import BeforeGenesisError
from lazycim.history.replay import Triple, forward, reverse
from lazycim.history.revision import Revision
from lazycim.history.store import Head, HistoryStore, profile_graphs

if TYPE_CHECKING:
    from lazycim.backends.oxigraph import OxigraphBackend
    from lazycim.repository import CIMRepository

#: How many times ``as_of`` plans again when the head moves during a reverse
#: replay, before it replays forward only.
_RETRIES: Final = 3


def _oxigraph_backend() -> type[OxigraphBackend]:
    """The Oxigraph backend class, or an ImportError that names the extra."""
    try:
        from lazycim.backends.oxigraph import OxigraphBackend
    except ImportError as error:
        raise ImportError(
            "History.as_of builds the past in an embedded Oxigraph store; "
            "install it with: pip install 'lazycim[oxigraph]'"
        ) from error
    return OxigraphBackend


@dataclass(frozen=True)
class ReplayPlan:
    """How to rebuild one profile's graph as it was at one revision.

    Attributes
    ----------
    profile : str
        The profile keyword.
    graph : str
        Its live data graph.
    direction : {"forward", "reverse"}
        Apply the revisions after an anchor, or undo those after the target
        from the live graph.
    source : str | None
        The graph to start from: the anchor's copy (forward) or the live
        graph (reverse); ``None`` for an empty graph, when the profile
        joined the layout after the target.
    start : int
        The seq `source` stands for: the anchor's, or the head's.
    target : int
        The seq to rebuild.
    steps : int
        How many revisions the replay applies or undoes.
    """

    profile: str
    graph: str
    direction: Literal["forward", "reverse"]
    source: str | None
    start: int
    target: int
    steps: int


def _aware(moment: datetime, name: str) -> datetime:
    if moment.utcoffset() is None:
        raise ValueError(f"{name} must be timezone-aware")
    return moment


class History:
    """The history of one repository's store.

    Revisions it returns are read from their stored payload: their object
    changes are complete, their change set is empty.

    Parameters
    ----------
    repo : CIMRepository
        The repository whose store holds the history.
    store : HistoryStore
        Reads and writes the history graphs.
    """

    def __init__(self, repo: CIMRepository, store: HistoryStore) -> None:
        self._repo = repo
        self._store = store

    @property
    def config(self) -> HistoryConfig:
        """Where the history graphs go, and each profile's policy."""
        return self._store.config

    def head(self) -> Revision | None:
        """The latest revision; ``None`` before the first commit."""
        return self._store.head_revision()

    def at(self, t: datetime) -> Revision:
        """The revision valid at `t`: the latest with a valid time at or before it.

        Of several revisions with the same valid time, the last committed.

        Raises
        ------
        ValueError
            For a naive `t`.
        BeforeGenesisError
            When `t` is before the first revision, or there is none yet.
        """
        found = self._store.revision_at(_aware(t, "t"))
        if found is None:
            raise BeforeGenesisError(t, self._store.genesis_time())
        return found

    def revisions(
        self, since: datetime | None = None, until: datetime | None = None
    ) -> list[Revision]:
        """The revisions with a valid time after `since` and up to `until`, by seq.

        Parameters
        ----------
        since : datetime | None
            Exclusive lower bound; none when ``None``.
        until : datetime | None
            Inclusive upper bound; none when ``None``.

        Raises
        ------
        ValueError
            For a naive bound.
        """
        return self._store.revisions(
            None if since is None else _aware(since, "since"),
            None if until is None else _aware(until, "until"),
        )

    def changeset(self, rev_id: str) -> ChangeSet:
        """The exact triples a revision added and removed, per profile.

        For a snapshot-policy profile, the difference between its snapshot
        and the profile as it was one revision before. Quads name the
        profile's live graph. Genesis changed nothing.

        Raises
        ------
        KeyError
            For an id the history does not have.
        HistoryDivergedError
            When rebuilding a snapshot profile's previous state finds the
            store written outside LazyCIM.
        """
        store = self._store
        seq, deltas = store.revision_deltas(rev_id)
        if seq == 0:
            return ChangeSet(deltas={})
        graphs = profile_graphs(store.layout)
        added: list[Quad] = []
        removed: list[Quad] = []
        for profile, delta in deltas.items():
            if "added" in delta:
                plus = store.graph_triples(delta["added"])
                minus = store.graph_triples(delta["removed"])
            elif "snapshot" in delta:
                anchor = store.anchor(profile, seq - 1)
                before = (
                    set()
                    if anchor is None  # nothing recorded before: all of it is new
                    else forward(
                        store.graph_triples(anchor[1]),
                        store.steps(profile, anchor[0], seq - 1),
                        profile=profile,
                    )
                )
                after = store.graph_triples(delta["snapshot"])
                plus, minus = after - before, before - after
            else:  # a checkpoint alone: the profile did not change
                continue
            graph = graphs[profile]
            added += [(str(s), str(p), o, graph) for s, p, o in plus]
            removed += [(str(s), str(p), o, graph) for s, p, o in minus]
        return ChangeSet.from_quads(added, removed, store.layout)

    def as_of(
        self, t: datetime, profiles: Iterable[str] | None = None
    ) -> CIMRepository:
        """The model as it was at valid time `t`, as a read-only repository.

        Each profile is rebuilt from its nearest full copy, replaying the
        revisions in between, or by undoing the latest revisions from the
        live graph when that touches fewer; every revision is checked
        against the state it applies to. The result, with the vocabulary
        graphs, is loaded into an in-memory Oxigraph store.

        Parameters
        ----------
        t : datetime
            The valid time; timezone-aware.
        profiles : Iterable[str] | None
            The profile keywords to rebuild; every profile of the layout,
            the unowned graph as ``UNOWNED`` included, when ``None``.

        Returns
        -------
        CIMRepository
            A read-only repository over the rebuilt graphs, with this
            repository's namespace settings and its layout restricted to
            `profiles`.

        Raises
        ------
        ValueError
            For a naive `t`.
        KeyError
            For a profile the layout does not have.
        BeforeGenesisError
            When `t` is before the first revision.
        HistoryDivergedError
            When the store was written outside LazyCIM.
        ImportError
            Without ``pyoxigraph``.
        """
        _aware(t, "t")
        backend_cls = _oxigraph_backend()
        from lazycim.repository import CIMRepository  # a cycle at import time

        layout = self._store.layout
        graphs = profile_graphs(layout)
        if profiles is None:
            wanted = list(graphs)
        else:
            # A keyword that shares its graph stands for the graph's profile.
            owners = {graph: keyword for keyword, graph in graphs.items()}
            wanted = []
            for profile in dict.fromkeys(profiles):
                if profile not in graphs and profile not in layout.model:
                    raise KeyError(
                        f"{profile} is not a profile of this layout; it has "
                        f"{', '.join(graphs)}"
                    )
                owner = (
                    owners[layout.model[profile]] if profile not in graphs else profile
                )
                if owner not in wanted:
                    wanted.append(owner)
        target = self.at(t)
        states, plans = self._replay(wanted, graphs, target.seq)

        quads: list[tuple] = [
            (s, p, o, graphs[profile])
            for profile, triples in states.items()
            for s, p, o in triples
        ]
        for graph in layout.schema_graphs:
            quads += [(s, p, o, graph) for s, p, o in self._store.graph_triples(graph)]
        backend = backend_cls("as_of", union=False)
        if quads:
            backend.apply([("add", quads)])
        logger.debug(
            "as_of {}: {} profile(s), {} triples, plans {}",
            t.isoformat(),
            len(wanted),
            len(quads),
            plans,
        )
        rebuilt = {graphs[p] for p in wanted}
        view_layout = GraphLayout(
            model={k: g for k, g in layout.model.items() if g in rebuilt},
            schema=layout.schema,
            unowned=layout.unowned if UNOWNED_PROFILE in wanted else None,
        )
        return CIMRepository(
            backend, **self._repo._view_options(), graphs=view_layout, read_only=True
        )

    def _replay(
        self, wanted: list[str], graphs: dict[str, str], target: int
    ) -> tuple[dict[str, set[Triple]], list[ReplayPlan]]:
        """Each wanted profile's triples at revision `target`, and the plans used.

        A reverse replay starts from the live graph, so the head is read
        again once the graph is read: when it moved, every profile is
        planned again on the new head. After :data:`_RETRIES` such moves,
        only forward replay is used, which reads nothing that changes.
        """
        store = self._store
        for attempt in range(_RETRIES + 1):
            head = store.read_head()
            assert head is not None  # at() found a revision
            states: dict[str, set[Triple]] = {}
            plans: list[ReplayPlan] = []
            for profile in wanted:
                plan = self._plan(
                    profile,
                    graphs[profile],
                    target,
                    head,
                    allow_reverse=attempt < _RETRIES,
                )
                plans.append(plan)
                if plan.source is None:
                    states[profile] = set()
                    continue
                state = store.graph_triples(plan.source)
                if plan.direction == "reverse":
                    if store.read_head() != head:
                        logger.debug("The history head moved during as_of; replanning")
                        break
                    steps = store.steps(profile, target, head.seq)[::-1]
                    states[profile] = reverse(state, steps, profile=profile)
                else:
                    steps = store.steps(profile, plan.start, target)
                    states[profile] = forward(state, steps, profile=profile)
            else:
                return states, plans
        raise AssertionError(
            "the last attempt replays forward only"
        )  # pragma: no cover

    def _plan(
        self,
        profile: str,
        graph: str,
        target: int,
        head: Head,
        *,
        allow_reverse: bool = True,
    ) -> ReplayPlan:
        """The cheapest replay that rebuilds `profile` at revision `target`.

        Forward from the latest full copy at or before `target`, unless
        undoing the revisions after `target` from the live graph touches
        fewer of them; a revision that stored a snapshot cannot be undone,
        so reverse replay never crosses one. `allow_reverse` off plans
        forward only. A profile with no copy at or before `target` joined
        the layout later: its plan starts from an empty graph.
        """
        store = self._store
        anchor = store.anchor(profile, target)
        if anchor is None:
            return ReplayPlan(profile, graph, "forward", None, target, target, 0)
        start, source = anchor
        forward = [
            seq
            for seq, kind in store.delta_seqs(profile, start, target)
            if kind == "diff"
        ]
        if not forward:
            return ReplayPlan(profile, graph, "forward", source, start, target, 0)
        later = store.delta_seqs(profile, target, head.seq, limit=len(forward) + 1)
        if (
            allow_reverse
            and len(later) < len(forward)
            and all(kind == "diff" for _, kind in later)
        ):
            return ReplayPlan(
                profile, graph, "reverse", graph, head.seq, target, len(later)
            )
        return ReplayPlan(
            profile, graph, "forward", source, start, target, len(forward)
        )


__all__ = ["History", "ReplayPlan"]
