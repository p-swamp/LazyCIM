"""A repository with no graph layout says so once it writes to a store with named graphs.

Without ``graphs=``, changes go to the default graph. On a store that keeps its
data in named graphs that leaves the old value where it was, beside the new
one, so the first commit says so, once, and names the setting that fixes it.
A store without named graphs is not bothered.
"""

import warnings

import pytest

from lazycim import CIMRepository, L, NamedGraphWarning

from ..conftest import RecordingRDFStore
from ..fixtures.cgmes_mini import CIM
from ..fixtures.graphs import add_sample_ontology, sample_cim_graph
from ..fixtures.named_graphs import DatasetSparqlBackend, cgmes_dataset


def flip(repo: CIMRepository) -> None:
    breaker = repo.query(L.Breakers).first()
    breaker.open = not breaker.open
    repo.commit()


def test_writing_to_a_store_with_named_graphs_and_no_layout_warns_once():
    repo = CIMRepository(
        DatasetSparqlBackend(cgmes_dataset(union=True)), default_namespace=CIM
    )

    with pytest.warns(NamedGraphWarning, match="graphs=") as caught:
        flip(repo)
    with warnings.catch_warnings():
        warnings.simplefilter("error", NamedGraphWarning)
        flip(repo)

    [warning] = [w for w in caught if w.category is NamedGraphWarning]
    assert "cgmes:" in str(warning.message)  # one of the store's graphs


def test_writing_with_a_layout_does_not_warn():
    repo = CIMRepository(
        DatasetSparqlBackend(cgmes_dataset(union=True)),
        default_namespace=CIM,
        graphs="discover",
    )

    with warnings.catch_warnings():
        warnings.simplefilter("error", NamedGraphWarning)
        flip(repo)


def test_a_store_without_named_graphs_is_not_bothered():
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    repo = CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)
    line = repo.from_uri("http://grid/Line_1")
    line.r = 0.07

    with warnings.catch_warnings():
        warnings.simplefilter("error", NamedGraphWarning)
        repo.commit()
