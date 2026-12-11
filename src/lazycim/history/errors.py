"""What can go wrong with a repository's history."""

from __future__ import annotations

from datetime import datetime

from lazycim.history.changeset import Quad

#: The most quads a :class:`DifferenceConflictError` message lists per set.
_SHOWN = 5


class HistoryError(RuntimeError):
    """Base class of every history error."""


class HistoryNotEnabledError(HistoryError):
    """History was needed on a repository made without ``history=``.

    For ``repo.history``, or for a commit to a store that keeps a history,
    which the commit would not record.
    """

    def __init__(self, reason: str = "History is not enabled") -> None:
        super().__init__(f"{reason}; pass history=True to CIMRepository")


class HistoryLayoutError(HistoryError):
    """History cannot run here: no graph layout, or a backend that cannot write it.

    Attributes
    ----------
    reason : str
        What is missing.
    """

    def __init__(self, reason: str) -> None:
        super().__init__(reason)
        self.reason = reason


class BackdatedChangeError(HistoryError):
    """A commit's valid time is before the head's; history is linear.

    Attributes
    ----------
    valid_time, head_valid_time : datetime
        The commit's valid time and the head's.
    """

    def __init__(self, valid_time: datetime, head_valid_time: datetime) -> None:
        super().__init__(
            f"valid_time {valid_time.isoformat()} is before the head's "
            f"{head_valid_time.isoformat()}; history is linear"
        )
        self.valid_time = valid_time
        self.head_valid_time = head_valid_time


class HistoryConflictError(HistoryError):
    """The history head moved: another writer committed first.

    Attributes
    ----------
    expected, observed : str | None
        The head the commit was built on, and the one the store holds;
        ``None`` for no head.
    """

    def __init__(self, expected: str | None, observed: str | None) -> None:
        super().__init__(
            f"The history head moved: expected {expected or 'no head'}, found "
            f"{observed or 'no head'}. Nothing was written; reload and commit again."
        )
        self.expected = expected
        self.observed = observed


class HistoryDivergedError(HistoryError):
    """A replay found the store other than the history says it was.

    Attributes
    ----------
    profile : str
        The profile being replayed.
    seq : int
        The revision whose guard failed.
    missing, unexpected : int
        How many triples it removes that were absent, and how many it adds
        that were already present.
    """

    def __init__(
        self, profile: str, seq: int, *, missing: int, unexpected: int
    ) -> None:
        super().__init__(
            f"Profile {profile} diverged at revision {seq}: {missing} removed "
            f"triple(s) absent, {unexpected} added triple(s) already present. "
            "The store was written outside LazyCIM."
        )
        self.profile = profile
        self.seq = seq
        self.missing = missing
        self.unexpected = unexpected


class BeforeGenesisError(HistoryError):
    """A time before the history begins.

    Attributes
    ----------
    t : datetime
        The time asked for.
    genesis : datetime | None
        When the history begins; ``None`` when nothing was committed yet.
    """

    def __init__(self, t: datetime, genesis: datetime | None) -> None:
        begins = genesis.isoformat() if genesis else "no revision yet"
        super().__init__(f"{t.isoformat()} is before the history begins ({begins})")
        self.t = t
        self.genesis = genesis


class ReadOnlyRepositoryError(HistoryError):
    """A write on a read-only repository, such as an ``as_of`` view.

    Attributes
    ----------
    action : str
        What was attempted, such as ``"commit"`` or ``"setting open"``.
    """

    def __init__(self, action: str) -> None:
        super().__init__(
            f"This repository is read-only (an as_of view); {action} is not allowed"
        )
        self.action = action


def _show(q: Quad) -> str:
    s, p, o, g = q
    obj = o.n3() if hasattr(o, "n3") else repr(o)
    return f"<{s}> <{p}> {obj} <{g}>"


class DifferenceConflictError(HistoryError):
    """A difference does not fit the store, so nothing of it was applied.

    Attributes
    ----------
    preconditions : frozenset[Quad]
        Preconditions the store does not hold.
    reverse : frozenset[Quad]
        Reverse differences (removals) that are not in the store.
    forward : frozenset[Quad]
        Forward differences (additions) already in the store.
    """

    def __init__(
        self,
        *,
        preconditions: frozenset[Quad] = frozenset(),
        reverse: frozenset[Quad] = frozenset(),
        forward: frozenset[Quad] = frozenset(),
    ) -> None:
        lines = []
        for quads, says in (
            (preconditions, "precondition(s) do not hold"),
            (reverse, "reverse difference(s) are not in the store"),
            (forward, "forward difference(s) are already in the store"),
        ):
            if not quads:
                continue
            shown = sorted(_show(q) for q in quads)
            more = "; …" if len(shown) > _SHOWN else ""
            lines.append(f"{len(quads)} {says}: {'; '.join(shown[:_SHOWN])}{more}")
        super().__init__("\n".join(lines))
        self.preconditions = preconditions
        self.reverse = reverse
        self.forward = forward


__all__ = [
    "BackdatedChangeError",
    "BeforeGenesisError",
    "DifferenceConflictError",
    "HistoryConflictError",
    "HistoryDivergedError",
    "HistoryError",
    "HistoryLayoutError",
    "HistoryNotEnabledError",
    "ReadOnlyRepositoryError",
]
