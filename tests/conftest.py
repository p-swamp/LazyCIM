"""Shared fixtures for the LazyCIM test suite.

Every test drives the repository through :class:`RecordingRDFStore`, a single
rdflib-backed double that speaks the SPARQL-JSON contract and records how much
work the repository asked of it. Counting queries here rather than in the
library keeps the performance assertions independent of any instrumentation the
library itself grows.
"""

from __future__ import annotations

import functools
import os
import signal
import sys
import time
import types
import warnings
from pathlib import Path
from typing import Any

import pytest
from loguru import logger
from rdflib import Graph, URIRef

import lazycim
from lazycim import CIMRepository
from lazycim.backends.memory import InMemoryGraphBackend

from ._mutation_order import (
    HANG_SECONDS,
    function_key,
    hang_guard,
    load_durations,
    load_killers,
    mutant_under_test,
    read_cap,
    record_capped,
    record_killer,
    record_timing,
    select,
)
from .fixtures.graphs import (
    CIM,
    add_sample_ontology,
    add_write_instances,
    sample_cim_graph,
    synthetic_cim_graph,
    to_term,
    topology_graph,
    write_ontology_graph,
)


class RecordingRDFStore(InMemoryGraphBackend):
    """The shipped in-memory backend, plus counters for what was asked of it.

    Subclassing rather than reimplementing means every test in this suite is
    also a conformance test for InMemoryGraphBackend. Counting here rather than
    inside the library keeps the performance assertions independent of any
    instrumentation the library itself grows.
    """

    def __init__(self, graph: Graph | None = None) -> None:
        super().__init__("recording", graph=graph if graph is not None else Graph())
        self.query_count = 0
        self.queries: list[str] = []
        self.write_calls = 0
        self.triples_written = 0
        self.triples_removed = 0

    # ------------------------------------------------------------------
    # Reads
    # ------------------------------------------------------------------

    def execute(self, query: str) -> dict[str, Any]:
        self.query_count += 1
        self.queries.append(query)
        return super().execute(query)

    # ------------------------------------------------------------------
    # Writes
    #
    # Only the counters live here; the writing itself is the backend's. The
    # batch methods count one call regardless of size, which is what the
    # repository's round-trip assertions are about, so they must not delegate
    # to the single-triple methods and count twice.
    # ------------------------------------------------------------------

    def add_triple(self, subject: str, predicate: str, obj: Any) -> None:
        self.write_calls += 1
        self.triples_written += 1
        super().add_triple(subject, predicate, obj)

    def remove_triple(
        self,
        subject: str | None,
        predicate: str | None = None,
        obj: Any = None,
    ) -> None:
        self.write_calls += 1
        self.triples_removed += 1
        super().remove_triple(subject, predicate, obj)

    def add_triples(self, triples) -> None:
        """Batch insert. Counts as one write call regardless of triple count."""
        self.write_calls += 1
        for subject, predicate, obj in triples:
            self.triples_written += 1
            super().add_triple(subject, predicate, obj)

    def remove_triples(self, patterns) -> None:
        """Batch removal. Counts as one write call regardless of pattern count."""
        self.write_calls += 1
        for subject, predicate, obj in patterns:
            self.triples_removed += 1
            super().remove_triple(subject, predicate, obj)

    # ------------------------------------------------------------------
    # Test helpers
    # ------------------------------------------------------------------

    def reset_counts(self) -> None:
        """Zero every counter, so a test can measure one operation in isolation."""
        self.query_count = 0
        self.queries.clear()
        self.write_calls = 0
        self.triples_written = 0
        self.triples_removed = 0


class FakeClock:
    """A clock the test moves by hand, so expiry is tested without sleeping."""

    def __init__(self, start: float = 1000.0) -> None:
        self.now = start

    def __call__(self) -> float:
        return self.now

    def advance(self, seconds: float) -> None:
        self.now += seconds


def set_literal(store: InMemoryGraphBackend, uri: str, predicate: str, value) -> None:
    """Change one value behind the repository's back, as another writer would."""
    store.graph.set((URIRef(uri), URIRef(predicate), to_term(value)))


_LAZYCIM_DIR = Path(lazycim.__file__).parent


# Hooks for mutation testing; tests/_mutation_order.py says what they do. They
# are inert unless mutmut has set MUTANT_UNDER_TEST to a mutant's name. mutmut
# runs pytest from mutants/, where it keeps the stats file and where capped.txt
# and timings.tsv are written.
_MUTMUT_STATS = Path("mutmut-stats.json")
_MUTMUT_CAPPED = Path("capped.txt")
_MUTMUT_TIMINGS = Path("timings.tsv")
_MUTMUT_KILLERS = Path("killers.tsv")


@functools.cache
def _test_durations() -> dict[str, float]:
    return load_durations(_MUTMUT_STATS)


_started: list[float] = []


def pytest_configure(config: pytest.Config) -> None:
    # Warm the cache while mutmut's fork server is still importing, so that the
    # forked workers do not each parse an 18 MB file.
    if "MUTANT_UNDER_TEST" in os.environ:
        _test_durations()
    _started[:] = [time.monotonic()]


def pytest_sessionfinish(session: pytest.Session) -> None:
    mutant = mutant_under_test(os.environ)
    if mutant is None or not _started:
        return
    # A forked worker's CPU clock starts at zero, so this is the mutant's own.
    record_timing(
        _MUTMUT_TIMINGS,
        mutant,
        cpu=time.process_time(),
        wall=time.monotonic() - _started[0],
        tests=session.testscollected,
    )


def pytest_collection_modifyitems(
    config: pytest.Config, items: list[pytest.Item]
) -> None:
    mutant = mutant_under_test(os.environ)
    if mutant is None:
        return
    # Read again for every mutant: the other workers add to it as they go.
    killers = load_killers(_MUTMUT_KILLERS).get(function_key(mutant), [])
    kept, dropped, truncated = select(
        items, mutant, _test_durations(), read_cap(os.environ), killers
    )
    items[:] = kept
    if dropped:
        config.hook.pytest_deselected(items=dropped)
    if truncated:
        record_capped(_MUTMUT_CAPPED, mutant)


def pytest_runtest_logreport(report: pytest.TestReport) -> None:
    mutant = mutant_under_test(os.environ)
    if mutant is not None and report.failed:
        record_killer(_MUTMUT_KILLERS, mutant, report.nodeid)


def _guarded_by_mutation_timeout() -> bool:
    return mutant_under_test(os.environ) is not None and hasattr(signal, "SIGALRM")


# A mutant in the code every fixture builds a repository with hangs in setup,
# not in the test body, so all three phases are guarded.
@pytest.hookimpl(wrapper=True)
def pytest_runtest_setup(item: pytest.Item):
    if not _guarded_by_mutation_timeout():
        return (yield)
    with hang_guard(HANG_SECONDS):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_call(item: pytest.Item):
    if not _guarded_by_mutation_timeout():
        return (yield)
    with hang_guard(HANG_SECONDS):
        return (yield)


@pytest.hookimpl(wrapper=True)
def pytest_runtest_teardown(item: pytest.Item):
    if not _guarded_by_mutation_timeout():
        return (yield)
    with hang_guard(HANG_SECONDS):
        return (yield)


def reported_outside_lazycim(warning: warnings.WarningMessage) -> bool:
    """Whether a warning names a frame outside the library, as a user needs.

    Not compared with the test's own file: under mutation testing, mutmut's
    trampoline sits between the library and whoever called it.
    """
    return not Path(warning.filename).is_relative_to(_LAZYCIM_DIR)


class LogCapture:
    """The loguru records emitted while a test runs, TRACE and above."""

    def __init__(self) -> None:
        self.records: list[dict[str, Any]] = []

    def messages(self, level: str) -> list[str]:
        """The messages logged at exactly ``level``, in order."""
        return [r["message"] for r in self.records if r["level"].name == level]

    def clear(self) -> None:
        self.records.clear()


@pytest.fixture
def captured_logs():
    """Capture loguru output, so log messages can be asserted like any result."""
    capture = LogCapture()
    sink_id = logger.add(
        lambda message: capture.records.append(message.record), level="TRACE"
    )
    try:
        yield capture
    finally:
        logger.remove(sink_id)


@pytest.fixture
def cimgraph_stub(monkeypatch):
    """Install a minimal ``cimgraph.databases.rdflib`` in place of the real one.

    CIMGraph is an optional extra the unit tier does not install, and the
    backends only need its ``RDFlibConnection`` to hold their graph.
    """

    class RDFlibConnection:
        def __init__(self) -> None:
            self.connection_obj = None

    module = types.ModuleType("cimgraph.databases.rdflib")
    module.RDFlibConnection = RDFlibConnection
    monkeypatch.setitem(sys.modules, "cimgraph", types.ModuleType("cimgraph"))
    monkeypatch.setitem(
        sys.modules, "cimgraph.databases", types.ModuleType("cimgraph.databases")
    )
    monkeypatch.setitem(sys.modules, "cimgraph.databases.rdflib", module)
    return RDFlibConnection


# ======================================================
# Environment and time
# ======================================================


@pytest.fixture(autouse=True)
def _no_cache_ttl_from_environment(monkeypatch):
    """A developer's LAZYCIM_CACHE_TTL must not change what the suite asserts."""
    monkeypatch.delenv("LAZYCIM_CACHE_TTL", raising=False)


@pytest.fixture
def clock() -> FakeClock:
    """A hand-driven clock, passed to a repository as ``clock=``."""
    return FakeClock()


# ======================================================
# Store fixtures
# ======================================================


@pytest.fixture
def make_store():
    """Factory building a :class:`RecordingRDFStore` over an arbitrary graph."""

    def _make(graph: Graph | None = None) -> RecordingRDFStore:
        return RecordingRDFStore(graph)

    return _make


@pytest.fixture
def sample_repository() -> tuple[CIMRepository, RecordingRDFStore]:
    """Repository over the sample line/terminal/location model, no ontology."""
    store = RecordingRDFStore(sample_cim_graph())
    return CIMRepository(store), store


@pytest.fixture
def sample_repository_with_ontology() -> tuple[CIMRepository, RecordingRDFStore]:
    """Repository over the sample model with its RDFS ontology declared."""
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    store = RecordingRDFStore(graph)
    return CIMRepository(store), store


@pytest.fixture
def topology_repository() -> tuple[CIMRepository, RecordingRDFStore]:
    """Repository containing a topology with three connectivity nodes."""
    store = RecordingRDFStore(topology_graph())
    return CIMRepository(store), store


@pytest.fixture
def write_repository() -> tuple[CIMRepository, RecordingRDFStore]:
    """Repository with a declared ontology and a default namespace, ready to write."""
    graph = write_ontology_graph()
    add_write_instances(graph)
    store = RecordingRDFStore(graph)
    return CIMRepository(store, default_namespace=CIM), store


@pytest.fixture
def synthetic_repository():
    """Factory for a repository over a synthetic model of a chosen size.

    Used by the performance tier, which asserts the same operation costs the
    same number of queries at two very different graph sizes.
    """

    def _make(
        n_lines: int, *, with_ontology: bool = True, **repo_kwargs: Any
    ) -> tuple[CIMRepository, RecordingRDFStore]:
        store = RecordingRDFStore(
            synthetic_cim_graph(n_lines, with_ontology=with_ontology)
        )
        repo = CIMRepository(store, **repo_kwargs)
        return repo, store

    return _make
