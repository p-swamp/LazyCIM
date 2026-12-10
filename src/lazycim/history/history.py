"""A repository's history: what ``repo.history`` returns."""

from __future__ import annotations

from dataclasses import dataclass
from datetime import datetime
from typing import TYPE_CHECKING, Literal

from lazycim.history.config import HistoryConfig
from lazycim.history.errors import BeforeGenesisError
from lazycim.history.revision import Revision
from lazycim.history.store import Head, HistoryStore

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository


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
    source : str
        The graph to start from: the anchor's copy (forward) or the live
        graph (reverse).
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
    source: str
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

    def _plan(self, profile: str, graph: str, target: int, head: Head) -> ReplayPlan:
        """The cheapest replay that rebuilds `profile` at revision `target`.

        Forward from the latest full copy at or before `target`, unless
        undoing the revisions after `target` from the live graph touches
        fewer of them; a revision that stored a snapshot cannot be undone,
        so reverse replay never crosses one.
        """
        store = self._store
        start, source = store.anchor(profile, target)
        forward = [
            seq
            for seq, kind in store.delta_seqs(profile, start, target)
            if kind == "diff"
        ]
        if not forward:
            return ReplayPlan(profile, graph, "forward", source, start, target, 0)
        later = store.delta_seqs(profile, target, head.seq, limit=len(forward) + 1)
        if len(later) < len(forward) and all(kind == "diff" for _, kind in later):
            return ReplayPlan(
                profile, graph, "reverse", graph, head.seq, target, len(later)
            )
        return ReplayPlan(
            profile, graph, "forward", source, start, target, len(forward)
        )


__all__ = ["History", "ReplayPlan"]
