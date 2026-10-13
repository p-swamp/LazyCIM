"""A commit is one update request on a backend that can take a change set.

One request means one round trip and, on a store that runs each request as a
transaction, no reader ever sees half a commit. The store must end the same as
when each run of additions and removals is sent on its own.
"""

from rdflib import Dataset, URIRef

from lazycim import CIMRepository

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import CIM, add_sample_ontology, sample_cim_graph
from ..fixtures.named_graphs import DatasetSparqlBackend

LINE_URI = "http://grid/Line_1"
TERM_2_URI = "http://grid/Term_2"


def change_everything(repo: CIMRepository) -> None:
    """Create, modify and delete in one commit."""
    repo.L.ACLineSegment(name="NEW LINE", mRID="NEW-LINE")
    line = repo.from_uri(LINE_URI)
    line.r = 0.09
    line.name = "RENAMED"
    repo.from_uri(TERM_2_URI).delete()
    repo.commit()


def dataset_backend() -> DatasetSparqlBackend:
    dataset = Dataset()
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    for triple in graph:
        dataset.default_graph.add(triple)
    return DatasetSparqlBackend(dataset)


def test_a_commit_is_one_update_request():
    backend = dataset_backend()
    repo = CIMRepository(backend, default_namespace=CIM)

    change_everything(repo)

    assert len(backend.updates) == 1


def test_one_request_leaves_the_store_as_separate_calls_do():
    backend = dataset_backend()
    change_everything(CIMRepository(backend, default_namespace=CIM))

    graph = sample_cim_graph()
    add_sample_ontology(graph)
    store = RecordingRDFStore(graph)
    change_everything(CIMRepository(store, default_namespace=CIM))

    def without_new_line(triples):
        # The created object gets a fresh IRI in each repository.
        new = {s for s, p, o in triples if str(o) == "NEW-LINE"}
        return {(s, p, o) for s, p, o in triples if s not in new}

    assert without_new_line(backend.dataset.default_graph) == without_new_line(
        store.graph
    )
    assert any(str(o) == "NEW-LINE" for o in backend.dataset.default_graph.objects())


def test_a_commit_with_nothing_pending_sends_nothing():
    backend = dataset_backend()
    repo = CIMRepository(backend, default_namespace=CIM)

    repo.commit()

    assert backend.updates == []


def test_a_deleted_object_leaves_no_statement_behind():
    backend = dataset_backend()
    change_everything(CIMRepository(backend, default_namespace=CIM))

    assert not set(
        backend.dataset.default_graph.triples((URIRef(TERM_2_URI), None, None))
    )
