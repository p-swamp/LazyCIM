"""What a commit did: object-level changes and the revision that carries them.

:func:`object_changes` reads a :class:`~lazycim.history.changeset.ChangeSet`
as creates, modifications and deletions of CIM objects, each identified by
its mRID and class, with its values encoded for JSON. A :class:`Revision`
holds both, and :meth:`Revision.to_json` is the message a hook publishes.
"""

from __future__ import annotations

import json
from collections import defaultdict
from collections.abc import Callable, Collection, Mapping
from dataclasses import dataclass
from datetime import UTC, datetime
from typing import Any, cast
from typing import Literal as TypingLiteral

from rdflib import BNode, Literal, URIRef

from lazycim._names import local_name
from lazycim._rdf import Term, decode
from lazycim.constants import RDF_TYPE
from lazycim.export import DEFAULT_PRECEDENCE
from lazycim.history.changeset import ChangeSet, ProfileDelta, Quad

#: A value as it appears in a change: a literal's Python value, ``{"ref": mrid}``,
#: ``{"enum": name}``, a list of those for several values, or ``None`` for none.
type JsonValue = bool | int | float | str | dict[str, str] | list[JsonValue] | None

#: What happened to an object.
ChangeKind = TypingLiteral["create", "modify", "delete"]

#: Resolves IRIs to ``(mrid, local class name)``; IRIs it cannot resolve are
#: left out of the result.
DescribeFn = Callable[[Collection[str]], Mapping[str, tuple[str, str]]]

#: The class of an object nothing describes.
UNKNOWN_CLASS = "Unknown"

_KIND_ORDER = {"create": 0, "modify": 1, "delete": 2}


@dataclass(frozen=True)
class ObjectChange:
    """One change to one CIM object.

    Attributes
    ----------
    kind : {"create", "modify", "delete"}
        What happened to the object.
    mrid : str
        The object's mRID.
    cim_class : str
        The local name of its class, such as ``"Breaker"``.
    profile : str
        The profile the change is in, such as ``"SSH"``.
    attribute : str | None
        For a modification, the local name of the predicate, such as
        ``"Switch.open"``.
    value, old : JsonValue
        For a modification, the new and the previous value.
    fields : Mapping[str, JsonValue] | None
        For a creation or a deletion, every value of the object by attribute.
    """

    kind: ChangeKind
    mrid: str
    cim_class: str
    profile: str
    attribute: str | None = None
    value: JsonValue = None
    old: JsonValue = None
    fields: Mapping[str, JsonValue] | None = None


def fallback_identity(iri: str) -> tuple[str, str]:
    """The identity an IRI gives when nothing else describes it.

    The mRID is the IRI without ``urn:uuid:``, then the part after its last
    ``#``, then without a leading ``_``. The class is ``"Unknown"``.
    """
    mrid = iri.removeprefix("urn:uuid:").rpartition("#")[2].removeprefix("_")
    return mrid, UNKNOWN_CLASS


def _one(
    obj: object,
    predicate: str,
    identities: Mapping[str, tuple[str, str]],
    range_of: Callable[[str], str | None],
    is_enumeration: Callable[[str], bool],
) -> JsonValue:
    if isinstance(obj, Literal):
        return cast(JsonValue, decode(Term.from_rdflib(obj), range_of(predicate)))
    if isinstance(obj, URIRef):
        if is_enumeration(predicate):
            return {"enum": local_name(obj)}
        iri = str(obj)
        return {"ref": identities.get(iri, fallback_identity(iri))[0]}
    return str(obj)


def encode_value(
    obj: object,
    predicate: str,
    *,
    identities: Mapping[str, tuple[str, str]],
    range_of: Callable[[str], str | None],
    is_enumeration: Callable[[str], bool],
) -> JsonValue:
    """Encode one RDF object, or a collection of them, for JSON.

    Parameters
    ----------
    obj : object
        An rdflib term, or a list, set or tuple of terms.
    predicate : str
        The predicate the values are of.
    identities : Mapping[str, tuple[str, str]]
        ``(mrid, class)`` by IRI, for references.
    range_of : Callable[[str], str | None]
        The declared range of a predicate, which decides how a plain literal
        is read.
    is_enumeration : Callable[[str], bool]
        Whether a predicate's IRI values are enumeration individuals.

    Returns
    -------
    JsonValue
        A literal's Python value, ``{"enum": local name}``, ``{"ref": mrid}``;
        for a collection, ``None`` when empty, the one value when single, else
        a list sorted by its JSON text.
    """
    if not isinstance(obj, list | set | frozenset | tuple):
        return _one(obj, predicate, identities, range_of, is_enumeration)
    values = [_one(o, predicate, identities, range_of, is_enumeration) for o in obj]
    if not values:
        return None
    if len(values) == 1:
        return values[0]
    return sorted(values, key=lambda v: json.dumps(v, sort_keys=True))


def _profile(profiles: Collection[str]) -> str:
    """The first of ``profiles`` in CGMES order, else the first sorted."""
    ranked = [p for p in DEFAULT_PRECEDENCE if p in profiles]
    return ranked[0] if ranked else min(profiles)


def object_changes(
    changeset: ChangeSet,
    describe: DescribeFn,
    *,
    range_of: Callable[[str], str | None] = lambda _p: None,
    is_enumeration: Callable[[str], bool] = lambda _p: False,
) -> tuple[ObjectChange, ...]:
    """Read a change set as changes to CIM objects.

    A subject whose ``rdf:type`` was added and none removed is one creation,
    and one whose type was removed and none added is one deletion; each
    carries every other value of the object as ``fields``. Every other
    ``(subject, predicate)`` is one modification, from its removed values
    (``old``) to its added ones (``value``).

    Parameters
    ----------
    changeset : ChangeSet
        The change to read.
    describe : DescribeFn
        Called once, with every subject and every referenced IRI.
    range_of, is_enumeration : Callable
        As for :func:`encode_value`.

    Returns
    -------
    tuple[ObjectChange, ...]
        Creations, then modifications, then deletions, each sorted by mRID
        and attribute.
    """
    profile_of: dict[Quad, str] = {}
    added: dict[str, list[Quad]] = defaultdict(list)
    removed: dict[str, list[Quad]] = defaultdict(list)
    for profile, delta in changeset.deltas.items():
        for side, quads in ((added, delta.added), (removed, delta.removed)):
            for q in quads:
                profile_of[q] = profile
                side[q[0]].append(q)

    subjects = sorted(set(added) | set(removed))
    iris = set(subjects)
    for q in profile_of:
        if isinstance(q[2], URIRef) and q[1] != RDF_TYPE and not is_enumeration(q[1]):
            iris.add(str(q[2]))
    identities = dict(describe(iris)) if iris else {}

    def identity(iri: str) -> tuple[str, str]:
        return identities.get(iri, fallback_identity(iri))

    def fields(quads: list[Quad]) -> dict[str, JsonValue]:
        by_predicate: dict[str, list[object]] = defaultdict(list)
        for q in quads:
            if q[1] != RDF_TYPE:
                by_predicate[q[1]].append(q[2])
        return {
            local_name(p): encode(objects, p)
            for p, objects in sorted(by_predicate.items())
        }

    def encode(objects: list[object], predicate: str) -> JsonValue:
        return encode_value(
            objects,
            predicate,
            identities=identities,
            range_of=range_of,
            is_enumeration=is_enumeration,
        )

    changes: list[ObjectChange] = []
    for subject in subjects:
        plus, minus = added.get(subject, []), removed.get(subject, [])
        typed_in = any(q[1] == RDF_TYPE for q in plus)
        typed_out = any(q[1] == RDF_TYPE for q in minus)
        mrid, cim_class = identity(subject)
        if typed_in != typed_out:
            own = plus if typed_in else minus
            changes.append(
                ObjectChange(
                    "create" if typed_in else "delete",
                    mrid,
                    cim_class,
                    _profile({profile_of[q] for q in own}),
                    fields=fields(own),
                )
            )
            continue
        groups: dict[str, tuple[list[Quad], list[Quad]]] = defaultdict(lambda: ([], []))
        for q in plus:
            groups[q[1]][0].append(q)
        for q in minus:
            groups[q[1]][1].append(q)
        for predicate, (new, old) in groups.items():
            changes.append(
                ObjectChange(
                    "modify",
                    mrid,
                    cim_class,
                    _profile({profile_of[q] for q in new + old}),
                    local_name(predicate),
                    encode([q[2] for q in new], predicate),
                    encode([q[2] for q in old], predicate),
                )
            )
    changes.sort(key=lambda c: (_KIND_ORDER[c.kind], c.mrid, c.attribute or ""))
    return tuple(changes)


_ESCAPES = {"\\": "\\\\", '"': '\\"', "\n": "\\n", "\r": "\\r", "\t": "\\t"}
_UNESCAPES = {"\\": "\\", '"': '"', "n": "\n", "r": "\r", "t": "\t"}


def _n3(term: object) -> str:
    """A term in N-Triples form, a literal always on one line."""
    if isinstance(term, URIRef):
        return f"<{term}>"
    if isinstance(term, BNode):
        return f"_:{term}"
    if isinstance(term, Literal):
        text = "".join(_ESCAPES.get(c, c) for c in str(term))
        if term.language:
            return f'"{text}"@{term.language}'
        if term.datatype is not None:
            return f'"{text}"^^<{term.datatype}>'
        return f'"{text}"'
    raise TypeError(f"not an RDF term: {term!r}")


def _from_n3(text: str) -> URIRef | Literal | BNode:
    """Read a term :func:`_n3` wrote, keeping a literal's spelling exactly."""
    if text.startswith("<") and text.endswith(">"):
        return URIRef(text[1:-1])
    if text.startswith("_:"):
        return BNode(text[2:])
    if not text.startswith('"'):
        raise ValueError(f"not an N-Triples term: {text!r}")
    chars: list[str] = []
    i = 1
    while text[i] != '"':
        if text[i] == "\\":
            i += 1
            chars.append(_UNESCAPES[text[i]])
        else:
            chars.append(text[i])
        i += 1
    rest = text[i + 1 :]
    lexical = "".join(chars)
    if rest.startswith("@"):
        return Literal(lexical, lang=rest[1:], normalize=False)
    if rest.startswith("^^<") and rest.endswith(">"):
        return Literal(lexical, datatype=URIRef(rest[3:-1]), normalize=False)
    if rest:
        raise ValueError(f"not an N-Triples term: {text!r}")
    return Literal(lexical, normalize=False)


def _time(moment: datetime) -> str:
    return moment.astimezone(UTC).isoformat().replace("+00:00", "Z")


def _change_json(change: ObjectChange) -> dict[str, Any]:
    data: dict[str, Any] = {
        "kind": change.kind,
        "mrid": change.mrid,
        "class": change.cim_class,
        "profile": change.profile,
    }
    if change.kind == "modify":
        data.update(attribute=change.attribute, value=change.value, old=change.old)
    else:
        data["fields"] = dict(change.fields or {})
    return data


def _change_from_json(data: Mapping[str, Any]) -> ObjectChange:
    if data["kind"] == "modify":
        return ObjectChange(
            "modify",
            data["mrid"],
            data["class"],
            data["profile"],
            data["attribute"],
            data["value"],
            data["old"],
        )
    return ObjectChange(
        data["kind"],
        data["mrid"],
        data["class"],
        data["profile"],
        fields=data["fields"],
    )


def _quads_json(quads: frozenset[Quad]) -> list[list[str]]:
    return sorted([s, p, _n3(o), g] for s, p, o, g in quads)


def _quads_from_json(rows: list[list[str]]) -> frozenset[Quad]:
    return frozenset((s, p, _from_n3(o), g) for s, p, o, g in rows)


@dataclass(frozen=True)
class Revision:
    """One commit: when it happened, what it did per object, and its exact triples.

    Attributes
    ----------
    id : str
        ``urn:uuid:<uuid4>``.
    seq : int
        Its position in the history, from 1; 0 for genesis; -1 without history.
    previous : str | None
        The id of the revision before it, if any.
    valid_time : datetime
        When the change is valid, in UTC.
    committed_at : datetime
        When it was committed, in UTC.
    source : str
        ``"commit"``, or ``"import:<model urn>"``.
    changes : tuple[ObjectChange, ...]
        What happened to each object, in the order of :func:`object_changes`.
    changeset : ChangeSet
        The triples added and removed, per profile.
    """

    id: str
    seq: int
    previous: str | None
    valid_time: datetime
    committed_at: datetime
    source: str
    changes: tuple[ObjectChange, ...]
    changeset: ChangeSet

    def to_json(self, *, triples: bool = False) -> dict[str, Any]:
        """The revision as JSON-ready data: the message a hook publishes.

        Parameters
        ----------
        triples : bool
            Also carry the change set, each object in N-Triples form, so that
            :meth:`from_json` gives back an equal revision.

        Returns
        -------
        dict[str, Any]
            ``rev``, ``seq``, ``prev``, ``valid_time``, ``committed_at``,
            ``source``, ``changes``, and ``triples`` when asked.
        """
        data: dict[str, Any] = {
            "rev": self.id,
            "seq": self.seq,
            "prev": self.previous,
            "valid_time": _time(self.valid_time),
            "committed_at": _time(self.committed_at),
            "source": self.source,
            "changes": [_change_json(change) for change in self.changes],
        }
        if triples:
            data["triples"] = {
                profile: {
                    "graph": delta.graph,
                    "added": _quads_json(delta.added),
                    "removed": _quads_json(delta.removed),
                }
                for profile, delta in self.changeset.deltas.items()
            }
        return data

    @classmethod
    def from_json(cls, data: Mapping[str, Any]) -> Revision:
        """Read what :meth:`to_json` wrote.

        Without ``triples`` the change set is empty.
        """
        return cls(
            id=data["rev"],
            seq=data["seq"],
            previous=data["prev"],
            valid_time=datetime.fromisoformat(data["valid_time"]),
            committed_at=datetime.fromisoformat(data["committed_at"]),
            source=data["source"],
            changes=tuple(_change_from_json(c) for c in data["changes"]),
            changeset=ChangeSet(
                {
                    profile: ProfileDelta(
                        profile,
                        delta["graph"],
                        _quads_from_json(delta["added"]),
                        _quads_from_json(delta["removed"]),
                    )
                    for profile, delta in data.get("triples", {}).items()
                }
            ),
        )


#: Writes a commit's runs and returns the revision as stored; the seam a
#: history store plugs into ``commit()``.
CommitWriter = Callable[[list[tuple[str, list[tuple]]], ChangeSet, Revision], Revision]


__all__ = [
    "UNKNOWN_CLASS",
    "ChangeKind",
    "CommitWriter",
    "DescribeFn",
    "JsonValue",
    "ObjectChange",
    "Revision",
    "encode_value",
    "fallback_identity",
    "object_changes",
]
