"""Spike: the Oxigraph *server* over HTTP, against the store built by oxigraph_state_store.py.

Start the server on a copy of that store, bound to localhost only::

    oxigraph serve --location <copy-of-store> --bind 127.0.0.1:7878

then run (needs ``requests``)::

    uv run --no-sync --with requests python benchmarks/spikes/oxigraph_server_http.py

It measures the round-trip floor, the same state queries as the embedded spike,
atomic updates over HTTP, concurrent readers against a writer (a reader must
only ever see all switches in one state), and whether the RDF4J-style
``/statements`` endpoint that ``GraphDBBackend`` uses exists.
"""

import statistics
import threading
import time

import requests

BASE = "http://127.0.0.1:7878"
CIM = "http://iec.ch/TC57/CIM100#"
XSD_BOOL = "<http://www.w3.org/2001/XMLSchema#boolean>"
XSD_FLOAT = "<http://www.w3.org/2001/XMLSchema#float>"
PREFIX = f"PREFIX cim: <{CIM}>\n"
G = {p: f"cgmes:model:{p}" for p in ("EQ", "TP", "SSH", "SV")}

QUERIES = {
    "ASK {} (round-trip floor)": "ASK {}",
    "breaker state EQ+SSH": PREFIX
    + f"SELECT ?sw ?name ?open WHERE {{ GRAPH <{G['EQ']}> {{ ?sw a cim:Breaker ; cim:IdentifiedObject.name ?name }} GRAPH <{G['SSH']}> {{ ?sw cim:Switch.open ?open }} }}",
    "breaker -> connectivity node EQ+SSH": PREFIX
    + f"SELECT ?sw ?open ?node WHERE {{ GRAPH <{G['EQ']}> {{ ?sw a cim:Breaker . ?t cim:Terminal.ConductingEquipment ?sw ; cim:Terminal.ConnectivityNode ?node }} GRAPH <{G['SSH']}> {{ ?sw cim:Switch.open ?open }} }}",
    "equipment per bus EQ+TP, GROUP BY": PREFIX
    + f"SELECT ?bus (COUNT(?eq) AS ?n) WHERE {{ GRAPH <{G['TP']}> {{ ?t cim:Terminal.TopologicalNode ?bus }} GRAPH <{G['EQ']}> {{ ?t cim:Terminal.ConductingEquipment ?eq }} }} GROUP BY ?bus",
}


def select(session: requests.Session, query: str) -> dict:
    response = session.post(
        f"{BASE}/query",
        data=query.encode(),
        headers={
            "Content-Type": "application/sparql-query",
            "Accept": "application/sparql-results+json",
        },
        timeout=60,
    )
    response.raise_for_status()
    return response.json(), len(response.content)


def update(session: requests.Session, text: str) -> None:
    response = session.post(
        f"{BASE}/update",
        data=text.encode(),
        headers={"Content-Type": "application/sparql-update"},
        timeout=60,
    )
    response.raise_for_status()


def timed_ms(fn, runs: int = 5) -> float:
    best = float("inf")
    for _ in range(runs):
        start = time.perf_counter()
        fn()
        best = min(best, time.perf_counter() - start)
    return best * 1000


def report(name: str, ms: float, extra: str = "") -> None:
    print(f"  {name:<52}{ms:10.2f} ms  {extra}")


def switches(session) -> list[str]:
    result, _ = select(
        session,
        PREFIX
        + f"SELECT ?sw WHERE {{ GRAPH <{G['SSH']}> {{ ?sw cim:Switch.open ?o }} }}",
    )
    return [b["sw"]["value"] for b in result["results"]["bindings"]]


def set_switches(session, subjects: list[str], value: str) -> None:
    values = " ".join(f'(<{s}> "{value}"^^{XSD_BOOL})' for s in subjects)
    update(
        session,
        PREFIX
        + f"DELETE {{ GRAPH <{G['SSH']}> {{ ?s cim:Switch.open ?o }} }} INSERT {{ GRAPH <{G['SSH']}> {{ ?s cim:Switch.open ?n }} }} "
        f"WHERE {{ VALUES (?s ?n) {{ {values} }} GRAPH <{G['SSH']}> {{ ?s cim:Switch.open ?o }} }}",  # explicit GRAPH: WITH is refused in union mode
    )


def concurrency(subjects: list[str], readers: int = 4, seconds: float = 5.0) -> None:
    total = len(subjects)
    count_open = (
        PREFIX
        + f'SELECT (COUNT(*) AS ?n) WHERE {{ GRAPH <{G["SSH"]}> {{ ?s cim:Switch.open "true"^^{XSD_BOOL} }} }}'
    )

    def run(with_writer: bool) -> None:
        set_switches(requests.Session(), subjects, "true")
        stop = threading.Event()
        latencies: list[float] = []
        partial, torn, writes, errors = [0], [0], [0], []
        lock = threading.Lock()

        def reader() -> None:
            session = requests.Session()
            while not stop.is_set():
                try:
                    start = time.perf_counter()
                    result, _ = select(session, count_open)
                    elapsed = (time.perf_counter() - start) * 1000
                    n = int(result["results"]["bindings"][0]["n"]["value"])
                    # A second query straight after: a consistent refresh would see the same state.
                    again, _ = select(session, count_open)
                    n2 = int(again["results"]["bindings"][0]["n"]["value"])
                    with lock:
                        latencies.append(elapsed)
                        if n not in (0, total):
                            partial[0] += 1
                        if n2 != n:
                            torn[0] += 1
                except Exception as exc:  # noqa: BLE001 - any failure is a result
                    errors.append(f"{type(exc).__name__}: {exc}")

        def writer() -> None:
            session = requests.Session()
            value = False
            while not stop.is_set():
                set_switches(session, subjects, "true" if value else "false")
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
        label = "readers + writer" if with_writer else "readers only"
        print(
            f"    {label:<17} reads={len(latencies):6d} ({len(latencies) / seconds:6.0f}/s) "
            f"p50={statistics.median(latencies):6.2f} ms p99={latencies[int(len(latencies) * 0.99) - 1]:7.2f} ms "
            f"writes={writes[0]:4d} partial-state reads={partial[0]} torn two-query reads={torn[0]} errors={len(errors)}"
        )
        if errors:
            print(f"      first error: {errors[0]}")

    run(False)
    run(True)


def main() -> None:
    session = requests.Session()
    print("Oxigraph server over HTTP on localhost, keep-alive session")
    print(" queries (best of 5)")
    for name, query in QUERIES.items():
        result, size = select(session, query)
        rows = len(result.get("results", {}).get("bindings", []))
        report(
            name,
            timed_ms(lambda q=query: select(session, q)),
            f"{rows} rows, {size / 1000:.1f} kB JSON",
        )

    subjects = switches(session)
    print(" updates over HTTP")
    state = [True]

    def flip() -> None:
        state[0] = not state[0]
        set_switches(session, subjects, "true" if state[0] else "false")

    report(f"flip {len(subjects)} switches, one atomic update", timed_ms(flip))

    flows_result, _ = select(
        session,
        PREFIX
        + f"SELECT ?s WHERE {{ GRAPH <{G['SV']}> {{ ?s cim:SvPowerFlow.p ?p }} }}",
    )
    flows = [b["s"]["value"] for b in flows_result["results"]["bindings"]][:592]
    value = [1.0]

    def change_flows() -> None:
        value[0] += 1.0
        values = " ".join(f'(<{s}> "{value[0]}"^^{XSD_FLOAT})' for s in flows)
        update(
            session,
            PREFIX
            + f"DELETE {{ GRAPH <{G['SV']}> {{ ?s cim:SvPowerFlow.p ?o }} }} INSERT {{ GRAPH <{G['SV']}> {{ ?s cim:SvPowerFlow.p ?n }} }} "
            f"WHERE {{ VALUES (?s ?n) {{ {values} }} GRAPH <{G['SV']}> {{ ?s cim:SvPowerFlow.p ?o }} }}",
        )

    report(
        f"change {len(flows)} SvPowerFlow.p values, one update",
        timed_ms(change_flows),
        f"{len(flows) / timed_ms(change_flows) * 1000:,.0f} values/s",
    )

    print(" concurrency over HTTP: 1 writer, 4 readers, 5 s")
    concurrency(subjects)

    print(" endpoints")
    for path in ("/statements", "/query", "/update", "/store"):
        response = session.post(
            f"{BASE}{path}",
            data=b"",
            headers={"Content-Type": "application/sparql-update"},
            timeout=10,
        )
        print(f"  POST {path:<12} -> HTTP {response.status_code}")


if __name__ == "__main__":
    main()
