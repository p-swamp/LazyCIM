"""Spike: pyoxigraph as the central graph holding grid *state* (not measurements).

One named graph per CGMES profile (``cgmes:model:EQ`` and so on, the naming the
talk uses), Nordic44 replicated ``copies`` times. Experiments:

1. build time, disk size, reopen time and first-query latency of a persistent store;
2. state queries joining EQ, TP and SSH;
3. state updates: a batch of switch flips, and a bulk replace of analogue state values;
4. atomic replacement of a whole profile graph (SV) with ``MOVE``;
5. concurrency: one writer flipping every switch in a single update while readers
   count open switches. A reader must only ever see all switches in one state.

Run from the repo root::

    uv run --no-sync --with pyoxigraph python benchmarks/spikes/oxigraph_state_store.py 20 <store-dir>
"""

import shutil
import statistics
import sys
import threading
import time
from pathlib import Path

import pyoxigraph as ox

from lazycim.demo import nordic44_files

CIM = "http://iec.ch/TC57/CIM100#"
PREFIX = f"PREFIX cim: <{CIM}>\n"
INSTANCE_PREFIX = "urn:cim#_"
PROFILES = ("EQ", "TP", "SSH", "SV", "GL")


def graph_iri(profile: str) -> str:
    return f"cgmes:model:{profile}"


def rename(term, k):
    if isinstance(term, ox.NamedNode) and term.value.startswith(INSTANCE_PREFIX):
        return ox.NamedNode(
            f"{INSTANCE_PREFIX}c{k}-{term.value[len(INSTANCE_PREFIX) :]}"
        )
    return term


def profile_quads(profile: str, copies: int, graph: str | None = None):
    """Quads of one Nordic44 profile, repeated under fresh URIs, in its own graph."""
    path = next(p for p in nordic44_files() if p.stem.endswith(f"_{profile}"))
    scratch = ox.Store()
    scratch.load(path=str(path), format=ox.RdfFormat.RDF_XML, base_iri="urn:cim")
    triples = [(q.subject, q.predicate, q.object) for q in scratch]
    target = ox.NamedNode(graph or graph_iri(profile))
    for k in range(copies):
        for s, p, o in triples:
            yield ox.Quad(rename(s, k), p, rename(o, k), target)


def timed(fn):
    start = time.perf_counter()
    result = fn()
    return result, (time.perf_counter() - start) * 1000


def best(fn, runs=5):
    return min(timed(fn)[1] for _ in range(runs))


def report(name, ms, extra=""):
    print(f"  {name:<52}{ms:10.1f} ms  {extra}")


def dir_mb(path: Path) -> float:
    return sum(f.stat().st_size for f in path.rglob("*") if f.is_file()) / 1e6


def build(path: Path, copies: int) -> ox.Store:
    if path.exists():
        shutil.rmtree(path)
    store = ox.Store(str(path))
    start = time.perf_counter()
    for profile in PROFILES:
        store.bulk_extend(profile_quads(profile, copies))
    store.flush()
    print(f"\n== {copies}x Nordic44, one graph per profile: {len(store):,} quads ==")
    report(
        "build persistent store (RocksDB), incl. Python quad prep",
        (time.perf_counter() - start) * 1000,
    )
    return store


def q_switch_state() -> str:
    return PREFIX + (
        f"SELECT ?sw ?name ?open WHERE {{ GRAPH <{graph_iri('EQ')}> {{ ?sw a cim:Breaker ; cim:IdentifiedObject.name ?name }} "
        f"GRAPH <{graph_iri('SSH')}> {{ ?sw cim:Switch.open ?open }} }}"
    )


def q_breaker_nodes() -> str:
    # Switches are modelled node-breaker, so they connect through ConnectivityNode, not TopologicalNode.
    return PREFIX + (
        f"SELECT ?sw ?open ?node WHERE {{ GRAPH <{graph_iri('EQ')}> {{ ?sw a cim:Breaker . ?t cim:Terminal.ConductingEquipment ?sw ; cim:Terminal.ConnectivityNode ?node }} "
        f"GRAPH <{graph_iri('SSH')}> {{ ?sw cim:Switch.open ?open }} }}"
    )


def q_equipment_per_bus() -> str:
    return PREFIX + (
        f"SELECT ?bus (COUNT(?eq) AS ?n) WHERE {{ GRAPH <{graph_iri('TP')}> {{ ?t cim:Terminal.TopologicalNode ?bus }} "
        f"GRAPH <{graph_iri('EQ')}> {{ ?t cim:Terminal.ConductingEquipment ?eq }} }} GROUP BY ?bus"
    )


def run_queries(store: ox.Store) -> None:
    print(" state queries (warm, best of 5)")
    for name, query in (
        ("breaker state EQ+SSH", q_switch_state()),
        ("breaker -> connectivity node EQ+SSH", q_breaker_nodes()),
        ("equipment per bus EQ+TP, GROUP BY", q_equipment_per_bus()),
    ):
        rows = len(list(store.query(query)))
        report(name, best(lambda q=query: list(store.query(q))), f"{rows} rows")


def run_updates(store: ox.Store) -> None:
    print(" state updates")
    ssh = graph_iri("SSH")
    switches = [
        r["sw"].value
        for r in store.query(
            PREFIX
            + f"SELECT ?sw WHERE {{ GRAPH <{ssh}> {{ ?sw cim:Switch.open ?o }} }}"
        )
    ]
    state = [True]

    def flip_all_update():
        state[0] = not state[0]
        value = "true" if state[0] else "false"
        values = " ".join(
            f'(<{s}> "{value}"^^<http://www.w3.org/2001/XMLSchema#boolean>)'
            for s in switches
        )
        store.update(
            PREFIX
            + f"WITH <{ssh}> DELETE {{ ?s cim:Switch.open ?o }} INSERT {{ ?s cim:Switch.open ?n }} "
            f"WHERE {{ VALUES (?s ?n) {{ {values} }} ?s cim:Switch.open ?o }}"
        )

    report(
        f"flip {len(switches)} switches, one atomic SPARQL update",
        best(flip_all_update),
    )

    sv = ox.NamedNode(graph_iri("SV"))
    p_pred = ox.NamedNode(f"{CIM}SvPowerFlow.p")
    flows = [q.subject for q in store.quads_for_pattern(None, p_pred, None, sv)]

    def replace_values():
        for s in flows:
            for q in list(store.quads_for_pattern(s, p_pred, None, sv)):
                store.remove(q)
            store.add(
                ox.Quad(
                    s,
                    p_pred,
                    ox.Literal(
                        "1.0",
                        datatype=ox.NamedNode("http://www.w3.org/2001/XMLSchema#float"),
                    ),
                    sv,
                )
            )

    ms = best(replace_values, 3)
    report(
        f"replace {len(flows)} SvPowerFlow.p, one write each",
        ms,
        f"{len(flows) / ms * 1000:,.0f} values/s",
    )

    def replace_values_batched():
        removed = [
            q for s in flows for q in store.quads_for_pattern(s, p_pred, None, sv)
        ]
        lit = ox.Literal(
            "2.0", datatype=ox.NamedNode("http://www.w3.org/2001/XMLSchema#float")
        )
        for q in removed:
            store.remove(q)
        store.extend(ox.Quad(s, p_pred, lit, sv) for s in flows)

    ms = best(replace_values_batched, 3)
    report(
        f"replace {len(flows)} SvPowerFlow.p, remove loop + one extend",
        ms,
        f"{len(flows) / ms * 1000:,.0f} values/s",
    )


def run_profile_swap(store: ox.Store, copies: int) -> None:
    print(" replacing the SV graph (10% of values changed)")
    sv_name = graph_iri("SV")
    sv = ox.NamedNode(sv_name)
    p_pred = ox.NamedNode(f"{CIM}SvPowerFlow.p")
    xsd_float = ox.NamedNode("http://www.w3.org/2001/XMLSchema#float")

    def next_state():
        quads = list(profile_quads("SV", copies))
        out = []
        for i, q in enumerate(quads):
            if q.predicate == p_pred and i % 10 == 0:
                q = ox.Quad(
                    q.subject,
                    q.predicate,
                    ox.Literal(f"{float(q.object.value) + 1.0}", datatype=xsd_float),
                    q.graph_name,
                )
            out.append(q)
        return out

    new_quads, ms_prep = timed(next_state)
    report("(prepare the next state in Python, not store work)", ms_prep)

    # A. atomic: stage beside the live graph, then DROP + MOVE in one update.
    staged = [
        ox.Quad(q.subject, q.predicate, q.object, ox.NamedNode("cgmes:next:SV"))
        for q in new_quads
    ]
    _, ms = timed(lambda: store.bulk_extend(staged))
    report("A. stage full new graph beside the live one", ms)
    _, ms = timed(
        lambda: store.update(
            f"DROP SILENT GRAPH <{sv_name}> ; MOVE <cgmes:next:SV> TO <{sv_name}>"
        )
    )
    report("A. swap with DROP + MOVE (atomic)", ms)

    # B. not atomic: clear and reload.
    def clear_reload():
        store.clear_graph(sv)
        store.bulk_extend(new_quads)

    report("B. clear_graph + bulk_extend (NOT atomic)", timed(clear_reload)[1])

    # C and D start from the live graph holding the previous state; 10% of the values then change.
    store.clear_graph(sv)
    store.bulk_extend(new_quads)
    target = [
        ox.Quad(
            q.subject,
            q.predicate,
            ox.Literal(f"{float(q.object.value) + 1.0}", datatype=xsd_float),
            q.graph_name,
        )
        if q.predicate == p_pred and i % 10 == 0
        else q
        for i, q in enumerate(new_quads)
    ]

    def diff():
        current = set(store.quads_for_pattern(None, None, None, sv))
        wanted = set(target)
        return current - wanted, wanted - current

    (removed, added), ms = timed(diff)
    report(
        "(diff live graph against the next state, in Python)",
        ms,
        f"-{len(removed):,} +{len(added):,} quads",
    )

    def apply_python():
        for q in removed:
            store.remove(q)
        store.extend(added)

    report(
        "C. apply the delta with remove + extend (NOT atomic)", timed(apply_python)[1]
    )

    # D. revert, then apply the same delta as one atomic SPARQL update.
    store.clear_graph(sv)
    store.bulk_extend(new_quads)

    def fmt(quads):
        return " ".join(
            f"<{q.subject.value}> <{q.predicate.value}> {q.object} ." for q in quads
        )

    text, ms_text = timed(
        lambda: (
            f"DELETE DATA {{ GRAPH <{sv_name}> {{ {fmt(removed)} }} }} ; INSERT DATA {{ GRAPH <{sv_name}> {{ {fmt(added)} }} }}"
        )
    )
    report("(build the update text, not store work)", ms_text)
    report(
        "D. apply the delta as one atomic DELETE DATA + INSERT DATA",
        timed(lambda: store.update(text))[1],
    )
    n = len(list(store.quads_for_pattern(None, None, None, sv)))
    print(f"    live SV graph holds {n:,} quads at the end")


def run_concurrency(store: ox.Store, readers: int = 4, seconds: float = 5.0) -> None:
    print(f" concurrency: 1 writer, {readers} readers, {seconds:.0f} s")
    ssh = graph_iri("SSH")
    switches = [
        r["sw"].value
        for r in store.query(
            PREFIX
            + f"SELECT ?sw WHERE {{ GRAPH <{ssh}> {{ ?sw cim:Switch.open ?o }} }}"
        )
    ]
    total = len(switches)
    count_open = (
        PREFIX
        + f'SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{ssh}> {{ ?s cim:Switch.open "true"^^<http://www.w3.org/2001/XMLSchema#boolean> }} }}'
    )

    def set_all(value: str) -> None:
        values = " ".join(
            f'(<{s}> "{value}"^^<http://www.w3.org/2001/XMLSchema#boolean>)'
            for s in switches
        )
        store.update(
            PREFIX
            + f"WITH <{ssh}> DELETE {{ ?s cim:Switch.open ?o }} INSERT {{ ?s cim:Switch.open ?n }} "
            f"WHERE {{ VALUES (?s ?n) {{ {values} }} ?s cim:Switch.open ?o }}"
        )

    def measure(with_writer: bool):
        set_all("true")
        stop = threading.Event()
        latencies: list[float] = []
        partial = [0]
        errors: list[str] = []
        writes = [0]
        lock = threading.Lock()

        def reader():
            while not stop.is_set():
                try:
                    start = time.perf_counter()
                    n = int(next(iter(store.query(count_open)))["n"].value)
                    elapsed = (time.perf_counter() - start) * 1000
                    with lock:
                        latencies.append(elapsed)
                        if n not in (0, total):
                            partial[0] += 1
                except Exception as exc:  # noqa: BLE001 - any failure is a result
                    errors.append(f"{type(exc).__name__}: {exc}")

        def writer():
            value = False
            while not stop.is_set():
                set_all("true" if value else "false")
                value = not value
                writes[0] += 1

        threads = [threading.Thread(target=reader) for _ in range(readers)]
        if with_writer:
            threads.append(threading.Thread(target=writer))
        for t in threads:
            t.start()
        time.sleep(seconds)
        stop.set()
        for t in threads:
            t.join()
        latencies.sort()
        p50 = statistics.median(latencies)
        p99 = latencies[int(len(latencies) * 0.99) - 1]
        label = "readers + writer" if with_writer else "readers only"
        print(
            f"    {label:<17} reads={len(latencies):6d} ({len(latencies) / seconds:7.0f}/s) "
            f"p50={p50:6.2f} ms p99={p99:7.2f} ms writes={writes[0]:4d} "
            f"partial-state reads={partial[0]} errors={len(errors)}"
        )
        if errors:
            print(f"      first error: {errors[0]}")

    measure(False)
    measure(True)


def main() -> None:
    copies = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    path = Path(sys.argv[2]) if len(sys.argv) > 2 else Path("oxigraph-spike-store")
    print(f"pyoxigraph {ox.__version__}, python {sys.version.split()[0]}")
    store = build(path, copies)
    print(f"  on-disk size {dir_mb(path):.1f} MB")
    del store

    store, ms_open = timed(lambda: ox.Store(str(path)))
    report("reopen persistent store", ms_open)
    _, ms_first = timed(lambda: list(store.query(q_switch_state())))
    report("first state query after reopen", ms_first)

    run_queries(store)
    run_updates(store)
    run_profile_swap(store, copies)
    run_concurrency(store)


if __name__ == "__main__":
    main()
