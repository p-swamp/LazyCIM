"""A repository's history: what ``repo.history`` returns."""

from __future__ import annotations

from typing import TYPE_CHECKING

from lazycim.history.config import HistoryConfig
from lazycim.history.store import HistoryStore

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository


class History:
    """The history of one repository's store.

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


__all__ = ["History"]
