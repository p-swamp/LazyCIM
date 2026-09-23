"""Fixtures for the integration tier, which runs against real CGMES corpora.

The corpora are downloaded on demand (see ``tests/fixtures/corpora.py``) and
parsed once per session, because parsing ~4 MB of RDF costs a few seconds.
Every fixture here skips rather than fails when a corpus cannot be obtained,
so the tier degrades gracefully offline.
"""

from __future__ import annotations

import pytest

from lazycim import CIMRepository

from ..conftest import RecordingRDFStore
from ..fixtures.corpora import CorpusUnavailable, cgmes_rdfs_files, nordic44_files

CIM = "http://iec.ch/TC57/CIM100#"

#: Marks the whole tier, so `pytest -m "not integration"` skips it.
pytestmark = pytest.mark.integration


@pytest.fixture(scope="session")
def nordic44_backend():
    """The Nordic44 model loaded through the shipped kgraphpy backend.

    This is the only fixture that exercises RdflibGraphBackend against real
    CIM/XML; the rest of the suite drives the repository through its own store.
    """
    pytest.importorskip("kgraphpy", reason="needs the 'kgraphpy' extra")
    from lazycim import RdflibGraphBackend

    try:
        files = nordic44_files()
    except CorpusUnavailable as error:
        pytest.skip(f"Nordic44 corpus unavailable: {error}")

    return RdflibGraphBackend("nordic44", files=[str(path) for path in files])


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
