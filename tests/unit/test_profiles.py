"""Which CGMES profile declares which predicate, read from files or from the store.

A property in CGMES RDFS names no profile of its own: it belongs to whichever
vocabulary document declares it. Once vocabularies are merged into one graph
that is lost, so the store can only answer if each vocabulary sits in a named
graph of its own; the local files always can.
"""

from rdflib import Dataset, Graph, URIRef

from lazycim import CIMRepository
from lazycim.backends.memory import InMemoryGraphBackend
from lazycim.export import (
    DEFAULT_PRECEDENCE,
    ProfileIndex,
    SourceFile,
    vocabulary_source,
)

from ..conftest import RecordingRDFStore
from ..fixtures.cgmes_mini import (
    CIM,
    EQ_PROFILE,
    SSH_PROFILE,
    TP_PROFILE,
    VOCABULARY_FILES,
)
from ..fixtures.graphs import sample_cim_graph, vocabulary_dataset


def cim(name: str) -> URIRef:
    return URIRef(f"{CIM}{name}")


# ======================================================
# The in-memory backend over a dataset
# ======================================================


def test_the_in_memory_backend_answers_graph_patterns_over_a_dataset():
    """Named graphs need no backend support: rdflib's Dataset is a Graph."""
    dataset = vocabulary_dataset(sample_cim_graph(), VOCABULARY_FILES)
    backend = InMemoryGraphBackend("vocabularies", graph=dataset)

    named = backend.execute("SELECT DISTINCT ?g WHERE { GRAPH ?g { ?s ?p ?o } }")[
        "results"
    ]["bindings"]
    plain = backend.execute(
        "SELECT ?name WHERE { <http://grid/Line_1> "
        "<http://iec.ch/TC57/CIM100#IdentifiedObject.name> ?name }"
    )["results"]["bindings"]

    assert len(named) == len(VOCABULARY_FILES)
    assert plain[0]["name"]["value"] == "LINE-NIDAROS-STJORDAL"


# ======================================================
# From files
# ======================================================


def test_a_vocabulary_source_names_its_profile():
    source = vocabulary_source(VOCABULARY_FILES[1])

    assert isinstance(source, SourceFile)
    assert source.kind == "vocabulary"
    assert source.keyword == "SSH"
    assert source.profiles == frozenset({SSH_PROFILE})


def test_a_predicate_belongs_to_every_vocabulary_declaring_it():
    index = ProfileIndex.from_files(*VOCABULARY_FILES)

    assert index.profiles_of_predicate(cim("IdentifiedObject.name")) == {
        EQ_PROFILE,
        TP_PROFILE,
    }
    assert index.profiles_of_predicate(cim("Equipment.inService")) == {SSH_PROFILE}


def test_from_files_matches_from_sources():
    from_files = ProfileIndex.from_files(*VOCABULARY_FILES)
    from_sources = ProfileIndex.from_sources(
        vocabulary_source(path) for path in VOCABULARY_FILES
    )

    predicate = cim("ACLineSegment.r")
    assert from_files.profiles_of_predicate(
        predicate
    ) == from_sources.profiles_of_predicate(predicate)
    assert from_files.keyword(EQ_PROFILE) == "EQ"


def test_equipment_comes_first_in_the_default_precedence():
    """Equipment is where CGMES establishes what an object is."""
    assert DEFAULT_PRECEDENCE[0] == "EQ"


# ======================================================
# From the store
# ======================================================


def test_an_index_is_read_from_one_named_graph_per_profile_in_the_store():
    dataset = vocabulary_dataset(sample_cim_graph(), VOCABULARY_FILES)
    repo = CIMRepository(RecordingRDFStore(dataset))

    index = ProfileIndex.from_store(repo)

    assert index.keyword(SSH_PROFILE) == "SSH"
    assert index.profiles_of_predicate(cim("Equipment.inService")) == {SSH_PROFILE}
    assert index.profiles_of_predicate(cim("IdentifiedObject.name")) == {
        EQ_PROFILE,
        TP_PROFILE,
    }
    assert index.profiles_of_class(cim("TopologicalNode")) == {TP_PROFILE}


def test_the_store_index_matches_the_file_index():
    dataset = vocabulary_dataset(sample_cim_graph(), VOCABULARY_FILES)
    from_store = ProfileIndex.from_store(CIMRepository(RecordingRDFStore(dataset)))
    from_files = ProfileIndex.from_files(*VOCABULARY_FILES)

    for predicate in ("ACLineSegment.r", "Terminal.TopologicalNode", "Switch.open"):
        assert from_store.profiles_of_predicate(
            cim(predicate)
        ) == from_files.profiles_of_predicate(cim(predicate))
    assert from_store.most_specific(
        [cim("ACLineSegment")], SSH_PROFILE
    ) == from_files.most_specific([cim("ACLineSegment")], SSH_PROFILE)


def test_a_store_that_cannot_answer_graph_patterns_yields_an_empty_index():
    """rdflib over a plain Graph raises on GRAPH ?g; that means "no vocabularies"."""
    repo = CIMRepository(RecordingRDFStore(Graph()))

    assert not ProfileIndex.from_store(repo)


def test_a_store_that_merged_its_vocabularies_yields_an_empty_index():
    """Merged into the default graph, no term says which vocabulary declared it."""
    dataset = Dataset(default_union=True)
    for triple in sample_cim_graph():
        dataset.add(triple)
    for path in VOCABULARY_FILES:
        dataset.default_graph.parse(path, format="xml")
    repo = CIMRepository(RecordingRDFStore(dataset))

    index = ProfileIndex.from_store(repo)

    assert index.profiles_of_predicate(cim("Equipment.inService")) == frozenset()
    assert not index


def test_reading_the_index_from_the_store_costs_two_ontology_queries():
    dataset = vocabulary_dataset(sample_cim_graph(), VOCABULARY_FILES)
    repo = CIMRepository(RecordingRDFStore(dataset))
    repo.graphs  # without a layout: whether the store keeps a history, asked once

    with repo.measure() as work:
        ProfileIndex.from_store(repo)

    assert work.queries == 2
    assert work.by_kind["ontology"] == 2


def test_a_store_without_vocabulary_graphs_costs_one_query():
    repo = CIMRepository(RecordingRDFStore(Dataset(default_union=True)))
    repo.graphs  # without a layout: whether the store keeps a history, asked once

    with repo.measure() as work:
        ProfileIndex.from_store(repo)

    assert work.queries == 1


def test_an_index_with_vocabularies_is_truthy():
    assert ProfileIndex.from_files(*VOCABULARY_FILES)
    assert not ProfileIndex({}, {}, {})


def test_a_dataset_keeps_the_instance_data_in_the_default_graph():
    """Guards the fixture: vocabularies must not leak into the default graph."""
    dataset = vocabulary_dataset(sample_cim_graph(), VOCABULARY_FILES)

    assert isinstance(dataset, Dataset)
    assert (URIRef("http://grid/Line_1"), None, None) in dataset.default_graph
    assert (cim("Equipment.inService"), None, None) not in dataset.default_graph
