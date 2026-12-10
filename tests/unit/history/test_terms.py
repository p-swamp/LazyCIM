"""Spec open question 5: do quads read back from a store equal those _placed() makes?

Placed objects compare equal to read objects after `to_term` (placed side) and
`Term.to_rdflib()` (read side, `_query(..., terms=True)`) on every store for
canonical spellings. Oxigraph canonicalizes typed literals, so presence must be
asked by VALUES row index, never by comparing the terms a store returns.
"""

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import XSD

from lazycim import CIMRepository, GraphLayout
from lazycim._rdf import Term, to_sparql, to_term
from lazycim.stats import QUERY_KINDS

from ...fixtures.cgmes_mini import CIM
from ...fixtures.named_graphs import (
    DatasetSparqlBackend,
    cgmes_dataset,
    model_graph,
    oxigraph_copy,
)

G = model_graph("SSH")
S = "urn:uuid:term-probe"
P = f"{CIM}IdentifiedObject.description"
NON_CANONICAL = Literal("0.050", datatype=XSD.double, normalize=False)


@pytest.fixture(params=["rdflib", "oxigraph"])
def store(request):
    dataset = cgmes_dataset(union=False)
    if request.param == "rdflib":
        return "rdflib", DatasetSparqlBackend(dataset)
    pytest.importorskip("pyoxigraph", reason="needs the 'oxigraph' extra")
    return "oxigraph", oxigraph_copy(dataset)


def read_back(backend, value) -> list:
    backend.update(
        f"INSERT DATA {{ GRAPH <{G}> {{ <{S}> <{P}> {to_sparql(value)} }} }}"
    )
    repo = CIMRepository(backend, default_namespace=CIM, graphs=GraphLayout({"SSH": G}))
    rows = repo._query(
        f"SELECT ?o WHERE {{ GRAPH <{G}> {{ <{S}> <{P}> ?o }} }}",
        kind="history",
        terms=True,
        scope="named",
    )
    return [row["o"] for row in rows]


def test_history_is_a_query_kind():
    assert "history" in QUERY_KINDS


def test_rows_are_terms_only_when_asked(store):
    _name, backend = store
    (term,) = read_back(backend, Literal("x"))
    repo = CIMRepository(backend, default_namespace=CIM, graphs=GraphLayout({"SSH": G}))
    (plain,) = repo._query(
        f"SELECT ?o WHERE {{ GRAPH <{G}> {{ <{S}> <{P}> ?o }} }}", scope="named"
    )

    assert isinstance(term, Term)
    assert plain == {"o": "x"}


@pytest.mark.parametrize(
    "placed",
    [
        URIRef("urn:uuid:target"),
        f"{CIM}Breaker",  # rdf:type values are placed as str
        Literal("false"),
        Literal(True),
        Literal("hei", lang="nb"),
        Literal(0.05),
        Literal("2026-12-08T10:42:07Z", datatype=XSD.dateTime, normalize=False),
    ],
    ids=["iri", "str-iri", "plain", "boolean", "lang", "double", "datetime"],
)
def test_a_canonical_placed_object_reads_back_equal(store, placed):
    _name, backend = store

    assert [t.to_rdflib() for t in read_back(backend, placed)] == [to_term(placed)]


def test_a_non_canonical_literal_reads_back_as_the_store_spells_it(store):
    name, backend = store

    (term,) = read_back(backend, NON_CANONICAL)

    if name == "rdflib":
        assert term.to_rdflib() == NON_CANONICAL
    else:
        assert term.to_rdflib() == Literal("0.05", datatype=XSD.double)
        assert term.to_rdflib() != NON_CANONICAL


def test_a_values_row_index_finds_a_non_canonical_literal_on_every_store(store):
    _name, backend = store
    read_back(backend, NON_CANONICAL)

    rows = backend.execute(
        "SELECT ?i WHERE { VALUES (?i ?s ?p ?o ?g) { "
        f"(0 <{S}> <{P}> {NON_CANONICAL.n3()} <{G}>) "
        f'(1 <{S}> <{P}> "absent" <{G}>) '
        "} GRAPH ?g { ?s ?p ?o } }"
    )["results"]["bindings"]

    assert [int(row["i"]["value"]) for row in rows] == [0]
