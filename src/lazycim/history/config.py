"""How a repository keeps its history: where the graphs go and what each profile stores."""

from __future__ import annotations

from collections.abc import Mapping
from dataclasses import dataclass, field
from typing import Literal

from lazycim.graphs import MODEL_PREFIX, SCHEMA_PREFIX

#: What a revision stores for a profile: its added and removed triples, or
#: its whole graph after the commit.
Policy = Literal["diff", "snapshot"]

#: The part of a revision a revision graph holds.
Part = Literal["added", "removed", "snapshot"]


@dataclass(frozen=True)
class KeepAll:
    """Keep every revision: the only retention policy for now."""


@dataclass(frozen=True)
class HistoryConfig:
    """Where a repository keeps its history, and what it stores per profile.

    Attributes
    ----------
    namespace : str
        The prefix of every graph and node the history writes. It must not
        start with ``cgmes:model:`` or ``cgmes:schema:``, which
        ``graphs="discover"`` would read as profiles.
    policy : Mapping[str, Policy]
        The policy of each profile keyword that does not use
        `default_policy`; ``{"SV": "snapshot"}`` by default.
    default_policy : Policy
        The policy of every other profile.
    checkpoint_every : int | None
        Every this many revisions, a full copy of each diff profile is also
        stored, so a replay never has to start from genesis; ``None`` never.
    retention : KeepAll
        Which revisions are kept; reserved, every one for now.

    Raises
    ------
    ValueError
        For an empty namespace, one under a discovery prefix, or a
        `checkpoint_every` below 1.
    """

    namespace: str = "urn:lazycim:history:"
    policy: Mapping[str, Policy] = field(default_factory=lambda: {"SV": "snapshot"})
    default_policy: Policy = "diff"
    checkpoint_every: int | None = 500
    retention: KeepAll = KeepAll()

    def __post_init__(self) -> None:
        if not self.namespace:
            raise ValueError("The history namespace is empty")
        for prefix in (MODEL_PREFIX, SCHEMA_PREFIX):
            if self.namespace.startswith(prefix):
                raise ValueError(
                    f"The history namespace {self.namespace} is under {prefix}, "
                    "so graphs='discover' would read history graphs as profiles"
                )
        if self.checkpoint_every is not None and self.checkpoint_every < 1:
            raise ValueError(
                "checkpoint_every must be at least 1 or None, got "
                f"{self.checkpoint_every}"
            )

    def policy_of(self, profile: str) -> Policy:
        """The policy of a profile keyword."""
        return self.policy.get(profile, self.default_policy)

    def meta_graph(self) -> str:
        """The graph of the head, the genesis and every revision's record.

        It is also the IRI of the one node the head and genesis hang from.
        """
        return f"{self.namespace}meta"

    def revision_graph(self, rev_id: str, profile: str, part: Part) -> str:
        """The graph that holds one part of a revision of one profile."""
        return f"{self.delta_node(rev_id, profile)}/{part}"

    def delta_node(self, rev_id: str, profile: str) -> str:
        """The node of the meta graph that describes a revision of one profile."""
        return f"{self.namespace}rev/{rev_id.removeprefix('urn:uuid:')}/{profile}"

    def owns(self, graph: str) -> bool:
        """Whether a graph is one the history writes."""
        return graph.startswith(self.namespace)


__all__ = ["HistoryConfig", "KeepAll", "Part", "Policy"]
