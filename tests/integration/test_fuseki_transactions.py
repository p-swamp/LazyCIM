"""What the history design asks of a store, proven on Fuseki/TDB2 and Oxigraph.

One apply() is one request; one update request is one transaction; and an
update whose every operation carries the same head guard applies all-or-nothing
(spec §5.2, open question 2). The Oxigraph run needs no Docker; the Fuseki run
needs a server at LAZYCIM_TEST_FUSEKI_URL or a local Docker, and skips
otherwise. It runs on a throwaway dataset that the `fuseki_url` fixture
created, which is the only Fuseki dataset `DROP ALL` may touch.
"""

from __future__ import annotations

import re

import pytest
from rdflib import BNode, Literal, URIRef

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


#: <G2> exists before every request below, so emptying it a second time can
#: fail only because an earlier operation of the same request emptied it.
SEED = (
    f'INSERT DATA {{ GRAPH <{G1}> {{ <{A}> <{P}> "false" }} '
    f'GRAPH <{G2}> {{ <{C}> <{Q}> "C" }} }}'
)
#: The non-SILENT operation that empties a graph and fails when it is already gone.
EMPTY = {"FusekiBackend": "CLEAR GRAPH", "OxigraphBackend": "DROP GRAPH"}
#: How each store reports that graph as gone: a runtime error, not a parse error.
NO_SUCH_GRAPH = r"(?i)does not exist|no such graph"


def failure_text(error: BaseException) -> str:
    """The error and, from an HTTP store, the body the server answered with."""
    response = getattr(error, "response", None)
    return f"{error} {response.text if response is not None else ''}"


def work(backend) -> str:
    """Change <G1>, add to <G2>, then empty <G2>: every operation changes the store."""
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

    # <G2> existed when the request began, so emptying it again fails only
    # because the emptying before it ran. The store's message shows a runtime
    # error; a parse error would say something else.
    with pytest.raises(Exception) as failure:
        backend.update(f"{work(backend)} ;\n{EMPTY[type(backend).__name__]} <{G2}>")

    assert re.search(NO_SUCH_GRAPH, failure_text(failure.value))
    assert quads(backend) == before


LZH = "urn:lazycim:history:vocab#"
META = "urn:lazycim:history:meta"
SNAP = "urn:lazycim:history:rev/r1/SSH/snapshot"
R0, R1 = "urn:uuid:r0", "urn:uuid:r1"


def guard(expected: str | None) -> str:
    if expected is None:
        return f"FILTER NOT EXISTS {{ GRAPH <{META}> {{ <{META}> <{LZH}head> ?any }} }}"
    return f"GRAPH <{META}> {{ <{META}> <{LZH}head> <{expected}> }}"


def guarded_request(expected: str | None, new: str, *, swap_first: bool = False) -> str:
    """Data change, snapshot copy, revision record, head swap; each op guarded."""
    g = guard(expected)
    swap = (
        (
            f"DELETE {{ GRAPH <{META}> {{ <{META}> <{LZH}head> <{expected}> }} }} "
            if expected is not None
            else ""
        )
        + f"INSERT {{ GRAPH <{META}> {{ <{META}> <{LZH}head> <{new}> }} }} WHERE {{ {g} }}"
    )
    work = [
        (
            f'DELETE {{ GRAPH <{G1}> {{ <{A}> <{P}> "false" }} }} '
            f'INSERT {{ GRAPH <{G1}> {{ <{A}> <{P}> "true" }} }} WHERE {{ {g} }}'
        ),
        f"INSERT {{ GRAPH <{SNAP}> {{ ?s ?p ?o }} }} WHERE {{ {g} GRAPH <{G1}> {{ ?s ?p ?o }} }}",
        (
            f"INSERT {{ GRAPH <{META}> {{ <{new}> a <{LZH}Revision> ; <{LZH}seq> 1 ; "
            f'<{LZH}delta> [ <{LZH}profile> "SSH" ; <{LZH}snapshot> <{SNAP}> ] }} }} '
            f"WHERE {{ {g} }}"
        ),
    ]
    return " ;\n".join([swap, *work] if swap_first else [*work, swap])


def head(backend) -> str | None:
    rows = backend.execute(
        f"SELECT ?h WHERE {{ GRAPH <{META}> {{ <{META}> <{LZH}head> ?h }} }}"
    )["results"]["bindings"]
    assert len(rows) <= 1
    return rows[0]["h"]["value"] if rows else None


def deltas(backend, revision: str) -> int:
    """How many delta nodes the record of `revision` has.

    `quads()` maps every blank node to "_" and so cannot count them: a second
    delta node would collapse into the rows of the first.
    """
    rows = backend.execute(
        f"SELECT ?d WHERE {{ GRAPH <{META}> {{ <{revision}> <{LZH}delta> ?d }} }}"
    )["results"]["bindings"]
    return len(rows)


def at_head(backend, revision: str) -> None:
    backend.update(
        f'INSERT DATA {{ GRAPH <{G1}> {{ <{A}> <{P}> "false" }} '
        f"GRAPH <{META}> {{ <{META}> <{LZH}head> <{revision}> }} }}"
    )


def test_a_request_guarded_by_the_current_head_applies_every_operation(
    transactional_backend,
):
    at_head(transactional_backend, R0)

    transactional_backend.update(guarded_request(R0, R1))

    assert head(transactional_backend) == R1
    assert quads(transactional_backend) == {
        (A, P, Literal("true"), G1),
        (A, P, Literal("true"), SNAP),
        (META, f"{LZH}head", URIRef(R1), META),
        (
            R1,
            "http://www.w3.org/1999/02/22-rdf-syntax-ns#type",
            URIRef(f"{LZH}Revision"),
            META,
        ),
        (R1, f"{LZH}seq", Literal(1), META),
        (R1, f"{LZH}delta", "_", META),
        ("_", f"{LZH}profile", Literal("SSH"), META),
        ("_", f"{LZH}snapshot", URIRef(SNAP), META),
    }
    assert deltas(transactional_backend, R1) == 1


def test_a_request_guarded_by_a_stale_head_changes_nothing(transactional_backend):
    at_head(transactional_backend, R1)
    before = quads(transactional_backend)

    transactional_backend.update(guarded_request(R0, "urn:uuid:r2"))

    assert quads(transactional_backend) == before
    assert head(transactional_backend) == R1


def test_the_same_guarded_request_sent_twice_applies_once(transactional_backend):
    at_head(transactional_backend, R0)
    request = guarded_request(R0, R1)

    transactional_backend.update(request)
    after_first = quads(transactional_backend)
    transactional_backend.update(request)

    assert quads(transactional_backend) == after_first
    assert deltas(transactional_backend, R1) == 1


def test_the_pre_genesis_guard_applies_on_a_store_without_a_head(
    transactional_backend,
):
    transactional_backend.update(
        f'INSERT DATA {{ GRAPH <{G1}> {{ <{A}> <{P}> "false" }} }}'
    )

    transactional_backend.update(guarded_request(None, R0))

    assert head(transactional_backend) == R0
    assert (A, P, Literal("true"), G1) in quads(transactional_backend)


def test_the_pre_genesis_guard_does_nothing_once_a_head_exists(transactional_backend):
    at_head(transactional_backend, R0)
    before = quads(transactional_backend)

    transactional_backend.update(guarded_request(None, R1))

    assert quads(transactional_backend) == before


def test_a_head_swap_placed_first_disables_every_later_operation(
    transactional_backend,
):
    """Negative control: why the swap must be the last operation."""
    at_head(transactional_backend, R0)

    transactional_backend.update(guarded_request(R0, R1, swap_first=True))

    assert head(transactional_backend) == R1
    assert (A, P, Literal("false"), G1) in quads(transactional_backend)
    assert not any(g == SNAP for *_, g in quads(transactional_backend))
