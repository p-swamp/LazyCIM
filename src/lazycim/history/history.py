"""A repository's history: what ``repo.history`` returns."""

from __future__ import annotations

from datetime import datetime
from typing import TYPE_CHECKING

from lazycim.history.config import HistoryConfig
from lazycim.history.errors import BeforeGenesisError
from lazycim.history.revision import Revision
from lazycim.history.store import HistoryStore

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository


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


__all__ = ["History"]
