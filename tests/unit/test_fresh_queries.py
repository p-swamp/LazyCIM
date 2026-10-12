"""The ``fresh`` option: make one query read what the store holds now.

Results come from the repository cache, so a commit made through another
repository is invisible until something refreshes it. ``fresh=True`` refreshes
exactly what the query touches, in place and in batches, and nothing else.
"""

import pytest

from lazycim import CIMRepository, F, L

from ..conftest import RecordingRDFStore, set_literal
from ..fixtures.graphs import CIM, synthetic_cim_graph

NAME = f"{CIM}IdentifiedObject.name"
LENGTH = f"{CIM}Conductor.length"


@pytest.fixture
def synthetic():
    def _make(n_lines: int = 3):
        store = RecordingRDFStore(synthetic_cim_graph(n_lines))
        repo = CIMRepository(store, default_namespace=CIM)
        # Warm the ontology so the measurement is about the data alone.
        repo.query(L.ACLineSegments).count()
        repo._predicates.named(CIM, "name")
        return repo, store

    return _make


# ======================================================
# Values
# ======================================================


def test_a_dataframe_is_stale_without_fresh(synthetic):
    repo, store = synthetic()
    repo.query(L.ACLineSegments).to_dataframe(name=F.name)
    set_literal(store, "http://grid/line-0", NAME, "RENAMED")

    frame = repo.query(L.ACLineSegments).to_dataframe(name=F.name)

    assert "RENAMED" not in set(frame["name"])


def test_fresh_reads_a_value_another_writer_changed(synthetic):
    repo, store = synthetic()
    repo.query(L.ACLineSegments).to_dataframe(name=F.name)
    set_literal(store, "http://grid/line-0", NAME, "RENAMED")

    frame = repo.query(L.ACLineSegments).to_dataframe(fresh=True, name=F.name)

    assert "RENAMED" in set(frame["name"])


def test_fresh_reads_a_value_several_hops_away(synthetic):
    repo, store = synthetic()
    repo.query(L.ACLineSegments).to_dataframe(node=F.Terminals.ConnectivityNode.name)
    set_literal(store, "http://grid/cn-0-0", NAME, "NEW NODE")

    frame = repo.query(L.ACLineSegments).to_dataframe(
        fresh=True, node=F.Terminals.ConnectivityNode.name
    )

    assert "NEW NODE" in {name for names in frame["node"] for name in names}


def test_fresh_covers_an_automatic_projection(synthetic):
    repo, store = synthetic()
    repo.query(L.ACLineSegments).to_dataframe()
    set_literal(store, "http://grid/line-0", LENGTH, "99.0")

    frame = repo.query(L.ACLineSegments).to_dataframe(fresh=True)

    assert 99.0 in set(frame["length"])


def test_fresh_keeps_the_objects_callers_hold(synthetic):
    repo, store = synthetic()
    line = repo.from_uri("http://grid/line-0")
    set_literal(store, "http://grid/line-0", NAME, "RENAMED")

    repo.query(L.ACLineSegments).to_dataframe(fresh=True, name=F.name)

    assert line.name == "RENAMED"
    assert repo.from_uri("http://grid/line-0") is line


def test_all_is_stale_without_fresh_and_current_with_it(synthetic):
    repo, store = synthetic()
    repo.query(L.ACLineSegments).all()
    set_literal(store, "http://grid/line-0", NAME, "RENAMED")

    # The objects are shared and updated in place, so read before refreshing.
    stale_names = {line.name for line in repo.query(L.ACLineSegments).all()}
    current_names = {line.name for line in repo.query(L.ACLineSegments).all(fresh=True)}

    assert "RENAMED" not in stale_names
    assert "RENAMED" in current_names


def test_first_reads_the_current_value_with_fresh(synthetic):
    repo, store = synthetic()
    first = repo.query(L.ACLineSegments).first()
    set_literal(store, first.uri, NAME, "RENAMED")

    assert repo.query(L.ACLineSegments).first().name != "RENAMED"
    assert repo.query(L.ACLineSegments).first(fresh=True).name == "RENAMED"


def test_a_pending_edit_survives_a_fresh_query(synthetic):
    repo, store = synthetic()
    line = repo.from_uri("http://grid/line-0")
    line.name = "MINE"
    set_literal(store, "http://grid/line-1", NAME, "THEIRS")

    repo.query(L.ACLineSegments).to_dataframe(fresh=True, name=F.name)

    assert line.name == "MINE"
    assert repo.status().modified


def test_fresh_leaves_what_the_query_does_not_touch_alone(synthetic):
    repo, store = synthetic()
    terminal = repo.from_uri("http://grid/terminal-0-0")
    set_literal(store, "http://grid/terminal-0-0", NAME, "RENAMED")

    repo.query(L.ACLineSegments).to_dataframe(fresh=True, name=F.name)

    assert terminal.name != "RENAMED"


# ======================================================
# Cost
# ======================================================


def fresh_cost(synthetic, n_lines: int, **columns) -> int:
    repo, _ = synthetic(n_lines)
    repo.query(L.ACLineSegments).to_dataframe(**columns)
    with repo.measure() as work:
        repo.query(L.ACLineSegments).to_dataframe(fresh=True, **columns)
    return work.queries


def test_fresh_costs_the_same_whatever_the_row_count(synthetic):
    columns = {"name": F.name, "node": F.Terminals.ConnectivityNode.name}

    assert fresh_cost(synthetic, 4, **columns) == fresh_cost(synthetic, 24, **columns)


def test_fresh_costs_the_same_for_an_automatic_projection(synthetic):
    assert fresh_cost(synthetic, 4) == fresh_cost(synthetic, 24)


def test_fresh_refreshes_each_object_once_per_query(synthetic):
    """Two columns reaching the same objects must not refresh them twice."""
    repo, _ = synthetic(3)
    repo.query(L.ACLineSegments).to_dataframe(a=F.Terminals.name, b=F.Terminals.mRID)

    with repo.measure() as work:
        repo.query(L.ACLineSegments).to_dataframe(
            fresh=True, a=F.Terminals.name, b=F.Terminals.mRID
        )

    assert work.objects_refreshed == len(
        {key for key, obj in repo.object_cache.items() if obj.uri == key}
    )


def test_a_query_without_fresh_refreshes_nothing(synthetic):
    repo, _ = synthetic()
    repo.query(L.ACLineSegments).to_dataframe(name=F.name)

    with repo.measure() as work:
        repo.query(L.ACLineSegments).to_dataframe(name=F.name)

    assert work.objects_refreshed == 0


# ======================================================
# The option itself
# ======================================================


def test_fresh_is_not_a_projection_column(synthetic):
    repo, _ = synthetic()

    with pytest.raises(TypeError, match="fresh"):
        repo.query(L.ACLineSegments).to_dataframe(fresh=F.name)


def test_fresh_must_be_a_bool(synthetic):
    repo, _ = synthetic()

    with pytest.raises(TypeError, match="fresh"):
        repo.query(L.ACLineSegments).all(fresh="yes")
