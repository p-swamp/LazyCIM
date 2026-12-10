"""The mini exchange in named graphs, ready for history tests, and ways to look inside."""

from __future__ import annotations

from collections.abc import Iterable
from datetime import UTC, datetime, timedelta

import pytest
from rdflib import Literal
from rdflib.term import Node

from lazycim import CIMRepository, GraphLayout, L
from lazycim._rdf import Term
from lazycim.history import HistoryConfig, vocab
from lazycim.models import DynamicCIMObject

from .cgmes_mini import CIM, VOCABULARY_FILES
from .named_graphs import (
    MODEL_FILES,
    DatasetSparqlBackend,
    cgmes_dataset,
    model_graph,
    schema_graph,
)

PROFILES = ("EQ", "SSH", "TP")
LAYOUT = GraphLayout(
    model={k: model_graph(k) for k in PROFILES},
    schema={k: schema_graph(k) for k in PROFILES},
)
T0 = datetime(2026, 12, 8, 10, 0, tzinfo=UTC)
STORE_KINDS = ("dataset-union", "dataset", "oxigraph-union", "oxigraph")


def at(minutes: float) -> datetime:
    return T0 + timedelta(minutes=minutes)


def make_store(kind: str):
    if kind.startswith("dataset"):
        return DatasetSparqlBackend(cgmes_dataset(union=kind == "dataset-union"))
    pytest.importorskip("pyoxigraph", reason="needs the oxigraph extra")
    from lazycim.backends.oxigraph import OxigraphBackend

    backend = OxigraphBackend(union=kind == "oxigraph-union")
    backend.load_profiles(MODEL_FILES)
    backend.load_vocabularies(VOCABULARY_FILES)
    return backend


def history_repo(
    backend, config: HistoryConfig | None = None, **options
) -> CIMRepository:
    options.setdefault("graphs", LAYOUT)
    return CIMRepository(
        backend, default_namespace=CIM, history=config or HistoryConfig(), **options
    )


def select(backend, sparql: str) -> list[dict[str, str]]:
    bindings = backend.execute(sparql)["results"]["bindings"]
    return [{k: v["value"] for k, v in row.items()} for row in bindings]


def dump(
    backend, graphs: Iterable[str]
) -> dict[str, frozenset[tuple[Node, Node, Node]]]:
    """Every triple of each graph, as rdflib terms, read the same way from any backend."""
    out = {}
    for graph in graphs:
        bindings = backend.execute(
            f"SELECT ?s ?p ?o WHERE {{ GRAPH <{graph}> {{ ?s ?p ?o }} }}"
        )["results"]["bindings"]
        out[graph] = frozenset(
            tuple(Term.from_binding(row[k]).to_rdflib() for k in ("s", "p", "o"))
            for row in bindings
        )
    return out


def by_value(graphs: dict) -> dict:
    """:func:`dump` output with each typed literal read as its value.

    Stores rewrite a typed literal's lexical form: Oxigraph, which holds an
    ``as_of`` view, writes ``"0.050"^^xsd:double`` as ``"0.05"``, and Jena as
    ``"5.0E-2"``.
    """

    def term(o):
        if isinstance(o, Literal) and o.datatype is not None:
            return ("typed", o.datatype, o.toPython())
        return o

    return {
        g: frozenset((s, p, term(o)) for s, p, o in triples)
        for g, triples in graphs.items()
    }


def deltas_of(backend, rev_id: str, config: HistoryConfig | None = None):
    """{profile: {"added"|"removed"|"snapshot"|"checkpoint"|"policy": value}} of one revision."""
    config = config or HistoryConfig()
    rows = select(
        backend,
        f"""SELECT ?profile ?key ?value WHERE {{ GRAPH <{config.meta_graph()}> {{
              <{rev_id}> <{vocab.DELTA}> ?d . ?d <{vocab.PROFILE}> ?profile ; ?key ?value .
              FILTER(?key != <{vocab.PROFILE}>) }} }}""",
    )
    out: dict[str, dict[str, str]] = {}
    for row in rows:
        out.setdefault(row["profile"], {})[row["key"].rsplit("#", 1)[1]] = row["value"]
    return out


def flip_breaker(repo: CIMRepository) -> DynamicCIMObject:
    breaker = repo.query(L.Breakers).first()
    breaker.open = not breaker.open
    return breaker


NAMES = ["LINE-1", "renamed", 'quote " back\\slash\nnewline', "ÆØÅ"]


def rename_line(repo, rng, created):
    # includes a revert to the original name
    repo.query(L.ACLineSegments).first().name = rng.choice(NAMES)


def set_resistance(repo, rng, created):
    repo.query(L.ACLineSegments).first().r = rng.choice([0.05, 0.1, 0.123456789])


def toggle_terminal(repo, rng, created):
    terminal = rng.choice(repo.query(L.Terminals).all())
    terminal.connected = not terminal.connected


def create_node(repo, rng, created):
    created.append(repo.L.ConnectivityNode(name=f"CN-{rng.randrange(1000)}"))


def delete_node(repo, rng, created):
    pending = {o.uri for o in repo.status().created}
    committed = [n for n in created if n.uri not in pending]
    pool = committed or repo.query(L.ConnectivityNodes).all()
    if pool:
        node = rng.choice(pool)
        repo.delete(node)
        if node in created:
            created.remove(node)


def flip_breaker_edit(repo, rng, created):
    flip_breaker(repo)


EDITS = [
    flip_breaker_edit,
    rename_line,
    set_resistance,
    toggle_terminal,
    create_node,
    delete_node,
]
