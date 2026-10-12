"""Spike: drive LazyCIM against an Oxigraph server whose data sits in one graph per profile.

The server runs with ``--union-default-graph`` so LazyCIM's queries, which name no graph,
see every profile. A thin subclass of ``GraphDBBackend`` points it at Oxigraph's
``/query`` and ``/update`` endpoints (Oxigraph has no ``/statements``).

    oxigraph serve --location <store> --bind 127.0.0.1:7878 --union-default-graph
    uv run --no-sync --with requests python benchmarks/spikes/lazycim_over_oxigraph_server.py
"""

import time

import requests

from lazycim import CIMRepository, L
from lazycim.backends.graphdb import GraphDBBackend
from lazycim.demo import CIM100
from lazycim.sim.topology import connectivity_buses, switch_states, terminal_table

BASE = "http://127.0.0.1:7878"
SSH = "cgmes:model:SSH"


class OxigraphServerBackend(GraphDBBackend):
    """GraphDBBackend with Oxigraph's endpoint layout."""

    def __init__(self, base: str = BASE):
        super().__init__(f"{base}/query", name="oxigraph")
        self.update_url = f"{base}/update"


def ms(fn):
    start = time.perf_counter()
    result = fn()
    return result, (time.perf_counter() - start) * 1000


def ask(query: str) -> list[dict]:
    response = requests.post(
        f"{BASE}/query",
        data=query.encode(),
        headers={
            "Content-Type": "application/sparql-query",
            "Accept": "application/sparql-results+json",
        },
        timeout=60,
    )
    response.raise_for_status()
    return response.json()["results"]["bindings"]


def main() -> None:
    backend = OxigraphServerBackend()
    repo = CIMRepository(backend, default_namespace=CIM100)

    n, t = ms(lambda: repo.query(L.ACLineSegments).count())
    print(
        f"first query, ACLineSegments count = {n}: {t:.0f} ms (includes ontology discovery over HTTP)"
    )
    for name, fn in (
        ("ACLineSegments .all()", lambda: repo.query(L.ACLineSegments).all()),
        ("terminal_table", lambda: terminal_table(repo)),
        ("switch_states", lambda: switch_states(repo)),
        ("connectivity_buses", lambda: connectivity_buses(repo)),
    ):
        with repo.measure() as work:
            _, first = ms(fn)
        _, second = ms(fn)
        print(
            f"{name:<24} first {first:8.0f} ms ({work.queries} queries)   second {second:8.0f} ms"
        )

    # Where does a LazyCIM write land? Flip one breaker through the object API.
    breaker = repo.query(L.Breakers).first()
    before = breaker.open
    breaker.open = not before
    repo.commit()
    rows = ask(
        f"PREFIX cim: <{CIM100}> SELECT ?g ?o WHERE {{ GRAPH ?g {{ <{breaker.uri if hasattr(breaker, 'uri') else breaker._uri}> cim:Switch.open ?o }} }}"
    )
    print(
        f"\nbreaker flipped from {before} to {breaker.open} through LazyCIM; the store now holds, per graph:"
    )
    for row in rows:
        print(f"  graph {row['g']['value']:<20} open = {row['o']['value']}")
    print(
        "  (a correct profile-aware write would leave exactly one value, in the SSH graph)"
    )


if __name__ == "__main__":
    main()
