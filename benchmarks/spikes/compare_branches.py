"""Time and query-count the core read and write paths, so two source trees can be compared.

Run it once per tree, pointing ``PYTHONPATH`` at that tree's ``src``::

    PYTHONPATH=<tree>/src python benchmarks/spikes/compare_branches.py

Uses only the public repository API that exists on both sides, and skips an
operation the tree under test cannot do.
"""

import time

from lazycim import L
from lazycim.demo import load_nordic44

RUNS = 3


def fresh():
    repo = load_nordic44()
    return repo


def measure(repo, fn):
    """(milliseconds, queries) for ``fn(repo)``."""
    try:
        with repo.measure() as work:
            start = time.perf_counter()
            fn(repo)
            elapsed = (time.perf_counter() - start) * 1000
        return elapsed, work.queries
    except AttributeError:
        start = time.perf_counter()
        fn(repo)
        return (time.perf_counter() - start) * 1000, -1


def case(name, setup, fn):
    best, queries = float("inf"), None
    for _ in range(RUNS):
        repo = setup()
        ms, q = measure(repo, fn)
        if ms < best:
            best, queries = ms, q
    print(f"  {name:<46}{best:9.1f} ms  {queries:4d} queries")


def warm():
    repo = fresh()
    repo.query(L.ACLineSegments).count()
    return repo


def read_lines(repo):
    repo.query(L.ACLineSegments).all()


def read_breakers_open(repo):
    return [b.open for b in repo.query(L.Breakers).all()]


def walk_terminals(repo):
    return [
        terminal.ConnectivityNode.name
        for line in repo.query(L.ACLineSegments).all()[:20]
        for terminal in line.Terminals
    ]


def flip_breakers(repo):
    for breaker in repo.query(L.Breakers).all():
        breaker.open = not breaker.open
    repo.commit()


def subclass_count(repo):
    return repo.query(L.ConductingEquipments).count()


def main() -> None:
    case("load_nordic44", lambda: None, lambda _: fresh())
    case(
        "first query (count ACLineSegments)",
        fresh,
        lambda r: r.query(L.ACLineSegments).count(),
    )
    case("ACLineSegments .all()", warm, read_lines)
    case("Breakers .all() and read .open", warm, read_breakers_open)
    case("walk 20 lines -> terminals -> node name", warm, walk_terminals)
    case("flip all breakers + commit", warm, flip_breakers)
    try:
        case("count ConductingEquipments (subclasses)", warm, subclass_count)
    except Exception as exc:  # noqa: BLE001 - a tree without polymorphic queries may raise anything
        print(f"  count ConductingEquipments: {type(exc).__name__}: {str(exc)[:70]}")


if __name__ == "__main__":
    main()
