"""Drive one source tree of LazyCIM against the Oxigraph server and report what it costs.

Server: the store from build_oxigraph_nquads.py (one graph per profile plus the RDFS
schema graphs), served with or without ``--union-default-graph``; the script detects
which. Run once per tree::

    PYTHONPATH=<tree>/src python benchmarks/spikes/compare_over_oxigraph.py [--runs N] [kwargs]

Each ``key=value`` argument is passed to ``CIMRepository`` (strings only), for example
``namespace_aliases=off`` or ``namespace_mode=explicit``. Every run uses a fresh
repository, so "first query" always pays discovery; times are reported as min and
median over the runs. The breaker flipped at the end is put back afterwards, in every
graph, so runs do not leave state behind.
"""

import os
import statistics
import sys
import time

import requests

from lazycim import CIMRepository, L
from lazycim.backends.graphdb import GraphDBBackend
from lazycim.demo import CIM100

# Under podman on Windows, the localhost port relay adds a ~43 ms delayed-ACK stall
# to most POSTs. Publish the port on the podman VM's address instead
# (``-p <vm-ip>:7878:7878``) and point OXIGRAPH_URL there.
BASE = os.environ.get("OXIGRAPH_URL", "http://127.0.0.1:7878")
OPEN = f"<{CIM100}Switch.open>"
SSH = "cgmes:model:SSH"
XSD_BOOLEAN = "http://www.w3.org/2001/XMLSchema#boolean"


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


def update(sparql: str) -> None:
    response = requests.post(
        f"{BASE}/update",
        data=sparql.encode(),
        headers={"Content-Type": "application/sparql-update"},
        timeout=300,
    )
    response.raise_for_status()


def union_mode() -> bool:
    """Whether the server answers a GRAPH-less query from every graph."""
    return bool(select("SELECT ?s WHERE { ?s ?p ?o } LIMIT 1"))


def term(binding: dict) -> str:
    if binding["type"] == "uri":
        return f"<{binding['value']}>"
    value = binding["value"].replace("\\", "\\\\").replace('"', '\\"')
    if "datatype" in binding:
        return f'"{value}"^^<{binding["datatype"]}>'
    if "xml:lang" in binding:
        return f'"{value}"@{binding["xml:lang"]}'
    return f'"{value}"'


def spelled(binding: dict) -> str:
    """A value with its datatype, so ``"true"`` and ``true`` stay apart in the report."""
    kind = binding.get("datatype", "").rsplit("#", 1)[-1] or "plain"
    return f"{binding['value']}({kind})"


def open_values(subject: str) -> tuple[dict[str, list[str]], list[str]]:
    """Where the store holds `subject`'s ``Switch.open``: per named graph, and GRAPH-less."""
    per_graph: dict[str, list[str]] = {}
    for row in select(f"SELECT ?g ?o WHERE {{ GRAPH ?g {{ <{subject}> {OPEN} ?o }} }}"):
        per_graph.setdefault(row["g"]["value"], []).append(spelled(row["o"]))
    plain = sorted(
        spelled(row["o"])
        for row in select(f"SELECT ?o WHERE {{ <{subject}> {OPEN} ?o }}")
    )
    return {g: sorted(v) for g, v in sorted(per_graph.items())}, plain


def restore(subject: str, original: list[dict]) -> None:
    """Put `subject`'s ``Switch.open`` back to what the SSH graph held before the run."""
    stray = " ".join(
        f"<{subject}> {OPEN} {value} ."
        for value in (
            '"true"',
            '"false"',
            f'"true"^^<{XSD_BOOLEAN}>',
            f'"false"^^<{XSD_BOOLEAN}>',
        )
    )
    kept = " ".join(f"<{subject}> {OPEN} {term(b)} ." for b in original)
    update(
        f"DELETE {{ GRAPH ?g {{ <{subject}> {OPEN} ?o }} }} "
        f"WHERE {{ GRAPH ?g {{ <{subject}> {OPEN} ?o }} }} ; "
        f"DELETE DATA {{ {stray} }} ; "
        f"INSERT DATA {{ GRAPH <{SSH}> {{ {kept} }} }}"
    )


OPERATIONS = (
    ("first query: count ACLineSegments", lambda r: r.query(L.ACLineSegments).count()),
    ("second query: count ACLineSegments", lambda r: r.query(L.ACLineSegments).count()),
    ("ACLineSegments .all()", lambda r: r.query(L.ACLineSegments).all()),
    (
        "Breakers .all() and read .open",
        lambda r: [b.open for b in r.query(L.Breakers).all()],
    ),
    (
        "walk 20 lines -> terminals -> node name",
        lambda r: [
            t.ConnectivityNode.name
            for ln in r.query(L.ACLineSegments).all()[:20]
            for t in ln.Terminals
        ],
    ),
)


def timed(repo, fn):
    with repo.measure() as work:
        start = time.perf_counter()
        fn(repo)
        elapsed = (time.perf_counter() - start) * 1000
    return elapsed, work.queries


def one_run(kwargs: dict, show_write: bool) -> list[tuple[float, int]]:
    backend = RecordingBackend()
    repo = CIMRepository(backend, default_namespace=CIM100, **kwargs)
    results = [timed(repo, fn) for _, fn in OPERATIONS]
    if show_write:
        lines = repo.query(L.ACLineSegments).count()
        breakers = repo.query(L.Breakers).count()
        print(f"  visible: {lines} ACLineSegments, {breakers} Breakers")

    # Flip one breaker through the object API, then look at where the store holds its state.
    breaker = repo.query(L.Breakers).first()
    if breaker is None:
        if show_write:
            print("  write: skipped, no breaker is visible to LazyCIM")
        return [*results, (float("nan"), 0)]
    subject = breaker.uri
    original = [
        row["o"]
        for row in select(
            f"SELECT ?o WHERE {{ GRAPH <{SSH}> {{ <{subject}> {OPEN} ?o }} }}"
        )
    ]
    breaker.open = not breaker.open
    backend.updates.clear()
    ms, _ = timed(repo, lambda r: r.commit())
    results.append((ms, len(backend.updates)))
    if show_write:
        per_graph, plain = open_values(subject)
        print(f"  write to {subject}")
        print(f"    before: {SSH} held {[spelled(b) for b in original]}")
        print(f"    after, per named graph: {per_graph}")
        print(f"    after, GRAPH-less query: {plain}")
        for text in backend.updates:
            print(f"    update sent: {' '.join(text.split())[:230]!r}")
    restore(subject, original)
    return results


def main() -> None:
    args = sys.argv[1:]
    runs = 5
    if "--runs" in args:
        at = args.index("--runs")
        runs = int(args[at + 1])
        del args[at : at + 2]
    kwargs = dict(arg.split("=", 1) for arg in args)
    mode = "union default graph" if union_mode() else "plain default graph"
    print(f"--- {' '.join(args) or 'defaults'} | server: {mode} | runs: {runs}")
    try:
        samples = [one_run(kwargs, show_write=i == 0) for i in range(runs)]
    except TypeError as exc:
        print(f"  not supported by this tree: {exc}")
        return
    names = [name for name, _ in OPERATIONS] + ["flip one breaker + commit"]
    for i, name in enumerate(names):
        times = [run[i][0] for run in samples]
        counts = sorted({run[i][1] for run in samples})
        unit = "updates" if i == len(OPERATIONS) else "queries"
        print(
            f"  {name:<42}min {min(times):8.1f}  median {statistics.median(times):8.1f} ms"
            f"  {'/'.join(map(str, counts)):>5} {unit}"
        )


if __name__ == "__main__":
    main()
