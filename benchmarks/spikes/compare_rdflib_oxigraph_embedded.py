"""Spike: Nordic44 through the rdflib backend and the embedded Oxigraph backend.

Times the load, the first query, `.all()` and a DataFrame over a relationship,
five runs each. Needs the `oxigraph` extra and the demo corpus:

    uv run --no-sync python benchmarks/spikes/compare_rdflib_oxigraph_embedded.py
"""

import statistics
import time
import warnings

from lazycim import F, L
from lazycim.demo import load_nordic44

warnings.simplefilter("ignore")


def timed(fn):
    start = time.perf_counter()
    result = fn()
    return result, time.perf_counter() - start


def run(backend):
    repo, load = timed(lambda: load_nordic44(backend=backend))
    count, first = timed(lambda: repo.query(L.ACLineSegments).count())
    lines, every = timed(lambda: repo.query(L.ACLineSegments).all())
    frame, table = timed(
        lambda: repo.query(L.ACLineSegments).to_dataframe(
            name=F.name, node=F.Terminals.ConnectivityNode.name
        )
    )
    return {
        "load": load,
        "first count": first,
        "all()": every,
        "dataframe": table,
        "n": (count, len(lines), len(frame)),
    }


for backend in ("rdflib", "oxigraph"):
    runs = [run(backend) for _ in range(5)]
    print(backend, runs[0]["n"])
    for key in ("load", "first count", "all()", "dataframe"):
        values = [r[key] for r in runs]
        print(
            f"  {key:12s} median {statistics.median(values) * 1000:8.1f} ms  min {min(values) * 1000:8.1f} ms"
        )
