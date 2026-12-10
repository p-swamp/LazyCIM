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


SEED = f'INSERT DATA {{ GRAPH <{G1}> {{ <{A}> <{P}> "false" }} }}'
#: The non-SILENT operation that empties a graph and fails when it is already gone.
EMPTY = {"FusekiBackend": "CLEAR GRAPH", "OxigraphBackend": "DROP GRAPH"}


def work(backend) -> str:
    """Change <G1>, fill <G2>, then empty <G2>: every operation changes the store."""
    return (
        f'DELETE DATA {{ GRAPH <{G1}> {{ <{A}> <{P}> "false" }} }} ;\n'
        f'INSERT DATA {{ GRAPH <{G2}> {{ <{B}> <{Q}> "B" }} }} ;\n'
        f"{EMPTY[type(backend).__name__]} <{G2}>"
    )


def test_the_request_without_its_failing_operation_leaves_its_trace(
    transactional_backend,
):
    """Positive control: the operations themselves do run and do change the store."""
    transactional_backend.update(SEED)

    transactional_backend.update(work(transactional_backend))

    assert quads(transactional_backend) == set()


def test_a_request_whose_last_operation_fails_at_runtime_leaves_no_trace(
    transactional_backend,
):
    backend = transactional_backend
    backend.update(SEED)
    before = quads(backend)

    # Emptying <G2> again fails only because the operations before it ran (the
    # INSERT made <G2>, the first emptying removed it): a runtime error, which
    # a parse error would not be.
    with pytest.raises(Exception, match=r"(?i)400|500|does not exist|no such graph"):
        backend.update(f"{work(backend)} ;\n{EMPTY[type(backend).__name__]} <{G2}>")

    assert quads(backend) == before
