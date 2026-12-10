"""What the history design asks of a store, proven on Fuseki/TDB2 and Oxigraph.

One apply() is one request; one update request is one transaction; and an
update whose every operation carries the same head guard applies all-or-nothing
(spec §5.2, open question 2). The Oxigraph run needs no Docker; the Fuseki run
needs a server at LAZYCIM_TEST_FUSEKI_URL or a local Docker, and skips
otherwise. It runs on a throwaway dataset that the `fuseki_url` fixture
created, which is the only Fuseki dataset `DROP ALL` may touch.
"""

from __future__ import annotations

import pytest
from rdflib import BNode, Literal

from lazycim._rdf import Term

pytestmark = [pytest.mark.integration, pytest.mark.fuseki]

G1, G2 = "urn:lazycim:test:g1", "urn:lazycim:test:g2"
A, B, C = "urn:uuid:a", "urn:uuid:b", "urn:uuid:c"
P, Q = (
    "http://iec.ch/TC57/CIM100#Switch.open",
    "http://iec.ch/TC57/CIM100#IdentifiedObject.name",
)


@pytest.fixture(params=["fuseki", "oxigraph"])
def transactional_backend(request):
    """An empty store. On Fuseki, `fuseki_url` is a throwaway dataset this run created."""
    if request.param == "fuseki":
        from lazycim.backends.fuseki import FusekiBackend

        backend = FusekiBackend(request.getfixturevalue("fuseki_url"))
    else:
        pytest.importorskip("pyoxigraph", reason="needs the 'oxigraph' extra")
        from lazycim.backends.oxigraph import OxigraphBackend

        backend = OxigraphBackend(union=False)
    backend.update("DROP ALL")
    return backend


def quads(backend) -> set[tuple[str, str, object, str]]:
    rows = backend.execute("SELECT ?s ?p ?o ?g WHERE { GRAPH ?g { ?s ?p ?o } }")
    found = set()
    for row in rows["results"]["bindings"]:
        s, p, o, g = (Term.from_binding(row[k]).to_rdflib() for k in "spog")
        stable = [("_" if isinstance(t, BNode) else t) for t in (s, p, o)]
        found.add((str(stable[0]), str(stable[1]), stable[2], str(g)))
    return found


def recording_updates(backend, monkeypatch) -> list[str]:
    sent: list[str] = []
    original = backend._update

    def record(sparql: str) -> None:
        sent.append(sparql)
        original(sparql)

    monkeypatch.setattr(backend, "_update", record)
    return sent


def test_every_test_starts_on_an_empty_dataset(transactional_backend):
    assert quads(transactional_backend) == set()


def test_apply_with_quads_in_several_graphs_is_one_request(
    transactional_backend, monkeypatch
):
    backend = transactional_backend
    backend.apply(
        [
            (
                "add",
                [
                    (A, P, Literal("false"), G1),
                    (C, P, Literal("true"), G1),
                    (C, Q, Literal("C"), G2),
                ],
            )
        ]
    )
    sent = recording_updates(backend, monkeypatch)

    backend.apply(
        [
            ("remove", [(A, P, Literal("false"), G1)]),
            ("add", [(A, P, Literal("true"), G1), (B, Q, Literal("B"), G2)]),
            ("remove", [(C, None, None, (G1, G2))]),
        ]
    )

    assert len(sent) == 1
    assert quads(backend) == {
        (A, P, Literal("true"), G1),
        (B, Q, Literal("B"), G2),
    }
