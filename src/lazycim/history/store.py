"""Every SPARQL text the history sends: the guarded commit request, and its reads.

A commit is one update request. Each of its operations carries the same
guard on the history head, and the head swap comes last, so the store applies
either every operation or none: data, snapshot copies, revision graphs, the
revision's record in the meta graph, then the new head.
"""

from __future__ import annotations

import json
from collections.abc import Callable, Collection, Iterable
from dataclasses import dataclass, replace
from datetime import UTC, datetime
from typing import Any, Final
from uuid import uuid4

from loguru import logger
from rdflib import Literal, URIRef

from lazycim._rdf import to_sparql
from lazycim.constants import RDF_TYPE
from lazycim.graphs import GraphLayout
from lazycim.history.changeset import UNOWNED_PROFILE, ChangeSet, Quad
from lazycim.history.config import HistoryConfig, Policy
from lazycim.history.errors import (
    BackdatedChangeError,
    HistoryConflictError,
    HistoryError,
)
from lazycim.history.replay import Step, Triple
from lazycim.history.revision import Revision
from lazycim.history.vocab import (
    ADDED,
    CHECKPOINT,
    COMMITTED_AT,
    COMPACTED,
    DELTA,
    GENESIS,
    HEAD,
    LZH,
    PAYLOAD,
    POLICY,
    PREVIOUS,
    PROFILE,
    PUBLISHED,
    REMOVED,
    REVISION,
    SEQ,
    SNAPSHOT,
    SOURCE,
    VALID_TIME,
)

#: Runs a SELECT on the store, past the layout's dataset clause.
QueryFn = Callable[..., list[dict[str, Any]]]

#: The most statements one operation writes, as the SPARQL backends chunk
#: theirs (``lazycim.backends._sparql``, which needs ``requests`` to import).
_UPDATE_CHUNK: Final = 1000

_XSD_DATETIME = "http://www.w3.org/2001/XMLSchema#dateTime"

#: The predicate of each key of a delta description; a policy is a literal,
#: every other value a graph IRI.
_DELTA_KEYS = {
    "policy": POLICY,
    "added": ADDED,
    "removed": REMOVED,
    "snapshot": SNAPSHOT,
    "checkpoint": CHECKPOINT,
}


@dataclass(frozen=True)
class Head:
    """The history's latest revision, as the meta graph names it.

    Attributes
    ----------
    id : str
        The revision's id.
    seq : int
        Its position in the history.
    valid_time : datetime
        Its valid time.
    """

    id: str
    seq: int
    valid_time: datetime


def profile_graphs(layout: GraphLayout) -> dict[str, str]:
    """The live graph of every profile the history versions.

    The layout's model graphs, and the unowned graph as profile ``UNOWNED``
    when the layout has one that is not also a model graph. A graph that
    several keywords name is one profile, under the keyword
    :func:`~lazycim.history.changeset.profile_of` gives it: the first in
    sorted order.
    """
    owner: dict[str, str] = {}
    for keyword, graph in sorted(layout.model.items()):
        owner.setdefault(graph, keyword)
    graphs = {k: g for k, g in layout.model.items() if owner[g] == k}
    unowned = layout.unowned
    if unowned is not None and unowned not in graphs.values():
        graphs[UNOWNED_PROFILE] = unowned
    return graphs


def xsd_datetime(moment: datetime) -> str:
    """A moment as an ``xsd:dateTime`` SPARQL literal, in UTC with a ``Z``.

    Raises
    ------
    ValueError
        For a naive datetime.
    """
    if moment.utcoffset() is None:
        raise ValueError("moment must be timezone-aware")
    text = moment.astimezone(UTC).isoformat().replace("+00:00", "Z")
    return f'"{text}"^^<{_XSD_DATETIME}>'


def _statement(subject: str, predicate: str, obj: object) -> str:
    return f"{to_sparql(URIRef(subject))} {to_sparql(URIRef(predicate))} {to_sparql(obj)} ."


def _statements(quads: Iterable[Quad]) -> list[str]:
    """Each quad's triple as SPARQL, sorted so a request is deterministic."""
    return sorted(_statement(s, p, o) for s, p, o, _g in quads)


def _chunks(statements: list[str]) -> list[list[str]]:
    return [
        statements[start : start + _UPDATE_CHUNK]
        for start in range(0, len(statements), _UPDATE_CHUNK)
    ]


def _ground(verb: str, graph: str, statements: list[str], guard: str) -> list[str]:
    """``INSERT`` or ``DELETE`` of fixed triples, one operation per chunk."""
    return [
        f"{verb} {{ GRAPH <{graph}> {{ {' '.join(chunk)} }} }} WHERE {{ {guard} }}"
        for chunk in _chunks(statements)
    ]


def _data(changeset: ChangeSet, guard: str) -> list[str]:
    """The data operations: per graph, removal chunk i paired with addition chunk i."""
    operations = []
    for delta in sorted(changeset.deltas.values(), key=lambda d: (d.graph, d.profile)):
        removals = _chunks(_statements(delta.removed))
        additions = _chunks(_statements(delta.added))
        for i in range(max(len(removals), len(additions))):
            parts = []
            if i < len(removals):
                parts.append(
                    f"DELETE {{ GRAPH <{delta.graph}> {{ {' '.join(removals[i])} }} }}"
                )
            if i < len(additions):
                parts.append(
                    f"INSERT {{ GRAPH <{delta.graph}> {{ {' '.join(additions[i])} }} }}"
                )
            operations.append(f"{' '.join(parts)} WHERE {{ {guard} }}")
    return operations


def _snapshot(live: str, target: str, guard: str) -> str:
    """Copy a live graph, as it is at this point of the request, into ``target``."""
    return (
        f"INSERT {{ GRAPH <{target}> {{ ?s ?p ?o }} }} "
        f"WHERE {{ {guard} GRAPH <{live}> {{ ?s ?p ?o }} }}"
    )


def _payload(revision: Revision) -> str:
    """The revision's JSON, without triples, as a SPARQL string literal."""
    text = json.dumps(revision.to_json(), ensure_ascii=False, separators=(",", ":"))
    return to_sparql(Literal(text))


class HistoryStore:
    """Builds and sends the history's SPARQL for one store and one layout.

    Parameters
    ----------
    config : HistoryConfig
        Where the history graphs go, and each profile's policy.
    layout : GraphLayout
        The data graphs being versioned.
    query : QueryFn
        Runs a SELECT past the layout's dataset clause, so that the meta
        graph is visible.
    update : Callable[[str], None]
        Sends one SPARQL update request.
    """

    def __init__(
        self,
        config: HistoryConfig,
        layout: GraphLayout,
        query: QueryFn,
        update: Callable[[str], None],
    ) -> None:
        self._config = config
        self._layout = layout
        self._query = query
        self._update = update

    @property
    def config(self) -> HistoryConfig:
        """Where the history graphs go, and each profile's policy."""
        return self._config

    @property
    def layout(self) -> GraphLayout:
        """The data graphs being versioned."""
        return self._layout

    def select(
        self, sparql: str, *, terms: bool | Collection[str] = False
    ) -> list[dict[str, Any]]:
        """Run a SELECT past the layout's dataset clause, so the meta graph is seen.

        Parameters
        ----------
        sparql : str
            The query; it names its graphs with ``GRAPH``.
        terms : bool | Collection[str]
            The columns to read as :class:`~lazycim._rdf.Term`, as for
            ``CIMRepository._query``; plain strings otherwise.
        """
        return self._query(sparql, terms=terms)

    def update(self, sparql: str) -> None:
        """Send one SPARQL update request as it is."""
        self._update(sparql)

    def _payload_rows(
        self, condition: str, *, order: str = "ASC", limit: int | None = None
    ) -> list[Revision]:
        """The revisions whose record matches `condition`, ordered by seq.

        ``?r``, ``?seq`` and ``?vt`` are bound in `condition`: the revision,
        its seq and its valid time. Each revision is read from its payload,
        so its change set is empty.
        """
        meta = self._config.meta_graph()
        rows = self.select(
            f"SELECT ?payload WHERE {{ GRAPH <{meta}> {{ ?r a <{REVISION}> ; "
            f"<{SEQ}> ?seq ; <{VALID_TIME}> ?vt ; <{PAYLOAD}> ?payload . "
            f"FILTER({condition}) }} }} ORDER BY {order}(?seq)"
            + (f" LIMIT {limit}" if limit is not None else "")
        )
        return [Revision.from_json(json.loads(row["payload"])) for row in rows]

    def head_revision(self) -> Revision | None:
        """The head revision, read from its payload; ``None`` before genesis."""
        meta = self._config.meta_graph()
        rows = self.select(
            f"SELECT ?payload WHERE {{ GRAPH <{meta}> {{ <{meta}> <{HEAD}> ?r . "
            f"?r <{PAYLOAD}> ?payload }} }}"
        )
        return Revision.from_json(json.loads(rows[0]["payload"])) if rows else None

    def revision_at(self, t: datetime) -> Revision | None:
        """The revision valid at `t`: the highest seq with a valid time ≤ `t`."""
        found = self._payload_rows(f"?vt <= {xsd_datetime(t)}", order="DESC", limit=1)
        return found[0] if found else None

    def revisions(
        self, since: datetime | None, until: datetime | None
    ) -> list[Revision]:
        """The revisions after genesis with a valid time in ``(since, until]``."""
        conditions = ["?seq >= 1"]
        if since is not None:
            conditions.append(f"?vt > {xsd_datetime(since)}")
        if until is not None:
            conditions.append(f"?vt <= {xsd_datetime(until)}")
        return self._payload_rows(" && ".join(conditions))

    def genesis_time(self) -> datetime | None:
        """The valid time of genesis; ``None`` before genesis."""
        meta = self._config.meta_graph()
        rows = self.select(
            f"SELECT ?vt WHERE {{ GRAPH <{meta}> {{ <{meta}> <{GENESIS}> ?g . "
            f"?g <{VALID_TIME}> ?vt }} }}"
        )
        return datetime.fromisoformat(rows[0]["vt"]) if rows else None

    def _profile_deltas(self, profile: str, after: int, upto: int) -> str:
        """``?r``, ``?seq`` and ``?d``: each delta of `profile` in ``(after, upto]``."""
        return (
            f"?r <{SEQ}> ?seq ; <{DELTA}> ?d . "
            f"?d <{PROFILE}> {to_sparql(Literal(profile))} . "
            f"FILTER(?seq > {after} && ?seq <= {upto})"
        )

    def anchor(self, profile: str, upto: int) -> tuple[int, str] | None:
        """The latest full copy of `profile` at or before revision `upto`.

        A snapshot (genesis, or a snapshot-policy revision) or a checkpoint,
        of a revision that is not compacted.

        Returns
        -------
        tuple[int, str] | None
            The revision's seq and the copy's graph; ``None`` when there is
            none, because the profile joined the layout after `upto`.
        """
        meta = self._config.meta_graph()
        rows = self.select(
            f"SELECT ?seq ?graph WHERE {{ GRAPH <{meta}> {{ "
            f"?r <{SEQ}> ?seq ; <{DELTA}> ?d . "
            f"?d <{PROFILE}> {to_sparql(Literal(profile))} . "
            f"{{ ?d <{SNAPSHOT}> ?graph }} UNION {{ ?d <{CHECKPOINT}> ?graph }} "
            f"FILTER(?seq <= {upto}) "
            f"FILTER NOT EXISTS {{ ?r <{COMPACTED}> true }} }} }} "
            "ORDER BY DESC(?seq) LIMIT 1"
        )
        if not rows:
            return None
        return int(rows[0]["seq"]), rows[0]["graph"]

    def recorded_profiles(self) -> set[str]:
        """The profiles the history holds at least one full copy of."""
        meta = self._config.meta_graph()
        rows = self.select(
            f"SELECT DISTINCT ?profile WHERE {{ GRAPH <{meta}> {{ "
            f"?d <{PROFILE}> ?profile . "
            f"{{ ?d <{SNAPSHOT}> ?graph }} UNION {{ ?d <{CHECKPOINT}> ?graph }} }} }}"
        )
        return {row["profile"] for row in rows}

    def delta_seqs(
        self, profile: str, after: int, upto: int, limit: int | None = None
    ) -> list[tuple[int, Policy]]:
        """The revisions in ``(after, upto]`` that changed `profile`, by seq.

        Each with what it stored: ``"diff"`` for added and removed graphs,
        ``"snapshot"`` for a full copy. A checkpoint alone is no change.
        """
        meta = self._config.meta_graph()
        rows = self.select(
            f"SELECT ?seq ?kind WHERE {{ GRAPH <{meta}> {{ "
            f"{self._profile_deltas(profile, after, upto)} "
            f'{{ ?d <{ADDED}> ?x BIND("diff" AS ?kind) }} UNION '
            f'{{ ?d <{SNAPSHOT}> ?x BIND("snapshot" AS ?kind) }} }} }} '
            "ORDER BY ?seq" + (f" LIMIT {limit}" if limit is not None else "")
        )
        return [
            (int(row["seq"]), "snapshot" if row["kind"] == "snapshot" else "diff")
            for row in rows
        ]

    def steps(self, profile: str, after: int, upto: int) -> list[Step]:
        """What each diff revision in ``(after, upto]`` did to `profile`, by seq.

        A revision whose added and removed graphs are both empty is an empty
        step, so that a replay sees every revision.
        """
        meta = self._config.meta_graph()
        rows = self.select(
            f"SELECT ?seq ?part ?s ?p ?o WHERE {{ GRAPH <{meta}> {{ "
            f"{self._profile_deltas(profile, after, upto)} "
            f'{{ ?d <{ADDED}> ?g BIND("added" AS ?part) }} UNION '
            f'{{ ?d <{REMOVED}> ?g BIND("removed" AS ?part) }} }} '
            "GRAPH ?g { ?s ?p ?o } }",
            terms=("o",),
        )
        parts: dict[int, tuple[set[Triple], set[Triple]]] = {
            seq: (set(), set())
            for seq, kind in self.delta_seqs(profile, after, upto)
            if kind == "diff"
        }
        for row in rows:
            added, removed = parts.setdefault(int(row["seq"]), (set(), set()))
            triple = (URIRef(row["s"]), URIRef(row["p"]), row["o"].to_rdflib())
            (added if row["part"] == "added" else removed).add(triple)
        return [
            Step(seq, frozenset(added), frozenset(removed))
            for seq, (added, removed) in sorted(parts.items())
        ]

    def revision_deltas(self, rev_id: str) -> tuple[int, dict[str, dict[str, str]]]:
        """A revision's seq, and what it stored for each profile.

        Returns
        -------
        tuple[int, dict[str, dict[str, str]]]
            The seq, and per profile its ``policy`` and the graphs of its
            ``added``, ``removed``, ``snapshot`` and ``checkpoint`` parts.

        Raises
        ------
        KeyError
            For an id the history does not have.
        """
        meta = self._config.meta_graph()
        rows = self.select(
            f"SELECT ?seq ?profile ?key ?value WHERE {{ GRAPH <{meta}> {{ "
            f"<{rev_id}> <{SEQ}> ?seq . OPTIONAL {{ <{rev_id}> <{DELTA}> ?d . "
            f"?d <{PROFILE}> ?profile ; ?key ?value . "
            f"FILTER(?key != <{PROFILE}>) }} }} }}"
        )
        if not rows:
            raise KeyError(rev_id)
        deltas: dict[str, dict[str, str]] = {}
        for row in rows:
            if row.get("profile"):
                local = row["key"].removeprefix(LZH)
                deltas.setdefault(row["profile"], {})[local] = row["value"]
        return int(rows[0]["seq"]), deltas

    def graph_triples(self, graph: str) -> set[Triple]:
        """Every triple of one graph, as rdflib terms."""
        rows = self.select(
            f"SELECT ?s ?p ?o WHERE {{ GRAPH <{graph}> {{ ?s ?p ?o }} }}",
            terms=("o",),
        )
        return {(URIRef(r["s"]), URIRef(r["p"]), r["o"].to_rdflib()) for r in rows}

    def read_head(self) -> Head | None:
        """The head's id, seq and valid time, in one query; ``None`` before genesis.

        Raises
        ------
        HistoryError
            When the meta graph names more than one head.
        """
        meta = self._config.meta_graph()
        rows = self.select(
            f"SELECT ?h ?seq ?vt WHERE {{ GRAPH <{meta}> {{ <{meta}> <{HEAD}> ?h . "
            f"?h <{SEQ}> ?seq ; <{VALID_TIME}> ?vt }} }}"
        )
        if not rows:
            return None
        if len(rows) > 1:
            raise HistoryError(
                f"The history has {len(rows)} heads; the meta graph is corrupt"
            )
        (row,) = rows
        return Head(row["h"], int(row["seq"]), datetime.fromisoformat(row["vt"]))

    def commit(
        self, changeset: ChangeSet, revision: Revision, expected_head: str | None
    ) -> Revision:
        """Write one commit, and genesis before it on a store with no history yet.

        A profile of the layout the history holds no copy of yet is copied
        first, as a checkpoint of the head (:meth:`join_request`).

        Parameters
        ----------
        changeset : ChangeSet
            The exact change, as it is written.
        revision : Revision
            The draft; its ``seq`` and ``previous`` are set from the head.
        expected_head : str | None
            The head the change was computed on; ``None`` for none.

        Returns
        -------
        Revision
            The revision as stored.

        Raises
        ------
        BackdatedChangeError
            When the revision's valid time is before the head's; nothing is sent.
        HistoryConflictError
            When the head is not `expected_head`, so nothing is sent; or when
            the head read back after the request is not the new revision,
            because another writer committed first and every guard failed.
        """
        head = self.read_head()
        if head is not None and revision.valid_time < head.valid_time:
            raise BackdatedChangeError(revision.valid_time, head.valid_time)
        current = head.id if head else None
        if current != expected_head:
            raise HistoryConflictError(expected_head, current)
        operations = []
        if head is None:
            genesis = Revision(
                id=f"urn:uuid:{uuid4()}",
                seq=0,
                previous=None,
                valid_time=revision.valid_time,
                committed_at=revision.committed_at,
                source="genesis",
                changes=(),
                changeset=ChangeSet(deltas={}),
            )
            operations += self.genesis_request(genesis)
            revision = replace(revision, seq=1, previous=genesis.id)
        else:
            joining = profile_graphs(self._layout).keys() - self.recorded_profiles()
            operations += self.join_request(head.id, sorted(joining))
            revision = replace(revision, seq=head.seq + 1, previous=head.id)
        operations += self.commit_request(changeset, revision, current)
        self._update(" ;\n".join(operations))
        observed = self.read_head()
        if observed is None or observed.id != revision.id:
            # Another writer moved the head first: every guard failed.
            raise HistoryConflictError(current, observed.id if observed else None)
        logger.debug("History revision {} (seq {}) recorded", revision.id, revision.seq)
        return revision

    def guard(self, expected_head: str | None) -> str:
        """The pattern every operation of a commit request carries.

        It matches once when the head is `expected_head`, or, for ``None``,
        when there is no head at all; otherwise it matches nothing, so that
        the operation does nothing.
        """
        meta = self._config.meta_graph()
        if expected_head is None:
            return f"FILTER NOT EXISTS {{ GRAPH <{meta}> {{ <{meta}> <{HEAD}> ?anyHead }} }}"
        return f"GRAPH <{meta}> {{ <{meta}> <{HEAD}> <{expected_head}> }}"

    def _record(
        self, revision: Revision, deltas: dict[str, dict[str, str]], *, published: bool
    ) -> list[str]:
        """The triples of a revision's record in the meta graph, as SPARQL."""
        rev = f"<{revision.id}>"
        lines = [
            f"{rev} <{RDF_TYPE}> <{REVISION}> .",
            f"{rev} <{SEQ}> {revision.seq} .",
            f"{rev} <{VALID_TIME}> {xsd_datetime(revision.valid_time)} .",
            f"{rev} <{COMMITTED_AT}> {xsd_datetime(revision.committed_at)} .",
            f"{rev} <{SOURCE}> {to_sparql(Literal(revision.source))} .",
            f"{rev} <{PUBLISHED}> {'true' if published else 'false'} .",
            f"{rev} <{COMPACTED}> false .",
            f"{rev} <{PAYLOAD}> {_payload(revision)} .",
        ]
        if revision.previous is not None:
            lines.append(f"{rev} <{PREVIOUS}> <{revision.previous}> .")
        for profile, description in sorted(deltas.items()):
            lines += self._delta_lines(revision.id, profile, description)
        return lines

    def _delta_lines(
        self, rev_id: str, profile: str, description: dict[str, str]
    ) -> list[str]:
        """The triples of what a revision stored for one profile, as SPARQL."""
        node = f"<{self._config.delta_node(rev_id, profile)}>"
        lines = [
            f"<{rev_id}> <{DELTA}> {node} .",
            f"{node} <{PROFILE}> {to_sparql(Literal(profile))} .",
        ]
        for key, value in sorted(description.items()):
            obj = to_sparql(Literal(value)) if key == "policy" else f"<{value}>"
            lines.append(f"{node} <{_DELTA_KEYS[key]}> {obj} .")
        return lines

    def _meta_insert(self, lines: list[str], guard: str) -> str:
        meta = self._config.meta_graph()
        return (
            f"INSERT {{ GRAPH <{meta}> {{ {' '.join(lines)} }} }} WHERE {{ {guard} }}"
        )

    def genesis_request(self, genesis: Revision) -> list[str]:
        """The operations that start a history: a snapshot of every profile.

        They are guarded on there being no head, and go before the first
        commit's operations in the same request.
        """
        guard = self.guard(None)
        operations = []
        deltas = {}
        for profile, live in profile_graphs(self._layout).items():
            target = self._config.revision_graph(genesis.id, profile, "snapshot")
            operations.append(_snapshot(live, target, guard))
            deltas[profile] = {
                "policy": self._config.policy_of(profile),
                "snapshot": target,
            }
        meta = self._config.meta_graph()
        lines = [f"<{meta}> <{GENESIS}> <{genesis.id}> ."]
        lines += self._record(genesis, deltas, published=True)
        operations.append(self._meta_insert(lines, guard))
        return operations

    def join_request(self, head: str, profiles: list[str]) -> list[str]:
        """The operations that start recording profiles that joined the layout.

        A profile added after genesis has no full copy to replay from. Each
        one's live graph is copied as a checkpoint of the head revision: the
        operations go first in the commit's request, before its data, so the
        copy is what the graph held at the head. They carry the same guard.
        """
        if not profiles:
            return []
        guard = self.guard(head)
        live = profile_graphs(self._layout)
        operations = []
        lines = []
        for profile in profiles:
            target = self._config.revision_graph(head, profile, "snapshot")
            operations.append(_snapshot(live[profile], target, guard))
            lines += self._delta_lines(
                head,
                profile,
                {"policy": self._config.policy_of(profile), "checkpoint": target},
            )
        operations.append(self._meta_insert(lines, guard))
        return operations

    def commit_request(
        self, changeset: ChangeSet, revision: Revision, expected_head: str | None
    ) -> list[str]:
        """The operations of one commit, each guarded on `expected_head`.

        In order: the data, a copy of each snapshot-policy profile it
        touches (after the data), on every ``checkpoint_every``-th revision a
        copy of every diff-policy profile, the added and removed graphs of
        each diff-policy profile, the revision's record, and the head swap.
        """
        guard = self.guard(expected_head)
        live = profile_graphs(self._layout)
        operations = _data(changeset, guard)
        deltas: dict[str, dict[str, str]] = {}
        diffs = []
        for profile in changeset.profiles():
            if self._config.policy_of(profile) == "snapshot":
                target = self._config.revision_graph(revision.id, profile, "snapshot")
                operations.append(_snapshot(live[profile], target, guard))
                deltas[profile] = {"policy": "snapshot", "snapshot": target}
            else:
                diffs.append(profile)
                deltas[profile] = {
                    "policy": "diff",
                    "added": self._config.revision_graph(revision.id, profile, "added"),
                    "removed": self._config.revision_graph(
                        revision.id, profile, "removed"
                    ),
                }
        every = self._config.checkpoint_every
        if every is not None and revision.seq % every == 0:
            # Every diff profile, touched or not, so a replay of any of them
            # can start here.
            for profile, graph in live.items():
                if self._config.policy_of(profile) == "diff":
                    target = self._config.revision_graph(
                        revision.id, profile, "snapshot"
                    )
                    operations.append(_snapshot(graph, target, guard))
                    deltas.setdefault(profile, {"policy": "diff"})["checkpoint"] = (
                        target
                    )
        for profile in diffs:
            delta = changeset.deltas[profile]
            for part, quads in (("added", delta.added), ("removed", delta.removed)):
                operations += _ground(
                    "INSERT", deltas[profile][part], _statements(quads), guard
                )
        operations.append(
            self._meta_insert(self._record(revision, deltas, published=False), guard)
        )
        operations.append(self._head_swap(revision.id, expected_head, guard))
        return operations

    def _head_swap(self, new: str, expected: str | None, guard: str) -> str:
        meta = self._config.meta_graph()
        insert = f"INSERT {{ GRAPH <{meta}> {{ <{meta}> <{HEAD}> <{new}> }} }}"
        if expected is None:
            return f"{insert} WHERE {{ {guard} }}"
        return (
            f"DELETE {{ GRAPH <{meta}> {{ <{meta}> <{HEAD}> <{expected}> }} }} "
            f"{insert} WHERE {{ {guard} }}"
        )


__all__ = ["Head", "HistoryStore", "QueryFn", "profile_graphs", "xsd_datetime"]
