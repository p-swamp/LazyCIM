import sys

import pytest
from rdflib import Literal, URIRef

from lazycim import GraphLayout, L
from lazycim.history import (
    BeforeGenesisError,
    HistoryConfig,
    HistoryNotEnabledError,
    ReadOnlyRepositoryError,
)

from ...fixtures.cgmes_mini import CIM
from ...fixtures.history import LAYOUT, at, dump, flip_breaker, history_repo
from ...fixtures.named_graphs import model_graph

pytest.importorskip("pyoxigraph", reason="as_of needs the oxigraph extra")


def test_the_view_holds_the_state_valid_then(backend, repo):
    open_then = flip_breaker(repo).open
    repo.commit(valid_time=at(1))
    expected = dump(backend, LAYOUT.data_graphs)
    flip_breaker(repo)
    repo.commit(valid_time=at(2))

    view = repo.history.as_of(at(1.5))

    assert dump(view.db, LAYOUT.data_graphs) == expected
    assert view.query(L.Breakers).first().open is open_then
    # follows a reference
    assert view.query(L.Terminals).first().ConductingEquipment.name is not None
    assert view.read_only is True
    assert view.graphs == LAYOUT


def test_the_view_has_the_schema_and_namespace_settings(backend):
    repo = history_repo(backend, namespaces={"cim": CIM}, search_order=("cim",))
    flip_breaker(repo)
    repo.commit(valid_time=at(1))

    view = repo.history.as_of(at(1))

    assert dump(view.db, LAYOUT.schema_graphs) == dump(backend, LAYOUT.schema_graphs)
    assert view.default_namespace == repo.default_namespace
    assert view.namespaces["cim"].uri == CIM


def test_the_view_is_read_only(repo):
    flip_breaker(repo)
    repo.commit(valid_time=at(1))
    view = repo.history.as_of(at(1))

    with pytest.raises(ReadOnlyRepositoryError):
        flip_breaker(view)
    with pytest.raises(HistoryNotEnabledError):
        view.history


def test_profiles_restrict_the_layout(repo):
    flip_breaker(repo)
    repo.commit(valid_time=at(1))

    view = repo.history.as_of(at(1), profiles=["SSH"])

    assert view.graphs == GraphLayout(
        model={"SSH": model_graph("SSH")}, schema=LAYOUT.schema
    )
    assert view.db.graph_names() == sorted([model_graph("SSH"), *LAYOUT.schema_graphs])


def test_an_unknown_profile_is_a_key_error(repo):
    flip_breaker(repo)
    repo.commit(valid_time=at(1))

    with pytest.raises(KeyError, match=r"SV"):
        repo.history.as_of(at(1), profiles=["SV"])


def test_before_genesis_and_naive_times_are_refused(repo):
    flip_breaker(repo)
    repo.commit(valid_time=at(1))

    with pytest.raises(BeforeGenesisError):
        repo.history.as_of(at(0))
    with pytest.raises(ValueError, match=r"^t must be timezone-aware$"):
        repo.history.as_of(at(1).replace(tzinfo=None))


def test_without_pyoxigraph_as_of_names_the_extra(repo, monkeypatch):
    flip_breaker(repo)
    repo.commit(valid_time=at(1))
    monkeypatch.setitem(sys.modules, "pyoxigraph", None)
    monkeypatch.delitem(sys.modules, "lazycim.backends.oxigraph", raising=False)

    with pytest.raises(ImportError, match=r"lazycim\[oxigraph\]"):
        repo.history.as_of(at(1))


def by_value(graphs: dict) -> dict:
    """Each triple with a typed literal read as its value: Oxigraph, which holds
    the view, writes ``"0.050"^^xsd:double`` as ``"0.05"``."""

    def term(o):
        if isinstance(o, Literal) and o.datatype is not None:
            return ("typed", o.datatype, o.toPython())
        return o

    return {
        g: frozenset((s, p, term(o)) for s, p, o in triples)
        for g, triples in graphs.items()
    }


def test_odd_literals_survive_as_of(backend, repo):
    line = repo.query(L.ACLineSegments).first()
    double = URIRef("http://www.w3.org/2001/XMLSchema#double")
    typed = (
        URIRef(line.uri),
        URIRef(f"{CIM}ACLineSegment.x"),
        Literal("0.050", datatype=double, normalize=False),
    )
    backend.update(
        f"INSERT DATA {{ GRAPH <{model_graph('EQ')}> "
        f"{{ {' '.join(t.n3() for t in typed)} }} }}"
    )
    odd = 'two\nlines with "quotes" and \\ backslash, ÆØÅ'
    line.name = odd
    repo.commit(valid_time=at(1))
    expected = dump(backend, LAYOUT.data_graphs)
    line.name = "LINE-1"
    repo.commit(valid_time=at(2))

    view = repo.history.as_of(at(1))

    viewed = dump(view.db, LAYOUT.data_graphs)
    assert by_value(viewed) == by_value(expected)
    eq = viewed[model_graph("EQ")]
    assert (URIRef(line.uri), URIRef(f"{CIM}IdentifiedObject.name"), Literal(odd)) in eq
    assert (typed[0], typed[1], ("typed", double, 0.05)) in by_value({"EQ": eq})["EQ"]


def test_a_profile_with_no_data_is_an_empty_graph(backend, monkeypatch):
    # rdflib would fetch a FROM graph it does not hold from the network.
    monkeypatch.setattr("rdflib.plugins.sparql.SPARQL_LOAD_GRAPHS", False)
    layout = GraphLayout(
        model={**LAYOUT.model, "SV": model_graph("SV")}, schema=LAYOUT.schema
    )
    repo = history_repo(backend, graphs=layout)
    flip_breaker(repo)
    repo.commit(valid_time=at(1))

    view = repo.history.as_of(at(1), profiles=["SSH", "SV"])

    assert dump(view.db, [model_graph("SV")]) == {model_graph("SV"): frozenset()}


def test_a_commit_during_reverse_replay_is_noticed_and_retried(backend, monkeypatch):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=None))
    expected = {}
    for minute in range(1, 6):
        flip_breaker(repo)
        repo.commit(valid_time=at(minute))
        expected[minute] = dump(backend, LAYOUT.data_graphs)
    other = history_repo(backend)
    history = repo.history
    original = history._store.graph_triples

    def commit_then_read(graph):
        # Another writer commits after as_of planned on head 5 and before it
        # reads the live graph. Its change (a terminal, not the breaker) does
        # not trip the replay guard, so only the head check can notice it.
        if graph == model_graph("SSH") and other.history.head().seq == 5:
            terminal = other.query(L.Terminals).first()
            terminal.connected = not terminal.connected
            other.commit(valid_time=at(6))
        return original(graph)

    monkeypatch.setattr(history._store, "graph_triples", commit_then_read)

    view = history.as_of(at(4))

    assert dump(view.db, LAYOUT.data_graphs) == expected[4]


def test_a_head_that_keeps_moving_ends_in_forward_replay(backend, monkeypatch):
    repo = history_repo(backend, HistoryConfig(checkpoint_every=None))
    expected = {}
    for minute in range(1, 6):
        flip_breaker(repo)
        repo.commit(valid_time=at(minute))
        expected[minute] = dump(backend, LAYOUT.data_graphs)
    other = history_repo(backend)
    history = repo.history
    original = history._store.graph_triples
    reads = []

    def commit_on_every_live_read(graph):
        if graph == model_graph("SSH"):
            reads.append(graph)
            terminal = other.query(L.Terminals).first()
            terminal.connected = not terminal.connected
            other.commit(valid_time=at(5 + len(reads)))
        return original(graph)

    monkeypatch.setattr(history._store, "graph_triples", commit_on_every_live_read)

    view = history.as_of(at(4))

    assert len(reads) == 3  # three reverse attempts, then forward only
    assert dump(view.db, LAYOUT.data_graphs) == expected[4]
