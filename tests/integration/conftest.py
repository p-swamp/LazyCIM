"""Fixtures for the integration tier, which runs against real CGMES corpora.

The corpora are downloaded on demand (see ``tests/fixtures/corpora.py``) and
parsed once per session, because parsing ~4 MB of RDF costs a few seconds.
Every fixture here skips rather than fails when a corpus cannot be obtained,
so the tier degrades gracefully offline.
"""

from __future__ import annotations

import os
from dataclasses import dataclass
from uuid import uuid4

import pytest
from rdflib import BNode, Graph, Namespace

from lazycim import CIMRepository
from lazycim._corpora import NCP_SHACL_FILES

from ..conftest import RecordingRDFStore
from ..fixtures.corpora import (
    CorpusUnavailable,
    cgmes_rdfs_files,
    cgmes_shacl_file,
    ncp_shacl_file,
    nordic44_files,
    nordic44_profile_file,
    svedala_files,
    svedala_profile_files,
)

CIM = "http://iec.ch/TC57/CIM100#"

SH = Namespace("http://www.w3.org/ns/shacl#")

#: Marks the whole tier, so `pytest -m "not integration"` skips it.
pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def nordic44_backend():
    """The Nordic44 model loaded through the shipped kgraphpy backend.

    This is the only fixture that exercises KGraphPyBackend against real
    CIM/XML; the rest of the suite drives the repository through its own store.
    """
    pytest.importorskip("kgraphpy", reason="needs the 'kgraphpy' extra")
    from lazycim import KGraphPyBackend

    try:
        files = nordic44_files()
    except CorpusUnavailable as error:
        pytest.skip(f"Nordic44 corpus unavailable: {error}")

    return KGraphPyBackend("nordic44", files=[str(path) for path in files])


@pytest.fixture(scope="session")
def nordic44_graph(nordic44_backend):
    """The Nordic44 instance data with the CGMES RDFS profiles merged in."""
    try:
        profiles = cgmes_rdfs_files()
    except CorpusUnavailable as error:
        pytest.skip(f"CGMES RDFS profiles unavailable: {error}")

    graph = nordic44_backend.graph
    for path in profiles:
        graph.parse(str(path), format="xml")

    return graph


@pytest.fixture
def nordic44_repository(nordic44_graph):
    """A fresh repository over the shared graph, with counting instrumentation.

    The repository is per-test so caches never leak between tests, while the
    expensive graph parse stays session-scoped.
    """
    store = RecordingRDFStore(nordic44_graph)
    return CIMRepository(store, default_namespace=CIM), store


# ======================================================
# Svedala: a CGMES 3.0 grid with its Network Codes
# ======================================================


@pytest.fixture(scope="session")
def svedala_memory_backend():
    """Svedala and its vocabularies in the in-memory backend: the primary path."""
    from lazycim.backends.memory import InMemoryGraphBackend

    try:
        files, profiles = svedala_files(), svedala_profile_files()
    except CorpusUnavailable as error:
        pytest.skip(f"Svedala corpus unavailable: {error}")

    backend = InMemoryGraphBackend("svedala")
    backend.load(*files, format="xml")
    backend.load(*profiles, format="xml")
    return backend


@pytest.fixture(scope="session")
def svedala_kgraphpy_backend():
    """Svedala through the shipped kgraphpy backend, which also tracks its files."""
    pytest.importorskip("kgraphpy", reason="needs the 'kgraphpy' extra")
    from lazycim import KGraphPyBackend

    try:
        files, profiles = svedala_files(), svedala_profile_files()
    except CorpusUnavailable as error:
        pytest.skip(f"Svedala corpus unavailable: {error}")

    return KGraphPyBackend(
        "svedala",
        files=[str(path) for path in files],
        ontology=[str(path) for path in profiles],
    )


@pytest.fixture(params=["memory", "kgraphpy"])
def svedala_repository(request):
    """A fresh repository over Svedala, on each backend in turn.

    The graph is session-scoped and shared, so a test that edits it has to put
    it back; the repository, and with it every cache, is the test's own.
    """
    backend = request.getfixturevalue(f"svedala_{request.param}_backend")
    return CIMRepository(backend, default_namespace=CIM)


# ======================================================
# SHACL validation (KGVerifyPy)
# ======================================================


def _copy_with_namespaces(source: Graph) -> Graph:
    """Copy a graph, preserving its prefix bindings.

    KGVerifyPy decides whether a model uses the CGMES exception namespaces by
    looking up the ``cim`` prefix, so a copy that drops the bindings silently
    loses its datatype enrichment.
    """
    copy = Graph()
    for prefix, uri in source.namespace_manager.namespaces():
        copy.namespace_manager.bind(prefix, uri, override=True)
    copy += source
    return copy


@pytest.fixture(scope="session")
def shacl_context():
    """The CIM JSON-LD context used to type CIM/XML literals.

    CIM/XML carries no datatypes, so every literal parses as a plain string.
    SHACL constraints that do arithmetic then fail with a SPARQL type error,
    which is what this context exists to prevent.
    """
    pytest.importorskip("kgverifypy", reason="needs the 'validation' extra")
    from kgraphpy.jsonld_utilities import DEFAULT_CONTEXT_LINK, load_json_from_url

    try:
        # urlopen raises OSError subclasses (URLError included); a truncated or
        # non-JSON body surfaces as a ValueError from json/codecs.
        context = load_json_from_url(DEFAULT_CONTEXT_LINK)
    except (OSError, ValueError) as error:
        pytest.skip(f"CIM JSON-LD context unavailable: {error}")

    if not isinstance(context, dict) or "@context" not in context:
        pytest.skip("CIM JSON-LD context has an unexpected shape")

    return context


@pytest.fixture(scope="session")
def validate_against_shapes(shacl_context):
    """Return ``validate(data_graph, profile)`` running the KGVerifyPy pipeline."""
    pytest.importorskip("kgverifypy", reason="needs the 'validation' extra")
    from kgverifypy.validation_service import ShaclValidationService

    service = ShaclValidationService()
    shape_cache: dict[str, Graph] = {}

    def _shapes(profile: str) -> Graph:
        if profile not in shape_cache:
            try:
                path = cgmes_shacl_file(profile)
            except CorpusUnavailable as error:
                pytest.skip(f"CGMES SHACL shapes unavailable: {error}")
            graph = Graph()
            graph.parse(str(path), format="turtle")
            shape_cache[profile] = graph
        return shape_cache[profile]

    def _validate(data_graph: Graph, profile: str):
        prepared = _copy_with_namespaces(data_graph)
        service.prepare_data_for_validation(
            prepared, None, add_datatypes=True, context_data=shacl_context
        )
        return service.validate_graphs(prepared, _shapes(profile), None)

    return _validate


@dataclass(frozen=True)
class Verdict:
    """What KGVerifyPy said about a set of files against one set of shapes.

    ``violations`` holds one ``(focus node, path, constraint component,
    message)`` per result. The shape itself is left out on purpose: ENTSO-E's
    property shapes are mostly blank nodes, whose identity changes from one
    parse to the next, so they cannot be compared across two validations.
    """

    conforms: bool
    violations: frozenset[tuple[str, str, str, str]]


def _stable(term) -> str:
    return "_" if term is None or isinstance(term, BNode) else str(term)


@pytest.fixture(scope="session")
def verify_files(shacl_context):
    """Return ``verify(paths, shape_key)``, validating files as KGVerifyPy's user would.

    The files are loaded by KGVerifyPy's own ``DataHandler`` from disk, typed
    from the CIM JSON-LD context, then validated against one ENTSO-E shape set
    (a key of ``CGMES_SHACL_FILES`` or ``NCP_SHACL_FILES``).
    """
    pytest.importorskip("kgverifypy", reason="needs the 'validation' extra")
    from kgverifypy.data_handler import DataHandler
    from kgverifypy.validation_service import ShaclValidationService

    service = ShaclValidationService()
    shape_cache: dict[str, Graph] = {}

    def _shapes(key: str) -> Graph:
        if key not in shape_cache:
            fetch = ncp_shacl_file if key in NCP_SHACL_FILES else cgmes_shacl_file
            try:
                path = fetch(key)
            except CorpusUnavailable as error:
                pytest.skip(f"SHACL shapes unavailable: {error}")
            shapes = Graph()
            shapes.parse(str(path), format="turtle")
            shape_cache[key] = shapes
        return shape_cache[key]

    def _verify(paths, key: str) -> Verdict:
        handler = DataHandler()
        handler.set_data_files([str(path) for path in paths], "cimxml")
        handler.load_data_files()
        data = handler.data_graph
        service.prepare_data_for_validation(
            data, None, add_datatypes=True, context_data=shacl_context
        )
        result = service.validate_graphs(data, _shapes(key), None)
        report = result.results_graph
        violations = frozenset(
            (
                _stable(report.value(entry, SH.focusNode)),
                _stable(report.value(entry, SH.resultPath)),
                _stable(report.value(entry, SH.sourceConstraintComponent)),
                _stable(report.value(entry, SH.resultMessage)),
            )
            for entry in report.subjects(SH.resultSeverity, None)
        )
        return Verdict(bool(result.conforms), violations)

    return _verify


@pytest.fixture(scope="session")
def equipment_ontology():
    """The CGMES Equipment RDFS profile, kept separate from the instance data."""
    try:
        profiles = cgmes_rdfs_files()
    except CorpusUnavailable as error:
        pytest.skip(f"CGMES RDFS profiles unavailable: {error}")

    graph = Graph()
    for path in profiles:
        if "Equipment-AP" in path.name and "Boundary" not in path.name:
            graph.parse(str(path), format="xml")
    return graph


@pytest.fixture(scope="session")
def _equipment_instances():
    """The Nordic44 Equipment profile, parsed once."""
    pytest.importorskip("kgraphpy", reason="needs the 'kgraphpy' extra")
    from lazycim import KGraphPyBackend

    try:
        path = nordic44_profile_file("_EQ.xml")
    except CorpusUnavailable as error:
        pytest.skip(f"Nordic44 corpus unavailable: {error}")

    return KGraphPyBackend("nordic44-eq", files=[str(path)]).graph


@pytest.fixture
def equipment_model(_equipment_instances, equipment_ontology):
    """A writable Equipment model, plus a way to extract just its instance data.

    LazyCIM needs the ontology in the same graph to resolve and validate
    writes, but only the instance data should be handed to SHACL. Returns
    ``(repository, store, instance_data)`` where ``instance_data()`` yields a
    copy of the graph with the ontology triples subtracted -- so anything
    LazyCIM wrote is still there.
    """
    graph = _copy_with_namespaces(_equipment_instances)
    graph += equipment_ontology

    store = RecordingRDFStore(graph)
    repository = CIMRepository(store, default_namespace=CIM)

    def instance_data() -> Graph:
        data = _copy_with_namespaces(graph)
        data -= equipment_ontology
        return data

    return repository, store, instance_data


# ======================================================
# Fuseki: a throwaway TDB2 dataset
# ======================================================


@pytest.fixture(scope="session")
def fuseki_url():
    """The URL of a throwaway Fuseki TDB2 dataset, created here and deleted at teardown.

    The server is LAZYCIM_TEST_FUSEKI_URL, a server base URL such as
    http://127.0.0.1:3030 (not a dataset URL); else a container started here;
    else the tests skip. The server must accept admin / fuseki.ADMIN_PASSWORD,
    as the CI container and the one started here do.

    On both paths a uniquely named dataset `lazycim-test-<8 hex>` is created
    through the admin API, so the tests never touch a dataset they did not
    create. Per-test `DROP ALL` resets are allowed ONLY on this dataset.
    """
    from ..fixtures import fuseki

    name = f"lazycim-test-{uuid4().hex[:8]}"
    base = os.environ.get("LAZYCIM_TEST_FUSEKI_URL", "").rstrip("/")
    container = None
    if not base:
        try:
            container, base = fuseki.start_container()
        except fuseki.FusekiUnavailable as error:
            pytest.skip(f"no LAZYCIM_TEST_FUSEKI_URL and no usable Docker: {error}")
    try:
        fuseki.wait_until_up(base)
        url = fuseki.create_tdb2_dataset(base, name)
        try:
            yield url
        finally:
            fuseki.delete_dataset(base, name)
    finally:
        if container is not None:
            fuseki.stop_container(container)
