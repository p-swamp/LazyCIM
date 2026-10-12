"""Drive one source tree of LazyCIM against the Oxigraph server and report what it costs.

Server: ``oxigraph serve --location <store> --bind 127.0.0.1:7878 --union-default-graph``
(the store from oxigraph_state_store.py plus the RDFS schema). Run once per tree::

    PYTHONPATH=<tree>/src python benchmarks/spikes/compare_over_oxigraph.py [kwargs]

Each ``key=value`` argument is passed to ``CIMRepository`` (strings only), for example
``namespace_aliases=off`` or ``namespace_mode=explicit``.
"""

import re
import sys
import time

import requests

from lazycim import CIMRepository, L
from lazycim.backends.graphdb import GraphDBBackend
from lazycim.demo import CIM100

BASE = "http://127.0.0.1:7878"


class OxigraphServerBackend(GraphDBBackend):
    """GraphDBBackend with Oxigraph's endpoint layout (no ``/statements``)."""

    def __init__(self):
        super().__init__(f"{BASE}/query", name="oxigraph")
        self.update_url = f"{BASE}/update"


class RecordingBackend(OxigraphServerBackend):
    """Keeps every update LazyCIM sends, to show what a write looks like on the wire."""

    def __init__(self):
        super().__init__()
        self.updates: list[str] = []

    def _update(self, sparql: str) -> None:
        self.updates.append(sparql)
        super()._update(sparql)


def select(query: str) -> list[dict]:
    response = requests.post(
        f"{BASE}/query",
        data=query.encode(),
        headers={
            "Content-Type": "application/sparql-query",
            "Accept": "application/sparql-results+json",
        },
        timeout=300,
    )
    response.raise_for_status()
    return response.json()["results"]["bindings"]


def timed(repo, fn):
    with repo.measure() as work:
        start = time.perf_counter()
        result = fn()
        elapsed = (time.perf_counter() - start) * 1000
    return result, elapsed, work.queries


def main() -> None:
    kwargs = dict(arg.split("=", 1) for arg in sys.argv[1:])
    label = " ".join(sys.argv[1:]) or "defaults"
    print(f"--- {label}")
    backend = RecordingBackend()
    try:
        repo = CIMRepository(backend, default_namespace=CIM100, **kwargs)
    except TypeError as exc:
        print(f"  not supported by this tree: {exc}")
        return

    for name, fn in (
        (
            "first query: count ACLineSegments",
            lambda: repo.query(L.ACLineSegments).count(),
        ),
        (
            "second query: count ACLineSegments",
            lambda: repo.query(L.ACLineSegments).count(),
        ),
        ("ACLineSegments .all()", lambda: repo.query(L.ACLineSegments).all()),
        (
            "Breakers .all() and read .open",
            lambda: [b.open for b in repo.query(L.Breakers).all()],
        ),
        (
            "walk 20 lines -> terminals -> node name",
            lambda: [
                t.ConnectivityNode.name
                for ln in repo.query(L.ACLineSegments).all()[:20]
                for t in ln.Terminals
            ],
        ),
    ):
        _, ms, queries = timed(repo, fn)
        print(f"  {name:<42}{ms:10.0f} ms {queries:4d} queries")

    # Flip one breaker through the object API, then look at where the store holds its state.
    breaker = repo.query(L.Breakers).first()
    breaker.open = not breaker.open
    repo.commit()
    match = re.search(r"<(urn:cim#[^>]+)>", " ".join(backend.updates))
    subject = match.group(1)
    ssh = f"PREFIX cim: <{CIM100}> SELECT ?o WHERE {{ GRAPH <cgmes:model:SSH> {{ <{subject}> cim:Switch.open ?o }} }}"
    union = (
        f"PREFIX cim: <{CIM100}> SELECT ?o WHERE {{ <{subject}> cim:Switch.open ?o }}"
    )
    in_ssh = [r["o"]["value"] for r in select(ssh)]
    in_union = sorted(r["o"]["value"] for r in select(union))
    print(
        f"  write: SSH graph holds {in_ssh}; union view holds {in_union} (one value expected in each)"
    )
    for text in backend.updates:
        print(f"  update sent: {' '.join(text.split())[:230]!r}")


if __name__ == "__main__":
    main()
