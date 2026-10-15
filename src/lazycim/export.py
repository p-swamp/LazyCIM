"""Write a merged CIM graph back out as the CGMES files it was loaded from.

A CGMES exchange is several files -- EQ, SSH, TP, SV, ... -- that describe the
same objects, and a repository merges them into one graph. Writing back means
undoing that merge: every statement has to land in the file it came from, and a
statement that is new has to be sent to the file whose profile declares it.

The module is pure rdflib. Which file a statement came from is recorded by the
backend at load time as a :class:`SourceFile`; everything here works on those
records and on graphs, so it can be tested without any file format involved.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import hashlib
import re
import uuid
from collections import defaultdict
from collections.abc import Mapping
from dataclasses import dataclass, field
from datetime import UTC, datetime
from pathlib import Path
from typing import TYPE_CHECKING, Literal

from loguru import logger
from rdflib import Graph, URIRef
from rdflib import Literal as RdfLiteral
from rdflib.term import Node

from lazycim._header import CIM as CIM_HEADER
from lazycim._header import W3C as W3C_HEADER
from lazycim._header import HeaderVocabulary, find_header
from lazycim.cimxml_text import Unpatchable, patch, scan, verify
from lazycim.constants import (
    CIMS_STEREOTYPE,
    DCAT_KEYWORD,
    DCTERMS_REFERENCES,
    OWL_ONTOLOGY,
    OWL_PRIOR_VERSION,
    OWL_VERSION_IRI,
    PROF_HAS_ARTIFACT,
    PROF_HAS_RESOURCE,
    PROF_HAS_ROLE,
    PROF_PROFILE,
    PROF_ROLE_VOCABULARY,
    RDF_PROPERTY,
    RDF_TYPE,
    RDFS_CLASS,
    RDFS_DOMAIN,
    RDFS_SUBCLASS_OF,
    UML_CONCRETE,
)
from lazycim.sparql import values_block

if TYPE_CHECKING:
    from collections.abc import Callable, Iterable, Sequence

    from lazycim.repository import CIMRepository

__all__ = [
    "DEFAULT_PRECEDENCE",
    "ExportReport",
    "FileReport",
    "PendingChangesError",
    "ProfileIndex",
    "Qualifier",
    "RouteHook",
    "SourceChangedError",
    "SourceFile",
    "UnroutableTriplesError",
    "export_files",
    "plan_export",
    "plan_headers",
    "vocabulary_source",
]

#: How a CIM/XML file writes identifiers: ``_x``/``#_x``, or ``urn:uuid:x``.
type Qualifier = Literal["underscore", "urn"]

type Triple = tuple[Node, Node, Node]

#: ``route(triple, candidates)``: where to put a statement the rules cannot
#: place -- a loaded instance file's path (or source), or ``None`` to drop it.
type RouteHook = Callable[
    [Triple, tuple[SourceFile, ...]], str | Path | SourceFile | None
]

#: Which profile wins when a new statement could go in several files. Equipment
#: first, because that is where CGMES establishes what an object is; the other
#: profiles only add to it.
DEFAULT_PRECEDENCE: tuple[str, ...] = ("EQ", "TP", "SSH", "SV", "GL", "OP")


class PendingChangesError(RuntimeError):
    """Export was asked for while edits are tracked but not committed."""


class SourceChangedError(RuntimeError):
    """A source file on disk is no longer the one the graph was loaded from."""


@dataclass(frozen=True)
class FileReport:
    """What export did to one file.

    Parameters
    ----------
    source : Path
        The file the graph was loaded from.
    target : Path
        Where it was written.
    added : Graph
        Statements the written file has that the source did not.
    removed : Graph
        Statements the source had that the written file does not.
    rewritten : bool
        Whether the whole file was re-serialised rather than patched in place.
    """

    source: Path
    target: Path
    added: Graph
    removed: Graph
    rewritten: bool

    @property
    def changed(self) -> bool:
        """Whether the file's statements differ from the source's."""
        return bool(len(self.added) or len(self.removed))


@dataclass(frozen=True)
class ExportReport:
    """What export wrote, one :class:`FileReport` per source file path."""

    files: dict[Path, FileReport]

    @property
    def changed(self) -> list[FileReport]:
        """The files whose statements differ from their source."""
        return [report for report in self.files.values() if report.changed]


class UnroutableTriplesError(ValueError):
    """Statements that fit no file, or several equally, and no hook to decide.

    Attributes
    ----------
    unrouted : list[tuple[Triple, tuple[SourceFile, ...]]]
        Each statement with the files it tied between; empty when none fits.
    """

    def __init__(self, unrouted: list[tuple[Triple, tuple[SourceFile, ...]]]) -> None:
        self.unrouted = unrouted
        lines = [
            (
                f"{len(unrouted)} statements could not be placed in any file. "
                "Pass route=... to decide, or load the profile files they belong to:"
            )
        ]
        for (subject, predicate, obj), candidates in unrouted:
            tied = ", ".join(source.path.name for source in candidates) or "none"
            lines.append(f"  {subject} {predicate} {obj!r} (candidates: {tied})")
        super().__init__("\n".join(lines))


@dataclass(frozen=True, eq=False)
class SourceFile:
    """One file a backend loaded, as it was when loaded.

    Compared by identity, so a source can key a dict even though it holds
    graphs: two loads of the same path are two different sources.

    Parameters
    ----------
    path : Path
        Where the file was read from.
    kind : {"instance", "vocabulary"}
        Model data, which export writes back, or an RDFS vocabulary, which only
        says which profile declares what.
    triples : Graph
        The file's own statements, without its model header.
    header_subject : URIRef | None
        The model's identity -- the ``md:FullModel`` subject -- if it has one.
    header : Graph
        The model header statements, kept apart because the header describes
        the file rather than the grid.
    profiles : frozenset[str]
        The profile IRIs the file conforms to: its ``md:Model.profile`` values
        for an instance file, its ``owl:versionIRI`` for a vocabulary. This is
        what ties data to the vocabulary that declares it.
    keyword : str | None
        A vocabulary's short profile name (``dcat:keyword``), such as ``"EQ"``.
    profile_vocabularies : Mapping[str, frozenset[str]]
        For a W3C DX-PROF descriptor: each IRI that names one of its profiles
        -- the profile, its ``owl:versionIRI``, its ``owl:priorVersion`` --
        with the vocabularies the profile is made of, each given both as its
        resource IRI and as its artifact's file name. Empty for anything else.
    qualifier : {"underscore", "urn"}
        How the file wrote identifiers: ``_x``/``#_x`` or ``urn:uuid:x``. The
        parser normalises both to ``urn:uuid:x``, so this is the only record of
        which form to write back.
    sha256 : str
        Hex digest of the bytes read, so an export can tell whether the file on
        disk is still the one the graph was loaded from.
    on_disk : bool
        Whether the source is a file that was read. ``False`` for one made from
        statements a store holds (see
        :func:`lazycim.backends._store_export.export_view`): there is no text
        to patch and nothing on disk to have changed, so it is written whole.
    """

    path: Path
    kind: Literal["instance", "vocabulary"]
    triples: Graph
    header_subject: URIRef | None = None
    header: Graph = field(default_factory=Graph)
    profiles: frozenset[str] = frozenset()
    keyword: str | None = None
    profile_vocabularies: Mapping[str, frozenset[str]] = field(default_factory=dict)
    qualifier: Qualifier = "underscore"
    sha256: str = ""
    on_disk: bool = True


def vocabulary_source(path: str | Path) -> SourceFile:
    """Read one RDFS vocabulary file, named by its ``owl:Ontology`` node.

    A CGMES vocabulary states its short name (``dcat:keyword``) and the
    versioned IRI instance headers conform to (``owl:versionIRI``). A file
    without them is still recorded; it simply cannot claim any data.

    A W3C DX-PROF descriptor is read the same way, and records which
    vocabulary each of its profiles is made of (``prof:hasResource`` with
    ``prof:hasRole role:vocabulary``).

    Parameters
    ----------
    path : str | Path
        An RDF/XML vocabulary, such as an ENTSO-E ``*-AP-Voc-RDFS2020.rdf``.

    Returns
    -------
    SourceFile
        A ``"vocabulary"`` source holding every statement in the file.
    """
    path = Path(path)
    data = path.read_bytes()
    graph = Graph().parse(data=data, format="xml", publicID=path.resolve().as_uri())

    return vocabulary_source_of(graph, path, sha256=hashlib.sha256(data).hexdigest())


def vocabulary_source_of(graph: Graph, path: Path, *, sha256: str = "") -> SourceFile:
    """A vocabulary source over statements already in hand.

    What :func:`vocabulary_source` makes of a parsed file, for a vocabulary that
    came from somewhere else -- a named graph of a store -- and has no bytes to
    hash. ``path`` names it; it is never read when ``sha256`` is empty.
    """
    keyword = None
    profiles: set[str] = set()
    for ontology in graph.subjects(URIRef(RDF_TYPE), URIRef(OWL_ONTOLOGY)):
        keyword = keyword or graph.value(ontology, URIRef(DCAT_KEYWORD))
        profiles.update(
            str(iri) for iri in graph.objects(ontology, URIRef(OWL_VERSION_IRI))
        )

    return SourceFile(
        path=path,
        kind="vocabulary",
        triples=graph,
        profiles=frozenset(profiles),
        keyword=None if keyword is None else str(keyword),
        profile_vocabularies=_profile_vocabularies(graph),
        sha256=sha256,
    )


def _profile_vocabularies(graph: Graph) -> dict[str, frozenset[str]]:
    """Each name of each ``prof:Profile`` in ``graph``, with its vocabularies."""
    rdf_type = URIRef(RDF_TYPE)
    vocabulary_role = URIRef(PROF_ROLE_VOCABULARY)
    found: dict[str, frozenset[str]] = {}
    for profile in graph.subjects(rdf_type, URIRef(PROF_PROFILE)):
        vocabularies: set[str] = set()
        for resource in graph.objects(profile, URIRef(PROF_HAS_RESOURCE)):
            if (resource, URIRef(PROF_HAS_ROLE), vocabulary_role) not in graph:
                continue
            vocabularies.add(str(resource))
            for artifact in graph.objects(resource, URIRef(PROF_HAS_ARTIFACT)):
                vocabularies.add(_file_name(str(artifact)))
        if not vocabularies:
            continue
        names = {profile}
        names.update(graph.objects(profile, URIRef(OWL_VERSION_IRI)))
        names.update(graph.objects(profile, URIRef(OWL_PRIOR_VERSION)))
        for name in names:
            found[str(name)] = found.get(str(name), frozenset()) | vocabularies
    return found


def _file_name(reference: str) -> str:
    """The last path segment of an artifact reference, relative or absolute."""
    return reference.rstrip("/").rsplit("/", 1)[-1]


class ProfileIndex:
    """Which profiles declare each predicate and class.

    Built from vocabulary sources, each read on its own: once vocabularies are
    merged, a shared class such as ``Terminal`` is declared by all of them and
    nothing records which document said what.

    Parameters
    ----------
    predicates : dict[URIRef, frozenset[str]]
        Profile IRIs declaring each property.
    classes : dict[URIRef, frozenset[str]]
        Profile IRIs declaring each class.
    keywords : dict[str, str]
        Short name of each profile IRI, such as ``"EQ"``.
    parents : dict[URIRef, frozenset[URIRef]]
        Direct superclasses of each class, across every vocabulary.
    concrete : dict[str, frozenset[URIRef]]
        Classes each profile stereotypes concrete. A profile absent here states
        no stereotypes, and every class it declares counts as instantiable.
    aliases : dict[str, frozenset[str]]
        The vocabulary profile IRIs each application profile IRI names, from
        the DX-PROF descriptors loaded.
    vocabularies : frozenset[str]
        Every vocabulary profile IRI, so that one can be named directly.
    """

    def __init__(
        self,
        predicates: dict[URIRef, frozenset[str]],
        classes: dict[URIRef, frozenset[str]],
        keywords: dict[str, str],
        parents: dict[URIRef, frozenset[URIRef]] | None = None,
        concrete: dict[str, frozenset[URIRef]] | None = None,
        aliases: dict[str, frozenset[str]] | None = None,
        vocabularies: frozenset[str] | None = None,
    ) -> None:
        self._predicates = predicates
        self._classes = classes
        self._keywords = keywords
        self._parents = parents or {}
        self._concrete = concrete or {}
        self._aliases = aliases or {}
        self._vocabularies = (
            frozenset(keywords) if vocabularies is None else vocabularies
        )
        self._resolved: dict[frozenset[str], frozenset[str]] = {}

    @classmethod
    def from_sources(cls, sources: Iterable[SourceFile]) -> ProfileIndex:
        """Index every vocabulary among ``sources``; instance files are ignored.

        A property is what a vocabulary types ``rdf:Property`` or gives an
        ``rdfs:domain``; a class is what it types ``rdfs:Class``.
        """
        predicates: dict[URIRef, set[str]] = defaultdict(set)
        classes: dict[URIRef, set[str]] = defaultdict(set)
        keywords: dict[str, str] = {}
        parents: dict[URIRef, set[URIRef]] = defaultdict(set)
        concrete: dict[str, set[URIRef]] = defaultdict(set)
        by_name: dict[str, set[str]] = defaultdict(set)
        descriptors: list[Mapping[str, frozenset[str]]] = []
        vocabularies: set[str] = set()

        rdf_type = URIRef(RDF_TYPE)
        for source in sources:
            if source.kind != "vocabulary":
                continue
            if source.profile_vocabularies:
                descriptors.append(source.profile_vocabularies)
            vocabularies.update(source.profiles)
            for profile in source.profiles:
                by_name[profile].add(profile)
                by_name[source.path.name].add(profile)
            graph = source.triples
            declared_properties = set(graph.subjects(rdf_type, URIRef(RDF_PROPERTY)))
            declared_properties.update(graph.subjects(URIRef(RDFS_DOMAIN), None))
            declared_classes = set(graph.subjects(rdf_type, URIRef(RDFS_CLASS)))
            concrete_classes = set(
                graph.subjects(URIRef(CIMS_STEREOTYPE), URIRef(UML_CONCRETE))
            )
            for child, parent in graph.subject_objects(URIRef(RDFS_SUBCLASS_OF)):
                parents[child].add(parent)
            for profile in source.profiles:
                if concrete_classes:
                    concrete[profile].update(concrete_classes)
                for predicate in declared_properties:
                    predicates[predicate].add(profile)
                for declared in declared_classes:
                    classes[declared].add(profile)
                if source.keyword is not None:
                    keywords[profile] = source.keyword

        # A descriptor names a vocabulary by its IRI or by its file's name;
        # either way it resolves only to a vocabulary actually loaded.
        aliases: dict[str, set[str]] = defaultdict(set)
        for descriptor in descriptors:
            for name, references in descriptor.items():
                for reference in references:
                    aliases[name].update(by_name.get(reference, ()))

        return cls(
            {key: frozenset(value) for key, value in predicates.items()},
            {key: frozenset(value) for key, value in classes.items()},
            keywords,
            {key: frozenset(value) for key, value in parents.items()},
            {key: frozenset(value) for key, value in concrete.items()},
            {key: frozenset(value) for key, value in aliases.items() if value},
            frozenset(vocabularies),
        )

    def resolve(self, profiles: Iterable[str]) -> frozenset[str]:
        """The vocabulary profile IRIs that ``profiles`` name.

        W3C first: a DX-PROF descriptor maps an application profile -- what a
        Network Code file conforms to -- to its vocabulary. Otherwise a profile
        names a vocabulary by being its versionIRI, as a CGMES
        ``md:Model.profile`` does. What names neither is ignored.
        """
        key = frozenset(str(profile) for profile in profiles)
        if key not in self._resolved:
            resolved: set[str] = set()
            for profile in key:
                if profile in self._aliases:
                    resolved.update(self._aliases[profile])
                elif profile in self._vocabularies:
                    resolved.add(profile)
            self._resolved[key] = frozenset(resolved)
        return self._resolved[key]

    @classmethod
    def from_files(cls, *paths: str | Path) -> ProfileIndex:
        """Index RDFS vocabulary files, one profile per file.

        Parameters
        ----------
        *paths : str | Path
            CGMES vocabularies, such as ``*-AP-Voc-RDFS2020.rdf``.

        Returns
        -------
        ProfileIndex
            The index over every file given.
        """
        return cls.from_sources(vocabulary_source(path) for path in paths)

    @classmethod
    def from_store(cls, repo: CIMRepository) -> ProfileIndex:
        """Index the vocabularies a store holds, one named graph per profile.

        A graph counts as a vocabulary when it holds an ``owl:Ontology`` node;
        its ``owl:versionIRI`` is the profile IRI and its ``dcat:keyword`` the
        short name, exactly as :func:`vocabulary_source` reads a file. A store
        that merged every vocabulary into its default graph has no such graphs,
        and the index comes back empty.

        Costs two ontology queries, or one when the store has no vocabulary
        graphs.

        Parameters
        ----------
        repo : CIMRepository
            The repository whose store is asked, so the queries show in its
            :attr:`~lazycim.repository.CIMRepository.stats`.

        Returns
        -------
        ProfileIndex
            The index, empty if no named graph holds a vocabulary.
        """
        try:
            ontology_rows = repo._query(
                f"""
                SELECT DISTINCT ?g ?keyword ?version
                WHERE {{
                    GRAPH ?g {{
                        ?ontology <{RDF_TYPE}> <{OWL_ONTOLOGY}> .
                        OPTIONAL {{ ?ontology <{DCAT_KEYWORD}> ?keyword . }}
                        OPTIONAL {{ ?ontology <{OWL_VERSION_IRI}> ?version . }}
                    }}
                }}
                """,
                kind="ontology",
            )
        except Exception as error:  # noqa: BLE001 - backends raise anything here
            # A store that cannot evaluate GRAPH patterns -- rdflib over a
            # plain Graph raises a bare Exception -- has no named graphs to
            # read, which is the same answer as a store that has none.
            logger.debug("Store cannot answer named-graph queries: {}", error)
            return cls({}, {}, {})

        profiles_of_graph: dict[str, set[str]] = defaultdict(set)
        keywords: dict[str, str] = {}
        keyword_of_graph: dict[str, str] = {}
        for row in ontology_rows:
            graph = row["g"]
            profiles_of_graph.setdefault(graph, set())
            if row.get("version"):
                profiles_of_graph[graph].add(row["version"])
            if row.get("keyword"):
                keyword_of_graph.setdefault(graph, row["keyword"])

        if not profiles_of_graph:
            return cls({}, {}, {})

        for graph, profiles in profiles_of_graph.items():
            if graph in keyword_of_graph:
                for profile in profiles:
                    keywords[profile] = keyword_of_graph[graph]

        # One pass over every vocabulary graph; ?kind says which of the five
        # facts a row is, so the index costs one round trip however many
        # profiles the store holds.
        term_rows = repo._query(
            f"""
            SELECT DISTINCT ?g ?term ?kind ?parent
            WHERE {{
                {values_block("?g", sorted(profiles_of_graph))}
                GRAPH ?g {{
                    {{ ?term <{RDF_TYPE}> <{RDF_PROPERTY}> . BIND("p" AS ?kind) }}
                    UNION {{ ?term <{RDFS_DOMAIN}> ?domain . BIND("p" AS ?kind) }}
                    UNION {{ ?term <{RDF_TYPE}> <{RDFS_CLASS}> . BIND("c" AS ?kind) }}
                    UNION {{ ?term <{RDFS_SUBCLASS_OF}> ?parent . BIND("s" AS ?kind) }}
                    UNION {{ ?term <{CIMS_STEREOTYPE}> <{UML_CONCRETE}> .
                             BIND("k" AS ?kind) }}
                }}
            }}
            """,
            kind="ontology",
        )

        predicates: dict[URIRef, set[str]] = defaultdict(set)
        classes: dict[URIRef, set[str]] = defaultdict(set)
        parents: dict[URIRef, set[URIRef]] = defaultdict(set)
        concrete: dict[str, set[URIRef]] = defaultdict(set)
        for row in term_rows:
            term = URIRef(row["term"])
            kind = row["kind"]
            if kind == "s":
                parents[term].add(URIRef(row["parent"]))
                continue
            for profile in profiles_of_graph[row["g"]]:
                if kind == "p":
                    predicates[term].add(profile)
                elif kind == "c":
                    classes[term].add(profile)
                else:
                    concrete[profile].add(term)

        return cls(
            {key: frozenset(value) for key, value in predicates.items()},
            {key: frozenset(value) for key, value in classes.items()},
            keywords,
            {key: frozenset(value) for key, value in parents.items()},
            {key: frozenset(value) for key, value in concrete.items()},
            vocabularies=frozenset().union(*profiles_of_graph.values()),
        )

    def __bool__(self) -> bool:
        """True when at least one vocabulary declared something."""
        return bool(self._predicates or self._classes)

    @property
    def keywords(self) -> dict[str, str]:
        """Short name of every named profile IRI, such as ``{iri: "EQ"}``."""
        return dict(self._keywords)

    def profiles_of_predicate(self, predicate: str | URIRef) -> frozenset[str]:
        """The profile IRIs whose vocabulary declares ``predicate``."""
        return self._predicates.get(URIRef(predicate), frozenset())

    def profiles_of_class(self, cls: str | URIRef) -> frozenset[str]:
        """The profile IRIs whose vocabulary declares the class ``cls``."""
        return self._classes.get(URIRef(cls), frozenset())

    def keyword(self, profile: str) -> str | None:
        """The short name of a profile IRI, or ``None`` if no vocabulary names it.

        An application profile IRI gets the keyword of the vocabulary it names.
        """
        if str(profile) in self._keywords:
            return self._keywords[str(profile)]
        for vocabulary in sorted(self.resolve({profile})):
            if vocabulary in self._keywords:
                return self._keywords[vocabulary]
        return None

    def most_specific(
        self, classes: Iterable[str | URIRef], profile: str
    ) -> URIRef | None:
        """The type a file of ``profile`` would state for a subject of ``classes``.

        Walks each class and its ancestors nearest first, and returns the
        first one the profile declares and may instantiate. Nordic44's SSH
        file types a line ``cim:Equipment`` for exactly this reason.

        Parameters
        ----------
        classes : Iterable[str | URIRef]
            Every type the subject has.
        profile : str
            The profile IRI of the file being written.

        Returns
        -------
        URIRef | None
            The class to state, or ``None`` if the profile declares no class
            the subject could be. Ties at the same distance break on the IRI,
            so the answer is stable.
        """
        concrete = self._concrete.get(str(profile))
        best: tuple[int, str] | None = None
        for start in classes:
            for depth, candidate in self._ancestry(URIRef(start)):
                if profile not in self.profiles_of_class(candidate):
                    continue
                if concrete is not None and candidate not in concrete:
                    continue
                if best is None or (depth, str(candidate)) < best:
                    best = (depth, str(candidate))
                break
        return None if best is None else URIRef(best[1])

    def _ancestry(self, start: URIRef) -> list[tuple[int, URIRef]]:
        """``start`` and its superclasses, nearest first, each once."""
        seen = {start}
        order = [(0, start)]
        frontier = [start]
        depth = 0
        while frontier:
            depth += 1
            following = []
            for cls in frontier:
                for parent in sorted(self._parents.get(cls, ()), key=str):
                    if parent not in seen:
                        seen.add(parent)
                        order.append((depth, parent))
                        following.append(parent)
            frontier = following
        return order


def plan_export(
    live: Graph,
    sources: Sequence[SourceFile],
    index: ProfileIndex,
    *,
    precedence: Sequence[str] = DEFAULT_PRECEDENCE,
    route: RouteHook | None = None,
) -> dict[SourceFile, Graph]:
    """Decide what every instance file should contain for the graph as it is now.

    A statement a file held when loaded stays in that file for as long as the
    live graph still holds it. That one rule covers edits' removals, cleared
    fields and deletions -- including the references a deletion cascades to --
    without knowing anything about the edits themselves.

    A statement no file held is new, and is routed:

    1. A new value for a ``(subject, predicate)`` some file already stated --
       an edited field -- goes to every file that stated it.
    2. Otherwise it goes to the file whose profile declares the predicate,
       among those whose profile can type the subject at all. Between several,
       a file that already describes the subject wins, then ``precedence``.

    ``rdf:type`` is not routed: a file that receives statements about a subject
    it did not describe also receives the type its own profile would state for
    it (:meth:`ProfileIndex.most_specific`). Only a subject that lands nowhere
    else -- an object created with nothing but its type -- is routed by class.

    A statement that fits no file, or fits several equally, is handed to
    ``route``. Without one, every such statement is collected and refused in a
    single :class:`UnroutableTriplesError`: nothing is ever dropped silently.

    Parameters
    ----------
    live : Graph
        The merged graph after the edits, vocabularies and headers included.
    sources : Sequence[SourceFile]
        Everything the backend loaded. Only instance files are planned.
    index : ProfileIndex
        Which profile declares what, from the vocabulary sources.
    precedence : Sequence[str]
        Profile keywords, most preferred first, for breaking a tie between
        files. A profile not listed ranks after every listed one.
    route : RouteHook | None
        ``route(triple, candidates)`` for a statement the rules cannot place.
        ``candidates`` are the tied files, or empty when none fits. Return the
        path of a loaded instance file to place it there, or ``None`` to drop
        it.

    Returns
    -------
    dict[SourceFile, Graph]
        Each instance file's statements, without its header, in load order.

    Raises
    ------
    UnroutableTriplesError
        When statements fit no file, or tie, and there is no ``route`` hook.
    ValueError
        When ``route`` names a file that is not a loaded instance file.
    """
    instances = [source for source in sources if source.kind == "instance"]
    planned = {source: _kept(source, live) for source in instances}

    origin: dict[tuple[Node, Node], list[SourceFile]] = defaultdict(list)
    for source in instances:
        for subject, predicate in set(source.triples.subject_predicates()):
            origin[(subject, predicate)].append(source)

    # Who describes what before anything new is added, so the tie-break does
    # not depend on the order new statements happen to be routed in.
    described = {source: set(graph.subjects()) for source, graph in planned.items()}

    rdf_type = URIRef(RDF_TYPE)
    unrouted: list[tuple[Triple, tuple[SourceFile, ...]]] = []

    def settle(triple: Triple, candidates: list[SourceFile]) -> SourceFile | None:
        """Hand a statement the rules could not place to the hook, or record it."""
        if route is None:
            unrouted.append((triple, tuple(candidates)))
            return None
        return _chosen(route(triple, tuple(candidates)), instances)

    introduced: dict[SourceFile, set[Node]] = defaultdict(set)
    new = _new_statements(live, sources)
    for triple in new:
        subject, predicate, _obj = triple
        if predicate == rdf_type:
            continue
        targets = origin.get((subject, predicate))
        if not targets:
            candidates = _by_profile(predicate, _types(live, subject), instances, index)
            best = _break_tie(candidates, subject, described, index, precedence)
            target = best[0] if len(best) == 1 else settle(triple, best)
            targets = [] if target is None else [target]
            for source in targets:
                introduced[source].add(subject)
        for source in targets:
            planned[source].add(triple)

    for source, subjects in introduced.items():
        for subject in subjects:
            if (subject, rdf_type, None) in planned[source]:
                continue
            classes = _types(live, subject)
            stated = _stated_type(source, classes, index)
            # Only a route hook can put a subject where its profile cannot state
            # a type; the file then says what the object is, as the graph does.
            for cls in [stated] if stated is not None else sorted(classes):
                planned[source].add((subject, rdf_type, cls))

    placed = {subject for graph in planned.values() for subject in graph.subjects()}
    for triple in new:
        subject, predicate, _obj = triple
        if predicate != rdf_type or subject in placed:
            continue
        classes = _types(live, subject)
        typable = [s for s in instances if _stated_type(s, classes, index) is not None]
        best = _break_tie(typable, subject, described, index, precedence)
        if len(best) == 1:
            stated = _stated_type(best[0], classes, index)
            planned[best[0]].add((subject, rdf_type, stated))
            placed.add(subject)
        else:
            target = settle(triple, best)
            if target is not None:
                planned[target].add(triple)

    if unrouted:
        raise UnroutableTriplesError(unrouted)

    return planned


def _chosen(
    choice: str | Path | SourceFile | None, instances: Sequence[SourceFile]
) -> SourceFile | None:
    """The instance file a route hook named, by source or by path."""
    if choice is None:
        return None
    if isinstance(choice, SourceFile):
        if choice in instances:
            return choice
    else:
        wanted = Path(choice).resolve()
        for source in instances:
            if source.path.resolve() == wanted:
                return source
    raise ValueError(
        f"The route hook chose {choice!s}, which is not a loaded instance file."
    )


def _types(live: Graph, subject: Node) -> set[Node]:
    return set(live.objects(subject, URIRef(RDF_TYPE)))


def _stated_type(
    source: SourceFile, classes: set[Node], index: ProfileIndex
) -> URIRef | None:
    """The type ``source`` would state for a subject of ``classes``."""
    for profile in sorted(index.resolve(source.profiles)):
        stated = index.most_specific(classes, profile)
        if stated is not None:
            return stated
    return None


def _by_profile(
    predicate: Node,
    classes: set[Node],
    instances: Sequence[SourceFile],
    index: ProfileIndex,
) -> list[SourceFile]:
    """The file a statement with no origin belongs in, by what profiles declare.

    Candidates are the files whose profile declares the predicate and can state
    the subject's type. A subject with a type no candidate can state has no
    file -- an Analog must not land in EQ just because EQ declares ``name``.
    Only an untyped subject is left to the predicate alone.
    """
    declaring = index.profiles_of_predicate(predicate)
    candidates = [
        source for source in instances if index.resolve(source.profiles) & declaring
    ]
    if not classes:
        return candidates
    return [
        source
        for source in candidates
        if _stated_type(source, classes, index) is not None
    ]


def _break_tie(
    candidates: list[SourceFile],
    subject: Node,
    described: dict[SourceFile, set[Node]],
    index: ProfileIndex,
    precedence: Sequence[str],
) -> list[SourceFile]:
    """Narrow ``candidates`` to the files that remain tied: one when settled."""
    describing = [source for source in candidates if subject in described[source]]
    candidates = describing or candidates
    if len(candidates) <= 1:
        return candidates

    def rank(source: SourceFile) -> int:
        keywords = {
            index.keyword(profile) for profile in index.resolve(source.profiles)
        }
        ranks = [i for i, keyword in enumerate(precedence) if keyword in keywords]
        return min(ranks, default=len(precedence))

    best = min(rank(source) for source in candidates)
    return [source for source in candidates if rank(source) == best]


def _kept(source: SourceFile, live: Graph) -> Graph:
    """The statements of ``source`` the live graph still holds."""
    kept = Graph()
    for triple in source.triples:
        if triple in live:
            kept.add(triple)
    return kept


def _new_statements(live: Graph, sources: Sequence[SourceFile]) -> list[Triple]:
    """What the live graph holds that no source file did, as instance data.

    Statements about a model header or about anything a vocabulary describes
    -- a class, a property, the ontology itself -- are not instance data, and
    no instance file is the place for them even when they are new.

    Sorted, so routing -- and any error listing what could not be routed -- is
    the same from one run to the next.
    """
    excluded = {s.header_subject for s in sources if s.header_subject is not None}
    known: set[Triple] = set()
    for source in sources:
        known.update(source.triples)
        known.update(source.header)
        if source.kind == "vocabulary":
            excluded.update(source.triples.subjects())

    return sorted(
        triple for triple in live if triple not in known and triple[0] not in excluded
    )


def plan_headers(
    instances: Sequence[SourceFile],
    *,
    bump: bool = False,
    clock: Callable[[], datetime] | None = None,
    new_id: Callable[[], str] | None = None,
) -> dict[SourceFile, Graph]:
    """The model header each exported file is written with.

    By default a header is written back exactly as read. With ``bump``, every
    exported file becomes a new version of its model, stated in the header's
    own vocabulary -- W3C (``dcat:Dataset``) or CIM (``md:FullModel``):

    * a fresh ``urn:uuid`` identity, which supersedes the old one
      (``dcat:previousVersion`` / ``md:Model.Supersedes``);
    * issued set to now (``dcterms:issued`` / ``md:Model.created``);
    * the version's last number incremented, keeping its width -- ``1`` to
      ``2``, ``001`` to ``002``, ``1.0.0`` to ``1.0.1``; any other version is
      left alone;
    * dependencies redirected from each exported model's old identity to its
      new one (``dcterms:requires`` and ``dcterms:references`` /
      ``md:Model.DependentOn``), so the exported set stays consistent. A
      dependency on a model outside the export is kept as it was.

    Parameters
    ----------
    instances : Sequence[SourceFile]
        The instance files being exported.
    bump : bool
        Make each file a new model version rather than keeping its header.
    clock : Callable[[], datetime] | None
        Current time, for the issued date. Defaults to UTC now.
    new_id : Callable[[], str] | None
        A new model UUID. Defaults to ``uuid4``.

    Returns
    -------
    dict[SourceFile, Graph]
        Each file's header statements.
    """
    if not bump:
        return {source: _copy(source.header) for source in instances}

    clock = clock or (lambda: datetime.now(UTC))
    new_id = new_id or (lambda: str(uuid.uuid4()))
    issued = RdfLiteral(clock().astimezone(UTC).strftime("%Y-%m-%dT%H:%M:%SZ"))

    renamed = {
        source.header_subject: URIRef(f"urn:uuid:{new_id()}")
        for source in instances
        if source.header_subject is not None
    }
    # Every dependency term either vocabulary may use, so a W3C file that
    # requires a CIM one -- an NC dataset on its grid -- follows it too.
    dependencies = {CIM_HEADER.depends_on, W3C_HEADER.depends_on}
    dependencies.add(URIRef(DCTERMS_REFERENCES))

    headers: dict[SourceFile, Graph] = {}
    for source in instances:
        old = source.header_subject
        if old is None:
            headers[source] = _copy(source.header)
            continue
        new = renamed[old]
        vocabulary = _header_vocabulary(source.header)
        header = Graph()
        for subject, predicate, obj in source.header:
            subject = new if subject == old else subject
            if predicate in dependencies:
                obj = renamed.get(obj, obj)
            header.add((subject, predicate, obj))

        header.set((new, vocabulary.issued, issued))
        header.set((new, vocabulary.supersedes, old))
        version = header.value(new, vocabulary.version)
        bumped = _next_version(None if version is None else str(version))
        if bumped is not None:
            header.set((new, vocabulary.version, RdfLiteral(bumped)))
        headers[source] = header
    return headers


def _header_vocabulary(header: Graph) -> HeaderVocabulary:
    """The vocabulary ``header`` is written in; CIM when it names neither."""
    found = find_header(header)
    return CIM_HEADER if found is None else found.vocabulary


#: A version whose last dot-separated part is a number: ``2``, ``001``, ``1.0.0``.
_NUMBERED_VERSION = re.compile(r"(?P<head>(?:\d+\.)*)(?P<last>\d+)")


def _next_version(version: str | None) -> str | None:
    """The version after ``version``, or ``None`` when it is not numbered.

    The last number moves on and keeps its width: ``"001"`` becomes ``"002"``,
    not ``"2"``, and ``"1.0.0"`` becomes ``"1.0.1"``.
    """
    matched = _NUMBERED_VERSION.fullmatch((version or "").strip())
    if matched is None:
        return None
    last = matched["last"]
    return f"{matched['head']}{str(int(last) + 1).zfill(len(last))}"


def _copy(graph: Graph) -> Graph:
    copied = Graph()
    for triple in graph:
        copied.add(triple)
    return copied


#: ``"patch"`` edits each file's own text; ``"rewrite"`` re-serialises it whole.
type ExportMode = Literal["patch", "rewrite"]


def export_files(
    backend: object,
    target_dir: str | Path,
    *,
    mode: ExportMode = "patch",
    strict: bool = False,
    bump_header: bool = False,
    precedence: Sequence[str] = DEFAULT_PRECEDENCE,
    route: RouteHook | None = None,
    overwrite: bool = False,
    clock: Callable[[], datetime] | None = None,
    create_missing_profiles: bool = False,
) -> ExportReport:
    """Write the backend's graph back out as the instance files it was loaded from.

    See :meth:`lazycim.repository.CIMRepository.export`, which is the way in:
    it refuses uncommitted changes before calling this.

    When ``create_missing_profiles`` is true, vocabulary profiles with new
    statements but no loaded instance file get a new CIM/XML file. New files
    are serialized whole, even when ``mode="patch"``.

    Raises
    ------
    TypeError
        When the backend does not record its source files.
    SourceChangedError
        When a source file changed on disk since it was loaded.
    FileExistsError
        When a target file exists and ``overwrite`` is false. Nothing is
        written in that case.
    UnroutableTriplesError
        See :func:`plan_export`.
    Unpatchable
        With ``strict``, when a file cannot be patched in place.
    """
    # A store that keeps profiles in named graphs describes what it holds as
    # the files an exchange would have: its own record of the files it loaded,
    # and a file per graph for the rest.
    export_view = getattr(backend, "export_view", None)
    if getattr(backend, "sources", None) is None and export_view is not None:
        backend = export_view()

    sources = getattr(backend, "sources", None)
    live = getattr(backend, "graph", None)
    writer = getattr(backend, "write_cimxml", None)
    if sources is None or live is None or writer is None:
        raise TypeError(
            f"{type(backend).__name__} does not record the source files it was "
            "loaded from, so there is nothing to write back to. Load the model "
            "with KGraphPyBackend or an Oxigraph backend to export it as CGMES "
            "files."
        )
    if mode not in ("patch", "rewrite"):
        raise ValueError(f"Unknown export mode {mode!r}.")

    target_dir = Path(target_dir)
    instances = [source for source in sources if source.kind == "instance"]
    _check_unchanged(instances)

    index = ProfileIndex.from_sources(sources)
    generated: list[SourceFile] = []
    if create_missing_profiles:
        loaded_profiles = {
            profile
            for source in instances
            for profile in index.resolve(source.profiles)
        }
        template = next(
            (source for source in instances if source.header_subject is not None),
            None,
        )
        generated_profiles: set[str] = set()
        for vocabulary in sources:
            if vocabulary.kind != "vocabulary":
                continue
            for profile in vocabulary.profiles:
                if profile in loaded_profiles or profile in generated_profiles:
                    continue
                keyword = index.keyword(profile)
                if keyword is None:
                    continue
                path = _missing_profile_path(
                    target_dir,
                    keyword,
                    instances,
                    index,
                    getattr(backend, "name", "CIM"),
                )
                generated.append(
                    _new_profile_source(path, profile, keyword, template, clock=clock)
                )
                generated_profiles.add(profile)

    sources = [*sources, *generated]
    instances = [*instances, *generated]
    planned = plan_export(live, sources, index, precedence=precedence, route=route)
    instances = [
        source for source in instances if source not in generated or planned[source]
    ]
    planned = {
        source: graph for source, graph in planned.items() if source in instances
    }
    targets = {source: target_dir / source.path.name for source in instances}
    if len(set(targets.values())) != len(targets):
        raise ValueError(
            "Two source files share a file name, so they cannot be written to "
            "one target directory."
        )
    if not overwrite:
        existing = sorted(str(target) for target in targets.values() if target.exists())
        if existing:
            raise FileExistsError(
                "Refusing to overwrite "
                + ", ".join(existing)
                + "; pass overwrite=True to replace them."
            )
    headers = plan_headers(instances, bump=bump_header, clock=clock)

    prefixes = {str(namespace): prefix for prefix, namespace in live.namespaces()}
    written = {source: _as_written(planned[source]) for source in instances}
    # Every file is prepared before any is written, so a strict refusal leaves
    # the target directory untouched.
    texts: dict[SourceFile, str | None] = {}
    for source in instances:
        texts[source] = None
        # A source that was never a file has no text to patch.
        if mode != "patch" or source in generated or not source.on_disk:
            continue
        try:
            texts[source] = _patched_text(
                backend, source, written[source], headers[source], prefixes
            )
        except Unpatchable as reason:
            if strict:
                raise
            logger.warning(
                "{} cannot be patched in place ({}); writing it whole instead.",
                source.path.name,
                reason,
            )

    target_dir.mkdir(parents=True, exist_ok=True)
    files: dict[Path, FileReport] = {}
    for source in instances:
        text = texts[source]
        if text is None:
            writer(targets[source], written[source], headers[source], source.qualifier)
        else:
            targets[source].write_bytes(text.encode("utf-8"))
        original = _as_written(source.triples)
        files[source.path] = FileReport(
            source=source.path,
            target=targets[source],
            added=_graph(set(written[source]) - set(original)),
            removed=_graph(set(original) - set(written[source])),
            rewritten=text is None,
        )
    return ExportReport(files)


def _missing_profile_path(
    target_dir: Path,
    keyword: str,
    instances: Sequence[SourceFile],
    index: ProfileIndex,
    backend_name: str,
) -> Path:
    """Name a new profile file alongside the loaded exchange files."""
    for source in instances:
        for profile in sorted(index.resolve(source.profiles)):
            loaded_keyword = index.keyword(profile)
            suffix = f"_{loaded_keyword}" if loaded_keyword else ""
            if suffix and source.path.stem.endswith(suffix):
                prefix = source.path.stem[: -len(suffix)]
                return target_dir / f"{prefix}_{keyword}{source.path.suffix or '.xml'}"
    return target_dir / f"{backend_name}_{keyword}.xml"


def _new_profile_source(
    path: Path,
    profile: str,
    keyword: str,
    template: SourceFile | None,
    *,
    clock: Callable[[], datetime] | None,
) -> SourceFile:
    """Make an empty instance source with a fresh model identity and header.

    The header copies the template's, in the template's vocabulary. Without a
    template it is a W3C ``dcat:Dataset``.
    """
    subject = URIRef(f"urn:uuid:{uuid.uuid4()}")
    header = Graph()
    vocabulary = W3C_HEADER
    if template is not None and template.header_subject is not None:
        vocabulary = _header_vocabulary(template.header)
        replaced = {
            vocabulary.issued,
            vocabulary.description,
            vocabulary.profile,
            vocabulary.supersedes,
        }
        for old_subject, predicate, obj in template.header:
            if old_subject == template.header_subject and predicate in replaced:
                continue
            header.add(
                (
                    subject if old_subject == template.header_subject else old_subject,
                    predicate,
                    subject if obj == template.header_subject else obj,
                )
            )

    issued = (clock or (lambda: datetime.now(UTC)))().astimezone(UTC)
    header.add((subject, URIRef(RDF_TYPE), vocabulary.type))
    header.add(
        (
            subject,
            vocabulary.issued,
            RdfLiteral(issued.strftime("%Y-%m-%dT%H:%M:%SZ")),
        )
    )
    # dcterms:conformsTo names a resource; md:Model.profile states a literal.
    conforms = URIRef(profile) if vocabulary is W3C_HEADER else RdfLiteral(profile)
    header.add((subject, vocabulary.profile, conforms))
    triples = Graph()
    return SourceFile(
        path=path,
        kind="instance",
        triples=triples,
        header_subject=subject,
        header=header,
        profiles=frozenset({profile}),
        keyword=keyword,
        qualifier="underscore" if template is None else template.qualifier,
    )


def _patched_text(
    backend: object,
    source: SourceFile,
    written: Graph,
    header: Graph,
    prefixes: dict[str, str],
) -> str:
    """The source file's own text with the planned edits applied to its lines.

    Raises
    ------
    Unpatchable
        When the file's text is not the flat layout patching needs, or does not
        state exactly what was loaded from it.
    """
    renderer = getattr(backend, "line_renderer", None)
    if renderer is None:
        raise Unpatchable(f"{type(backend).__name__} cannot render CIM/XML lines")
    try:
        text = source.path.read_bytes().decode("utf-8")
    except UnicodeDecodeError as error:
        raise Unpatchable(f"not UTF-8: {error}") from error

    scanned = scan(text)
    loaded = Graph()
    loaded += source.triples
    loaded += source.header
    verify(scanned, loaded)

    original, planned = set(source.triples), set(written)
    id_rule = getattr(backend, "rdf_id_attr", None)
    return patch(
        scanned,
        removed=original - planned,
        added=planned - original,
        renderer=renderer,
        qualifier=source.qualifier,
        header=header,
        prefixes=prefixes,
        default_id_attr=(
            None
            if id_rule is None
            else lambda cls: id_rule(cls, sorted(source.profiles))
        ),
    )


def _check_unchanged(instances: Sequence[SourceFile]) -> None:
    for source in instances:
        if not source.on_disk:
            continue
        try:
            digest = hashlib.sha256(source.path.read_bytes()).hexdigest()
        except FileNotFoundError:
            digest = None
        if digest != source.sha256:
            raise SourceChangedError(
                f"{source.path} changed since it was loaded; reload the model "
                "before exporting, or its edits could be written over the change."
            )


def _as_written(graph: Graph) -> Graph:
    """``graph`` as CIM/XML carries it: literals in lexical form, no datatype."""
    written = Graph()
    for subject, predicate, obj in graph:
        if isinstance(obj, RdfLiteral) and obj.datatype is not None:
            obj = RdfLiteral(str(obj), lang=obj.language)
        written.add((subject, predicate, obj))
    return written


def _graph(triples: Iterable[Triple]) -> Graph:
    graph = Graph()
    for triple in triples:
        graph.add(triple)
    return graph
