"""commit() returns a Revision; pending_changeset() previews it without writing."""

import pytest
from rdflib import Dataset, Literal, URIRef

from lazycim import CIMRepository, GraphLayout, L
from lazycim._rdf import Term
from lazycim.constants import (
    CIMS_STEREOTYPE,
    RDF_TYPE,
    RDFS_DOMAIN,
    RDFS_RANGE,
    UML_ENUMERATION,
)
from lazycim.history import ChangeSet, quad

from ..fixtures.cgmes_mini import CIM
from ..fixtures.graphs import add_sample_ontology, sample_cim_graph
from ..fixtures.named_graphs import (
    DatasetSparqlBackend,
    cgmes_dataset,
    model_graph,
    oxigraph_copy,
)

DATA = {k: model_graph(k) for k in ("EQ", "SSH", "TP")}
LAYOUT = GraphLayout(model=DATA, schema={k: f"cgmes:schema:{k}" for k in DATA})


@pytest.fixture(params=["rdflib-union", "rdflib", "oxigraph"])
def backend(request):
    dataset = cgmes_dataset(union=request.param == "rdflib-union")
    if request.param == "oxigraph":
        pytest.importorskip("pyoxigraph", reason="needs the 'oxigraph' extra")
        return oxigraph_copy(dataset)
    return DatasetSparqlBackend(dataset)


def make(backend, **options) -> CIMRepository:
    return CIMRepository(backend, default_namespace=CIM, graphs=LAYOUT, **options)


def data_quads(backend) -> set:
    values = " ".join(f"<{g}>" for g in DATA.values())
    rows = backend.execute(
        f"SELECT ?s ?p ?o ?g WHERE {{ VALUES ?g {{ {values} }} GRAPH ?g {{ ?s ?p ?o }} }}"
    )["results"]["bindings"]
    return {
        (
            r["s"]["value"],
            r["p"]["value"],
            Term.from_binding(r["o"]).to_rdflib(),
            r["g"]["value"],
        )
        for r in rows
    }


def modify(repo):
    repo.query(L.Breakers).first().open = True


def create(repo):
    repo.L.Breaker(name="BRK-2", open=True)


def delete(repo):
    repo.query(L.Breakers).first().delete()


def mixed(repo):
    breaker = repo.query(L.Breakers).first()
    repo.L.Terminal(name="T-NEW", ConductingEquipment=breaker)
    breaker.delete()


@pytest.mark.parametrize("scenario", [modify, create, delete, mixed])
def test_pending_changeset_is_what_the_commit_then_does_to_the_store(backend, scenario):
    repo = make(backend)
    scenario(repo)
    before = data_quads(backend)

    pending = repo.pending_changeset()
    repo.commit()

    after = data_quads(backend)
    added = {q for d in pending.deltas.values() for q in d.added}
    removed = {q for d in pending.deltas.values() for q in d.removed}
    assert added | removed
    assert (added, removed) == (after - before, before - after)


def test_pending_changeset_changes_nothing():
    backend = DatasetSparqlBackend(cgmes_dataset(union=False))
    repo = make(backend)
    breaker = repo.query(L.Breakers).first()
    breaker.open = True
    repo.L.Breaker(name="BRK-2")
    other = repo.query(L.Terminals).first()
    other.delete()
    cache, values = dict(repo.object_cache), dict(breaker._values_by_predicate)
    status = repo.status()

    repo.pending_changeset()

    assert repo.object_cache == cache
    assert breaker._values_by_predicate == values
    assert repo.status().modified == status.modified
    assert [o.uri for o in repo.status().deleted] == [other.uri]
    assert backend.updates == []


def test_nothing_pending_is_an_empty_change_set_and_no_query():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))

    assert repo.pending_changeset() == ChangeSet({})
    assert repo.stats.by_kind["history"] == 0


def test_without_a_layout_the_change_set_has_the_default_profile():
    dataset = Dataset()
    graph = sample_cim_graph()
    add_sample_ontology(graph)
    for triple in graph:
        dataset.default_graph.add(triple)
    repo = CIMRepository(DatasetSparqlBackend(dataset), default_namespace=CIM)
    repo.from_uri("http://grid/Line_1").name = "RENAMED"

    assert repo.pending_changeset().profiles() == ("DEFAULT",)


BREAKER_MRID = "4a000000-0000-4000-8000-000000000001"
STORED_BREAKER = f"urn:cim#_{BREAKER_MRID}"


def test_describe_reads_loaded_and_deleted_objects_without_a_query():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))
    breaker = repo.query(L.Breakers).first()
    breaker.delete()
    repo._uncache(breaker)
    before = repo.stats.by_kind["history"]

    found = repo._describe([breaker.uri], ChangeSet({}), query=True)

    assert found == {breaker.uri: (BREAKER_MRID, "Breaker")}
    assert repo.stats.by_kind["history"] == before


def test_describe_reads_new_objects_from_the_change_set_and_others_from_the_store():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))
    new = "urn:uuid:fresh"
    cs = ChangeSet.from_quads(
        [
            quad(new, RDF_TYPE, f"{CIM}Breaker", DATA["EQ"]),
            quad(new, f"{CIM}IdentifiedObject.mRID", Literal("fresh-1"), DATA["EQ"]),
        ],
        [],
        LAYOUT,
    )

    found = repo._describe([new, STORED_BREAKER, "urn:uuid:nowhere"], cs, query=True)

    assert found == {
        new: ("fresh-1", "Breaker"),
        STORED_BREAKER: (BREAKER_MRID, "Breaker"),
        "urn:uuid:nowhere": ("nowhere", "Unknown"),
    }
    assert repo.stats.by_kind["history"] == 1


def test_describe_without_query_falls_back():
    repo = make(DatasetSparqlBackend(cgmes_dataset(union=False)))

    assert repo._describe([STORED_BREAKER], ChangeSet({}), query=False) == {
        STORED_BREAKER: (BREAKER_MRID, "Unknown")
    }
    assert repo.stats.by_kind["history"] == 0


def test_a_predicate_ranging_over_an_enumeration_is_one():
    dataset = cgmes_dataset(union=False)
    schema = dataset.graph(URIRef("cgmes:schema:EQ"))
    phases = URIRef(f"{CIM}Terminal.phases")
    schema.add(
        (URIRef(f"{CIM}PhaseCode"), URIRef(CIMS_STEREOTYPE), URIRef(UML_ENUMERATION))
    )
    schema.add((phases, URIRef(RDFS_DOMAIN), URIRef(f"{CIM}Terminal")))
    schema.add((phases, URIRef(RDFS_RANGE), URIRef(f"{CIM}PhaseCode")))
    repo = make(DatasetSparqlBackend(dataset))
    repo.query(L.Terminals).first()  # reads the Terminal vocabulary

    assert repo._known_enumeration(str(phases)) is False  # not asked yet
    assert repo._is_enumeration(str(phases)) is True
    assert repo._known_enumeration(str(phases)) is True
    assert repo._is_enumeration(f"{CIM}Terminal.ConductingEquipment") is False
    assert repo._is_enumeration(str(phases)) is True  # memoized
