"""Ready-made CIM models for trying LazyCIM out.

Four models, for four situations:

:func:`load_toy`
    A handful of triples built in Python. No network, no cache, instant. Enough
    to query, filter, traverse, project and write.

:func:`load_nordic44`
    The real Nordic44 grid model with the ENTSO-E CGMES profiles merged in --
    44 substations, 68 lines and a genuine ontology.

:func:`load_microgrid`
    ENTSO-E's CGMES 3.0 conformity test model MicroGrid: the Belgian grid and
    the boundary set it depends on. Small, written by a different tool than
    Nordic44, and checked by ENTSO-E's own SHACL shapes.

:func:`load_svedala`
    ENTSO-E's ReliCapGrid model Svedala: a CGMES 3.0 grid *and* the Network
    Code datasets that point into it -- contingencies, remedial actions,
    assessed elements, schedules. The Network Code classes live in their own
    namespaces, :data:`NC` and :data:`CIM_NC`.

Licensing
---------
Nothing is bundled in the wheel. Nordic44 is downloaded on first use into a
per-user cache (see :func:`cache_dir`) and is licensed **CC BY-NC-SA 4.0** by
Statnett SF: non-commercial use only, with attribution and share-alike.
MicroGrid is owned by ENTSO-E and provided "as is"; any use must reference
ENTSO-E. Svedala is licensed **CC BY-SA 4.0**, with the intellectual property
rights remaining with ENTSO-E; any use must reference ENTSO-E. The ENTSO-E
CGMES and Network Code profiles are Apache-2.0. :func:`describe` prints the full
provenance, and the first download logs a warning naming the licence.

Run ``python -m lazycim.demo`` to populate the cache ahead of time, which is
what CI and anyone behind a restrictive proxy should do.

Examples
--------
>>> from lazycim import F, L
>>> from lazycim.demo import load_toy
>>> repo = load_toy()
>>> repo.query(L.ACLineSegments).count()
3
>>> repo.query(L.ACLineSegments).where(F.name.contains("NORTH")).count()
2
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from functools import cache
from itertools import pairwise
from typing import TYPE_CHECKING, Any, Literal

from rdflib import Graph, URIRef

from lazycim import F, L, _corpora
from lazycim._corpora import CorpusUnavailable
from lazycim._nordic44_dynamics import machine_dynamics
from lazycim._rdf import to_term
from lazycim.backends.memory import InMemoryGraphBackend
from lazycim.constants import RDF_TYPE, RDFS_DOMAIN, RDFS_RANGE, RDFS_SUBCLASS_OF
from lazycim.repository import CIMRepository

if TYPE_CHECKING:
    from pathlib import Path

__all__ = [
    "CIM100",
    "CIM_NC",
    "NC",
    "CorpusUnavailable",
    "add_nordic44_dynamics",
    "cache_dir",
    "cgmes_profile_files",
    "describe",
    "load_microgrid",
    "load_nordic44",
    "load_svedala",
    "load_toy",
    "microgrid_backend",
    "microgrid_files",
    "microgrid_graph",
    "natural_earth_countries",
    "nordic44_backend",
    "nordic44_files",
    "nordic44_graph",
    "svedala_backend",
    "svedala_files",
    "svedala_graph",
    "svedala_profile_files",
    "toy_graph",
]

#: The CIM namespace the grid models use.
CIM100 = "http://iec.ch/TC57/CIM100#"

#: The namespaces of Svedala's Network Code datasets. Most of their classes --
#: ``OrdinaryContingency``, ``AssessedElement``, ``TopologyAction`` -- are in
#: :data:`NC`; the ones shared with CIM itself, such as
#: ``ContingencyEquipment``, are in :data:`CIM_NC`.
NC = "https://cim4.eu/ns/nc#"
CIM_NC = "https://cim.ucaiug.io/ns#"

XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"
XSD_FLOAT = "http://www.w3.org/2001/XMLSchema#float"
XSD_INTEGER = "http://www.w3.org/2001/XMLSchema#integer"
XSD_DATETIME = "http://www.w3.org/2001/XMLSchema#dateTime"

#: How to fill the cache without running any of this.
_PREWARM_HINT = "Run 'python -m lazycim.demo' once while online to fill the cache."


def cache_dir() -> Path:
    """Where the downloaded corpora are cached.

    Set ``LAZYCIM_DATA_DIR`` to move it; set ``LAZYCIM_DOWNLOAD=0`` to forbid
    downloading and use only what is already there.
    """
    return _corpora.default_cache_dir()


# ======================================================
# Files
# ======================================================


def nordic44_files() -> list[Path]:
    """The Nordic44 CIM/XML profile files, downloading them if needed.

    Raises
    ------
    CorpusUnavailable
        When the files are neither cached nor downloadable.
    """
    return _with_hint(_corpora.nordic44_files)


def microgrid_files() -> list[Path]:
    """The MicroGrid CIM/XML files, downloading them if needed.

    The Belgian model's EQ, SSH, TP, SV and GL files, then the boundary set.

    Raises
    ------
    CorpusUnavailable
        When the files are neither cached nor downloadable.
    """
    return _with_hint(_corpora.microgrid_files)


def cgmes_profile_files(*, dynamics: bool = False) -> list[Path]:
    """The ENTSO-E CGMES RDFS profiles the demo model uses.

    This is a wider set than the test suite runs against: it adds the Operation
    profile, so the Measurement classes have a schema and can be created even
    though Nordic44 carries no measurement data.

    Parameters
    ----------
    dynamics : bool
        Also fetch the Dynamics profile (2.3 MB), so machine dynamics have a
        schema and can be created.

    Raises
    ------
    CorpusUnavailable
        When the files are neither cached nor downloadable.
    """
    files = _corpora.CGMES_DEMO_FILES
    if dynamics:
        files = (*files, _corpora.CGMES_DYNAMICS_FILE)

    return _with_hint(_corpora.cgmes_rdfs_files, files=files)


def natural_earth_countries() -> Path:
    """Natural Earth's country outlines (GeoJSON, 1:50 million), downloading them if needed.

    What :meth:`Figure.land <lazycim.viz.figure.Figure.land>` draws by default.
    Public domain.

    Raises
    ------
    CorpusUnavailable
        When the file is neither cached nor downloadable.
    """
    return _with_hint(_corpora.natural_earth_countries)


def svedala_files() -> list[Path]:
    """The Svedala CIM/XML files, downloading them if needed.

    The grid's EQ, SSH, TP and SV, the boundary and common data they depend
    on, then the Network Code datasets.

    Raises
    ------
    CorpusUnavailable
        When the files are neither cached nor downloadable.
    """
    return _with_hint(_corpora.svedala_files)


def svedala_profile_files() -> list[Path]:
    """Every profile file Svedala needs: CGMES and Network Code vocabularies,
    and the W3C DX-PROF descriptors that tie each Network Code file to its
    vocabulary.

    Pass these as ``ontology=`` to
    :class:`~lazycim.backends.kgraphpy.KGraphPyBackend` to export Svedala
    back as its own files.

    Raises
    ------
    CorpusUnavailable
        When the files are neither cached nor downloadable.
    """
    return [
        *cgmes_profile_files(),
        *_with_hint(_corpora.ncp_rdfs_files),
        *_with_hint(_corpora.profile_descriptor_files),
    ]


def _with_hint(function, **kwargs):
    """Call a corpus accessor, adding the pre-warm hint to any failure."""
    try:
        return function(**kwargs)
    except CorpusUnavailable as error:
        raise CorpusUnavailable(f"{error}. {_PREWARM_HINT}") from error


# ======================================================
# Nordic44
# ======================================================


@cache
def _parse_nordic44(ontology: bool, dynamics: bool) -> Graph:
    backend = InMemoryGraphBackend("nordic44")
    backend.load(*nordic44_files(), format="xml")

    if ontology:
        backend.load(*cgmes_profile_files(dynamics=dynamics), format="xml")

    return backend.graph


def nordic44_graph(ontology: bool = True, dynamics: bool = False) -> Graph:
    """The parsed Nordic44 graph, with the CGMES profiles merged in.

    Memoised, because parsing the corpus costs a couple of seconds and every
    caller wants the same triples. Treat the result as read-only: callers who
    intend to write should go through :func:`nordic44_backend`, which copies it.

    Parameters
    ----------
    ontology : bool
        Whether to merge the CGMES RDFS profiles in. Without them LazyCIM falls
        back to inferring a schema from the instance data, which loses typed
        fields and the ability to create objects.
    dynamics : bool
        Whether the profiles include the Dynamics one. Needs ``ontology``.

    Notes
    -----
    The cache sits on a private function taking positional arguments, rather
    than on this one. ``lru_cache`` keys on the shape of the call, so
    ``nordic44_graph()``, ``(True)`` and ``(ontology=True)`` would otherwise be
    three keys, and the corpus would be parsed once for each.
    """
    return _parse_nordic44(bool(ontology), bool(dynamics))


nordic44_graph.cache_clear = _parse_nordic44.cache_clear
nordic44_graph.cache_info = _parse_nordic44.cache_info


def nordic44_backend(
    *,
    ontology: bool = True,
    fresh: bool = True,
    dynamics: bool = False,
) -> InMemoryGraphBackend:
    """A backend over the Nordic44 demo model.

    Parameters
    ----------
    ontology : bool
        Whether to merge the CGMES RDFS profiles in.
    fresh : bool
        Copy the memoised graph, so writes cannot leak into another caller's
        model. ``False`` shares it, which is faster but only safe for reading.
    dynamics : bool
        Whether the profiles include the Dynamics one. Needs ``ontology``.
    """
    return _backend_over("nordic44", nordic44_graph(ontology, dynamics), fresh=fresh)


def _backend_over(name: str, source: Graph, *, fresh: bool) -> InMemoryGraphBackend:
    """A backend over ``source`` itself, or over a copy of it when ``fresh``."""
    if not fresh:
        return InMemoryGraphBackend(name, graph=source)

    copy = Graph()
    for prefix, uri in source.namespace_manager.namespaces():
        copy.namespace_manager.bind(prefix, uri, override=True)
    copy += source

    return InMemoryGraphBackend(name, graph=copy)


def load_nordic44(
    *,
    ontology: bool = True,
    fresh: bool = True,
    create_dynamic: bool = False,
    backend: Literal["rdflib", "oxigraph"] = "rdflib",
    **repository_kwargs: Any,
) -> CIMRepository:
    """A repository over the Nordic44 demo model, ready to query.

    Parameters
    ----------
    ontology : bool
        Whether to merge the CGMES RDFS profiles in.
    fresh : bool
        Give this repository its own copy of the graph, so edits stay local to
        it. Leave it on unless you are only reading and want the speed.
    create_dynamic : bool
        Give every synchronous machine a ``SynchronousMachineTimeConstantReactance``
        taken from the Nordic44 model in TOPS (github.com/hallvar-h/TOPS, MIT):
        the parameters of the TOPS machine with the nearest rated power. The
        model carries no dynamics of its own. Needs ``ontology`` and ``fresh``.
    backend : {"rdflib", "oxigraph"}
        What holds the model. ``"oxigraph"`` loads it into an in-memory
        :class:`~lazycim.backends.oxigraph.OxigraphBackend`, one named graph
        per profile (``cgmes:model:EQ``…) and per vocabulary, and reads it
        through them (``graphs="discover"``). It needs the ``oxigraph`` extra
        and ``ontology``, and is always the repository's own copy.
    **repository_kwargs : Any
        Passed to :class:`~lazycim.repository.CIMRepository`, for example
        ``batch_size``.

    Returns
    -------
    CIMRepository
        A repository whose default namespace is :data:`CIM100`.

    Raises
    ------
    CorpusUnavailable
        When the corpus is neither cached nor downloadable. The message names
        the command that fills the cache.
    ValueError
        When ``create_dynamic`` is combined with ``ontology=False`` or
        ``fresh=False``, when ``backend`` is not one of the two, or when
        ``backend="oxigraph"`` is combined with ``ontology=False`` or
        ``fresh=False``.

    Examples
    --------
    >>> repo = load_nordic44()                          # doctest: +SKIP
    >>> repo.query(L.ACLineSegments).count()            # doctest: +SKIP
    68
    >>> repo = load_nordic44(backend="oxigraph")        # doctest: +SKIP
    """
    if backend not in ("rdflib", "oxigraph"):
        raise ValueError(f"backend is 'rdflib' or 'oxigraph', not {backend!r}")
    if backend == "oxigraph":
        if not ontology:
            raise ValueError(
                "backend='oxigraph' sorts each file into the graph of its "
                "profile, which needs the CGMES profiles: ontology=True"
            )
        if not fresh:
            raise ValueError(
                "backend='oxigraph' always holds its own copy, so fresh=False "
                "means nothing"
            )
        return _load_nordic44_oxigraph(create_dynamic, repository_kwargs)
    if create_dynamic and not ontology:
        raise ValueError("create_dynamic needs the CGMES profiles: ontology=True")
    if create_dynamic and not fresh:
        raise ValueError("create_dynamic writes to the graph, so it needs fresh=True")

    repository_kwargs.setdefault("default_namespace", CIM100)
    backend = nordic44_backend(ontology=ontology, fresh=fresh, dynamics=create_dynamic)
    repo = CIMRepository(backend, **repository_kwargs)

    if create_dynamic:
        add_nordic44_dynamics(repo)

    return repo


def _load_nordic44_oxigraph(
    create_dynamic: bool, repository_kwargs: dict[str, Any]
) -> CIMRepository:
    """Nordic44 in an Oxigraph store with a graph per profile."""
    from lazycim import OxigraphBackend

    store = OxigraphBackend("nordic44")
    store.load_cgmes(nordic44_files(), cgmes_profile_files(dynamics=create_dynamic))

    repository_kwargs.setdefault("default_namespace", CIM100)
    repository_kwargs.setdefault("graphs", "discover")
    repo = CIMRepository(store, **repository_kwargs)

    if create_dynamic:
        add_nordic44_dynamics(repo)

    return repo


def add_nordic44_dynamics(repo: CIMRepository) -> int:
    """Give every synchronous machine without one a ``SynchronousMachineTimeConstantReactance``.

    The parameters are those of the Nordic44 model in TOPS with the nearest
    rated power; see ``load_nordic44(create_dynamic=True)``, which calls this.
    The repository needs the Dynamics profile in its ontology, which is
    ``cgmes_profile_files(dynamics=True)``. The result is committed.

    Returns
    -------
    int
        How many were added.
    """
    have = set(
        repo.query(L.SynchronousMachineTimeConstantReactances)
        .to_dataframe(machine=F.SynchronousMachine.mRID)
        .get("machine", ())
    )
    added = 0
    for machine in repo.query(L.SynchronousMachines).all():
        if machine.mRID not in have:
            repo.L.SynchronousMachineTimeConstantReactance(
                SynchronousMachine=machine, **machine_dynamics(float(machine.ratedS))
            )
            added += 1
    repo.commit()

    return added


# ======================================================
# MicroGrid
# ======================================================


@cache
def _parse_microgrid(ontology: bool) -> Graph:
    backend = InMemoryGraphBackend("microgrid")
    backend.load(*microgrid_files(), format="xml")

    if ontology:
        backend.load(*cgmes_profile_files(), format="xml")

    return backend.graph


def microgrid_graph(ontology: bool = True) -> Graph:
    """The parsed MicroGrid graph, with the CGMES profiles merged in.

    Memoised like :func:`nordic44_graph`, and read-only for the same reason:
    callers who intend to write should go through :func:`microgrid_backend`.

    Parameters
    ----------
    ontology : bool
        Whether to merge the CGMES RDFS profiles in.
    """
    return _parse_microgrid(bool(ontology))


microgrid_graph.cache_clear = _parse_microgrid.cache_clear
microgrid_graph.cache_info = _parse_microgrid.cache_info


def microgrid_backend(
    *,
    ontology: bool = True,
    fresh: bool = True,
) -> InMemoryGraphBackend:
    """A backend over the MicroGrid demo model.

    Parameters
    ----------
    ontology : bool
        Whether to merge the CGMES RDFS profiles in.
    fresh : bool
        Copy the memoised graph, so writes cannot leak into another caller's
        model. ``False`` shares it, which is faster but only safe for reading.
    """
    return _backend_over("microgrid", microgrid_graph(ontology), fresh=fresh)


def load_microgrid(
    *,
    ontology: bool = True,
    fresh: bool = True,
    **repository_kwargs: Any,
) -> CIMRepository:
    """A repository over ENTSO-E's MicroGrid test model, ready to query.

    The Belgian model of the CGMES 3.0 conformity test configuration, with the
    boundary set it depends on. To export it back as its own files, load
    :func:`microgrid_files` through
    :class:`~lazycim.backends.kgraphpy.KGraphPyBackend` instead.

    Parameters
    ----------
    ontology : bool
        Whether to merge the CGMES RDFS profiles in.
    fresh : bool
        Give this repository its own copy of the graph, so edits stay local to
        it.
    **repository_kwargs : Any
        Passed to :class:`~lazycim.repository.CIMRepository`.

    Returns
    -------
    CIMRepository
        A repository whose default namespace is :data:`CIM100`.

    Raises
    ------
    CorpusUnavailable
        When the corpus is neither cached nor downloadable. The message names
        the command that fills the cache.

    Examples
    --------
    >>> repo = load_microgrid()                         # doctest: +SKIP
    >>> repo.query(L.ACLineSegments).count()            # doctest: +SKIP
    7
    """
    repository_kwargs.setdefault("default_namespace", CIM100)
    backend = microgrid_backend(ontology=ontology, fresh=fresh)

    return CIMRepository(backend, **repository_kwargs)


# ======================================================
# Svedala
# ======================================================


@cache
def _parse_svedala(ontology: bool) -> Graph:
    backend = InMemoryGraphBackend("svedala")
    backend.load(*svedala_files(), format="xml")

    if ontology:
        backend.load(*cgmes_profile_files(), format="xml")
        backend.load(*_with_hint(_corpora.ncp_rdfs_files), format="xml")

    return backend.graph


def svedala_graph(ontology: bool = True) -> Graph:
    """The parsed Svedala graph, with the CGMES and Network Code vocabularies.

    Memoised like :func:`nordic44_graph`, and read-only for the same reason:
    callers who intend to write should go through :func:`svedala_backend`.

    Parameters
    ----------
    ontology : bool
        Whether to merge the CGMES and Network Code RDFS profiles in.
    """
    return _parse_svedala(bool(ontology))


svedala_graph.cache_clear = _parse_svedala.cache_clear
svedala_graph.cache_info = _parse_svedala.cache_info


def svedala_backend(
    *,
    ontology: bool = True,
    fresh: bool = True,
) -> InMemoryGraphBackend:
    """A backend over the Svedala demo model.

    Parameters
    ----------
    ontology : bool
        Whether to merge the CGMES and Network Code RDFS profiles in.
    fresh : bool
        Copy the memoised graph, so writes cannot leak into another caller's
        model. ``False`` shares it, which is faster but only safe for reading.
    """
    return _backend_over("svedala", svedala_graph(ontology), fresh=fresh)


def load_svedala(
    *,
    ontology: bool = True,
    fresh: bool = True,
    **repository_kwargs: Any,
) -> CIMRepository:
    """A repository over ENTSO-E's Svedala model, grid and Network Codes.

    Grid classes are in the default namespace, :data:`CIM100`. Network Code
    classes are queried in their own: ``repo.query(L.OrdinaryContingencys,
    namespace=NC)``. References between the two resolve as any other, so a
    ``ContingencyEquipment.Equipment`` is the grid's own line or transformer.

    To export it back as its own files, load :func:`svedala_files` through
    :class:`~lazycim.backends.kgraphpy.KGraphPyBackend`, with
    :func:`svedala_profile_files` as its ontology.

    Parameters
    ----------
    ontology : bool
        Whether to merge the CGMES and Network Code RDFS profiles in.
    fresh : bool
        Give this repository its own copy of the graph, so edits stay local to
        it.
    **repository_kwargs : Any
        Passed to :class:`~lazycim.repository.CIMRepository`.

    Returns
    -------
    CIMRepository
        A repository whose default namespace is :data:`CIM100`.

    Raises
    ------
    CorpusUnavailable
        When the corpus is neither cached nor downloadable. The message names
        the command that fills the cache.

    Examples
    --------
    >>> repo = load_svedala()                           # doctest: +SKIP
    >>> repo.query(L.ACLineSegments).count()            # doctest: +SKIP
    97
    >>> repo.query(L.OrdinaryContingencys, namespace=NC).count()  # doctest: +SKIP
    89
    """
    repository_kwargs.setdefault("default_namespace", CIM100)
    backend = svedala_backend(ontology=ontology, fresh=fresh)

    return CIMRepository(backend, **repository_kwargs)


# ======================================================
# The toy model
# ======================================================


def toy_graph() -> Graph:
    """A tiny hand-built CIM model: 3 lines, 6 terminals, 4 nodes, 2 substations.

    Built in Python rather than downloaded, so it works offline and ships no
    data. It carries just enough ontology -- an inheritance chain plus domains
    and ranges -- for typed fields, relationship resolution and object creation
    to behave as they do on a real model.
    """
    graph = Graph()
    graph.namespace_manager.bind("cim", CIM100)

    for triple in _toy_ontology_triples() + _toy_instance_triples():
        subject, predicate, obj = triple
        graph.add((URIRef(subject), URIRef(predicate), _term(obj)))

    return graph


def load_toy(**repository_kwargs: Any) -> CIMRepository:
    """A repository over the toy model. No network, no cache, instant.

    Each call builds a fresh graph, so an example that writes cannot affect the
    next one.

    Parameters
    ----------
    **repository_kwargs : Any
        Passed to :class:`~lazycim.repository.CIMRepository`.

    Examples
    --------
    >>> from lazycim import L
    >>> load_toy().query(L.Substations).count()
    2
    """
    repository_kwargs.setdefault("default_namespace", CIM100)

    return CIMRepository(
        InMemoryGraphBackend("toy", graph=toy_graph()), **repository_kwargs
    )


def _term(value: object):
    """The rdflib term the demo graph stores for ``value``; see ``to_term``."""
    return to_term(value)


def _subclass_chain(chain: list[str]) -> list[tuple[str, str, str]]:
    return [(child, RDFS_SUBCLASS_OF, parent) for child, parent in pairwise(chain)]


def _property(uri: str, domain: str, range_uri: str) -> list[tuple[str, str, str]]:
    return [(uri, RDFS_DOMAIN, domain), (uri, RDFS_RANGE, range_uri)]


def _toy_ontology_triples() -> list[tuple[str, str, str]]:
    """A miniature CGMES: the inheritance CIM really has, with fewer classes."""
    c = CIM100
    triples: list[tuple[str, str, str]] = []

    triples += _subclass_chain(
        [
            f"{c}ACLineSegment",
            f"{c}Conductor",
            f"{c}ConductingEquipment",
            f"{c}Equipment",
            f"{c}PowerSystemResource",
            f"{c}IdentifiedObject",
        ]
    )
    triples += _subclass_chain([f"{c}Terminal", f"{c}ACDCTerminal"])
    triples += _subclass_chain([f"{c}ACDCTerminal", f"{c}IdentifiedObject"])
    for name in ("ConnectivityNode", "Substation", "VoltageLevel", "BaseVoltage"):
        triples += _subclass_chain([f"{c}{name}", f"{c}IdentifiedObject"])

    # Attributes. `name` and `mRID` are declared on IdentifiedObject, as CGMES
    # does, so they resolve through the inheritance chain rather than per class.
    triples += _property(
        f"{c}IdentifiedObject.name", f"{c}IdentifiedObject", XSD_STRING
    )
    triples += _property(
        f"{c}IdentifiedObject.mRID", f"{c}IdentifiedObject", XSD_STRING
    )
    triples += _property(f"{c}Conductor.length", f"{c}Conductor", XSD_FLOAT)
    triples += _property(f"{c}ACLineSegment.r", f"{c}ACLineSegment", XSD_FLOAT)
    triples += _property(f"{c}ACLineSegment.x", f"{c}ACLineSegment", XSD_FLOAT)
    triples += _property(
        f"{c}ACDCTerminal.sequenceNumber", f"{c}ACDCTerminal", XSD_INTEGER
    )
    triples += _property(f"{c}BaseVoltage.nominalVoltage", f"{c}BaseVoltage", XSD_FLOAT)

    # Associations, with both ends declared as real CGMES does, so reverse
    # collections resolve and objects can be attached to them.
    triples += _property(
        f"{c}Terminal.ConductingEquipment", f"{c}Terminal", f"{c}ConductingEquipment"
    )
    triples += _property(
        f"{c}ConductingEquipment.Terminals",
        f"{c}ConductingEquipment",
        f"{c}Terminal",
    )
    triples += _property(
        f"{c}Terminal.ConnectivityNode", f"{c}Terminal", f"{c}ConnectivityNode"
    )
    triples += _property(
        f"{c}ConnectivityNode.Terminals", f"{c}ConnectivityNode", f"{c}Terminal"
    )
    triples += _property(
        f"{c}VoltageLevel.Substation", f"{c}VoltageLevel", f"{c}Substation"
    )
    triples += _property(
        f"{c}Substation.VoltageLevels", f"{c}Substation", f"{c}VoltageLevel"
    )
    triples += _property(
        f"{c}VoltageLevel.BaseVoltage", f"{c}VoltageLevel", f"{c}BaseVoltage"
    )
    triples += _property(
        f"{c}ConductingEquipment.BaseVoltage",
        f"{c}ConductingEquipment",
        f"{c}BaseVoltage",
    )

    # Measurements, as the Operation profile declares them. The toy model has
    # no instances of these: they are for examples that create Analogs, and
    # for readings kept outside the graph (see the "Data outside the graph"
    # guide).
    triples += _subclass_chain(
        [f"{c}Analog", f"{c}Measurement", f"{c}IdentifiedObject"]
    )
    triples += _subclass_chain(
        [f"{c}AnalogValue", f"{c}MeasurementValue", f"{c}IdentifiedObject"]
    )
    triples += _property(
        f"{c}Measurement.Terminal", f"{c}Measurement", f"{c}ACDCTerminal"
    )
    triples += _property(
        f"{c}ACDCTerminal.Measurements", f"{c}ACDCTerminal", f"{c}Measurement"
    )
    triples += _property(f"{c}AnalogValue.Analog", f"{c}AnalogValue", f"{c}Analog")
    triples += _property(f"{c}Analog.AnalogValues", f"{c}Analog", f"{c}AnalogValue")
    triples += _property(f"{c}AnalogValue.value", f"{c}AnalogValue", XSD_FLOAT)
    triples += _property(
        f"{c}MeasurementValue.timeStamp", f"{c}MeasurementValue", XSD_DATETIME
    )

    return triples


def _toy_instance_triples() -> list[tuple[str, str, object]]:
    """Two substations joined by three lines, through four connectivity nodes."""
    c = CIM100
    g = "urn:lazycim:demo#"
    triples: list[tuple[str, str, object]] = []

    def identified(uri: str, cls: str, mrid: str, name: str) -> None:
        triples.extend(
            [
                (uri, RDF_TYPE, f"{c}{cls}"),
                (uri, f"{c}IdentifiedObject.mRID", mrid),
                (uri, f"{c}IdentifiedObject.name", name),
            ]
        )

    identified(f"{g}bv400", "BaseVoltage", "BV-400", "400 kV")
    triples.append((f"{g}bv400", f"{c}BaseVoltage.nominalVoltage", "400.0"))

    substations = [("north", "NORTH"), ("south", "SOUTH")]
    for key, label in substations:
        identified(f"{g}sub_{key}", "Substation", f"SUB-{label}", label)
        identified(f"{g}vl_{key}", "VoltageLevel", f"VL-{label}", f"{label} 400")
        triples.extend(
            [
                (f"{g}vl_{key}", f"{c}VoltageLevel.Substation", f"{g}sub_{key}"),
                (f"{g}vl_{key}", f"{c}VoltageLevel.BaseVoltage", f"{g}bv400"),
            ]
        )

    for index in range(1, 5):
        identified(f"{g}cn{index}", "ConnectivityNode", f"CN-{index}", f"Node {index}")

    lines = [
        ("1", "NORTH-SOUTH-1", 120.0, 1, 2),
        ("2", "NORTH-SOUTH-2", 95.5, 1, 3),
        ("3", "SOUTH-TIE-LINE", 43.25, 3, 4),
    ]
    for number, name, length, from_node, to_node in lines:
        line = f"{g}line{number}"
        identified(line, "ACLineSegment", f"LINE-{number}", name)
        triples.extend(
            [
                (line, f"{c}Conductor.length", str(length)),
                (line, f"{c}ACLineSegment.r", "0.05"),
                (line, f"{c}ACLineSegment.x", "0.15"),
                (line, f"{c}ConductingEquipment.BaseVoltage", f"{g}bv400"),
            ]
        )

        for sequence, node in ((1, from_node), (2, to_node)):
            terminal = f"{g}term{number}_{sequence}"
            identified(
                terminal,
                "Terminal",
                f"TERM-{number}-{sequence}",
                f"{name} T{sequence}",
            )
            triples.extend(
                [
                    (terminal, f"{c}ACDCTerminal.sequenceNumber", str(sequence)),
                    (terminal, f"{c}Terminal.ConductingEquipment", line),
                    (terminal, f"{c}Terminal.ConnectivityNode", f"{g}cn{node}"),
                ]
            )

    return triples


# ======================================================
# Provenance
# ======================================================


def describe() -> str:
    """Where the demo data comes from, what it is licensed under, and where it lives.

    Returns
    -------
    str
        A printable summary, including the pinned revisions and the cache path.
    """
    directory = cache_dir()
    lines = [
        "LazyCIM demo data",
        "=================",
        "",
        "Toy model (lazycim.demo.load_toy)",
        "  Built in Python. No download, no licence restrictions.",
        "",
        "Nordic44 instance model (lazycim.demo.load_nordic44)",
        f"  Source:      github.com/{_corpora.NORDIC44_REPO}",
        f"  Revision:    {_corpora.NORDIC44_REF[:12]}",
        f"  Licence:     {_corpora.NORDIC44_LICENSE}",
        f"               {_corpora.NORDIC44_LICENSE_URL}",
        f"  Attribution: {_corpora.NORDIC44_ATTRIBUTION}",
        "  Note:        non-commercial use only, share-alike. Not redistributed",
        "               with LazyCIM; downloaded on first use.",
        "",
        "MicroGrid test model (lazycim.demo.load_microgrid)",
        f"  Source:      github.com/{_corpora.MICROGRID_REPO}",
        f"  Revision:    {_corpora.MICROGRID_REF[:12]}",
        f"  Attribution: {_corpora.MICROGRID_ATTRIBUTION}",
        f"  Terms:       {_corpora.MICROGRID_TERMS}.",
        "  Note:        not redistributed with LazyCIM; downloaded on first use.",
        "",
        "Natural Earth country outlines (lazycim.demo.natural_earth_countries)",
        f"  Source:      github.com/{_corpora.NATURAL_EARTH_REPO}",
        f"  Revision:    {_corpora.NATURAL_EARTH_REF[:12]} (v5.1.2)",
        f"  Licence:     {_corpora.NATURAL_EARTH_LICENSE}",
        f"  Attribution: {_corpora.NATURAL_EARTH_ATTRIBUTION}",
        "  Note:        drawn under maps by lazycim.viz; downloaded on first use.",
        "",
        "Svedala grid and Network Code model (lazycim.demo.load_svedala)",
        f"  Source:      github.com/{_corpora.SVEDALA_REPO}",
        f"  Revision:    {_corpora.SVEDALA_REF[:12]}",
        f"  Licence:     {_corpora.SVEDALA_LICENSE}",
        f"               {_corpora.SVEDALA_LICENSE_URL}",
        f"  Attribution: {_corpora.SVEDALA_ATTRIBUTION}",
        f"  Terms:       {_corpora.SVEDALA_TERMS}.",
        "  Note:        share-alike. Not redistributed with LazyCIM; downloaded",
        "               on first use.",
        "",
        "ENTSO-E CGMES RDFS profiles",
        f"  Source:      github.com/{_corpora.CGMES_REPO}",
        f"  Revision:    {_corpora.CGMES_REF[:12]}",
        f"  Licence:     {_corpora.CGMES_LICENSE}",
        f"  Profiles:    {len(_corpora.CGMES_DEMO_FILES)}, including Operation",
        "",
        "ENTSO-E Network Code profiles and DX-PROF descriptors",
        f"  Source:      github.com/{_corpora.CGMES_REPO}",
        f"  Revision:    {_corpora.CGMES_REF[:12]}",
        f"  Licence:     {_corpora.CGMES_LICENSE}",
        f"  Profiles:    {len(_corpora.NCP_RDFS_FILES)}",
        "",
        f"Cache:         {directory}",
        "  Move it with LAZYCIM_DATA_DIR; set LAZYCIM_DOWNLOAD=0 to use only",
        "  what is already cached.",
    ]
    return "\n".join(lines)


def _main() -> None:
    """Fill the cache and report what landed, for CI and offline preparation."""
    nordic44_files()
    microgrid_files()
    cgmes_profile_files()
    svedala_files()
    natural_earth_countries()
    _with_hint(_corpora.ncp_rdfs_files)
    _with_hint(_corpora.profile_descriptor_files)
    print(describe())


if __name__ == "__main__":
    _main()
