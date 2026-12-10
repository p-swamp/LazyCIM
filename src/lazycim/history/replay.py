"""Replay revisions over a set of triples, checking each one first.

A replay is only trusted when every revision fits the state it is applied
to: forward, each removed triple is present and each added one absent; in
reverse, the mirror. A revision that does not fit means the store was
written outside LazyCIM, and the replay raises
:class:`~lazycim.history.HistoryDivergedError` instead of guessing.
"""

from __future__ import annotations

from collections.abc import Iterable
from collections.abc import Set as AbstractSet
from dataclasses import dataclass

from rdflib import URIRef
from rdflib.term import Node

from lazycim.history.errors import HistoryDivergedError

#: A subject, a predicate and an object, as rdflib terms.
Triple = tuple[URIRef, URIRef, Node]


@dataclass(frozen=True)
class Step:
    """What one revision did to one profile's graph.

    Attributes
    ----------
    seq : int
        The revision's position in the history.
    added, removed : frozenset[Triple]
        The triples it added and removed.
    """

    seq: int
    added: frozenset[Triple]
    removed: frozenset[Triple]


def _replay(
    state: AbstractSet[Triple],
    steps: Iterable[Step],
    *,
    profile: str,
    backwards: bool,
) -> set[Triple]:
    current = set(state)
    last: int | None = None
    for step in steps:
        if last is not None and (step.seq >= last if backwards else step.seq <= last):
            direction, order = (
                ("reverse", "descending") if backwards else ("forward", "ascending")
            )
            raise ValueError(
                f"{direction} replay needs {order} seq, got {step.seq} after {last}"
            )
        last = step.seq
        gone, come = (
            (step.added, step.removed) if backwards else (step.removed, step.added)
        )
        missing = gone - current
        unexpected = come & current
        if missing or unexpected:
            raise HistoryDivergedError(
                profile, step.seq, missing=len(missing), unexpected=len(unexpected)
            )
        current = (current - gone) | come
    return current


def forward(
    state: AbstractSet[Triple], steps: Iterable[Step], *, profile: str
) -> set[Triple]:
    """Apply the steps to `state`, in ascending seq; `state` is not changed.

    Raises
    ------
    HistoryDivergedError
        When a step removes a triple that is absent, or adds one that is
        already present.
    ValueError
        When the steps are not in ascending seq.
    """
    return _replay(state, steps, profile=profile, backwards=False)


def reverse(
    state: AbstractSet[Triple], steps: Iterable[Step], *, profile: str
) -> set[Triple]:
    """Undo the steps on `state`, in descending seq; `state` is not changed.

    Raises
    ------
    HistoryDivergedError
        When a step added a triple that is absent, or removed one that is
        present.
    ValueError
        When the steps are not in descending seq.
    """
    return _replay(state, steps, profile=profile, backwards=True)


__all__ = ["Step", "Triple", "forward", "reverse"]
