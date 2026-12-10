"""History volume and latency on Nordic44 with one SE-style SV commit every 5 s.

Run: uv run pytest -m integration tests/performance/test_history_load.py -s \
       --junitxml=.scratch/history-load.xml
The recorded properties feed the retention decision (spec §12.1).
"""

import random
import statistics
from datetime import UTC, datetime, timedelta
from time import perf_counter

import pytest

from lazycim import CIMRepository, L
from lazycim.history import HistoryConfig

pytestmark = [pytest.mark.integration, pytest.mark.slow]

REVISIONS = 500
T0 = datetime(2026, 12, 8, 0, 0, tzinfo=UTC)


def count(store, where: str) -> int:
    result = store.execute(f"SELECT (COUNT(*) AS ?n) WHERE {{ {where} }}")
    return int(result["results"]["bindings"][0]["n"]["value"])


def load_seconds(store, layout) -> float:
    reader = CIMRepository(
        store, default_namespace="http://iec.ch/TC57/CIM100#", graphs=layout
    )
    started = perf_counter()
    for voltage in reader.query(L.SvVoltages).all():
        voltage.v  # noqa: B018  (the read is what is timed)
    return perf_counter() - started


@pytest.mark.timeout(3600)
def test_500_sv_revisions_on_nordic44(record_property):
    pytest.importorskip("pyoxigraph")
    from lazycim.demo import CorpusUnavailable, load_nordic44

    try:
        repo = load_nordic44(backend="oxigraph", history=HistoryConfig())
    except CorpusUnavailable as error:
        pytest.skip(f"Nordic44 unavailable: {error}")
    store, layout = repo.db, repo.graphs
    sv = layout.model["SV"]
    sv_size = count(store, f"GRAPH <{sv}> {{ ?s ?p ?o }}")
    data_size = count(
        store,
        " ".join(
            [
                "VALUES ?g {",
                *(f"<{g}>" for g in layout.data_graphs),
                "} GRAPH ?g { ?s ?p ?o }",
            ]
        ),
    )
    load_before = load_seconds(store, layout)
    voltages = repo.query(L.SvVoltages).all()
    rng = random.Random(0)
    commit_seconds, times, sv_at = [], [], {}
    for i in range(REVISIONS):
        for voltage in voltages:
            voltage.v = round(voltage.v * (1 + rng.uniform(-0.01, 0.01)), 6)
        t = T0 + timedelta(seconds=5 * i)
        started = perf_counter()
        repo.commit(valid_time=t)
        commit_seconds.append(perf_counter() - started)
        times.append(t)
        if i in (0, 249, 499):
            sv_at[i] = count(store, f"GRAPH <{sv}> {{ ?s ?p ?o }}")

    history_triples = count(
        store,
        'GRAPH ?g { ?s ?p ?o } FILTER(STRSTARTS(STR(?g), "urn:lazycim:history:"))',
    )
    as_of_seconds = {}
    for i in (0, 249, 499):
        for label, profiles in (("all", None), ("SV", ["SV"])):
            started = perf_counter()
            view = repo.history.as_of(times[i], profiles=profiles)
            as_of_seconds[f"{label}@{i}"] = perf_counter() - started
        assert count(view.db, f"GRAPH <{sv}> {{ ?s ?p ?o }}") == sv_at[i]
    load_after = load_seconds(store, layout)

    record_property("data_triples", data_size)
    record_property("sv_triples", sv_size)
    record_property("history_triples", history_triples)
    record_property("history_triples_per_revision", history_triples / REVISIONS)
    record_property("commit_median_s", statistics.median(commit_seconds))
    record_property("commit_p95_s", statistics.quantiles(commit_seconds, n=20)[18])
    for key, value in as_of_seconds.items():
        record_property(f"as_of_{key}_s", value)
    record_property("sv_load_before_s", load_before)
    record_property("sv_load_after_s", load_after)
    print(
        {
            "sv": sv_size,
            "history": history_triples,
            **as_of_seconds,
            "commit_median": statistics.median(commit_seconds),
            "load": (load_before, load_after),
        }
    )

    # genesis + the one checkpoint at seq 500 copy at most every data graph
    # twice; each SV revision stores one full SV snapshot plus its meta record
    # (~40 triples, a generous bound).
    assert history_triples <= 2 * data_size + REVISIONS * (sv_size + 40)
    assert load_after < 2 * load_before + 0.5
