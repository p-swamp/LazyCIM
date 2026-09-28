"""End-to-end tests against the real Nordic44 model and CGMES RDFS profiles.

These pin LazyCIM's behaviour on a genuine grid model with a genuine ontology,
which the hand-built fixtures elsewhere can only approximate. Counts are exact
because both corpora are pinned to a commit SHA.
"""

from __future__ import annotations

import pytest

from lazycim import F, L
from lazycim.lazy import LazyList, LazyObject

CIM = "http://iec.ch/TC57/CIM100#"

#: Nordic44 at the pinned revision.
ACLINESEGMENT_COUNT = 68
SUBSTATION_COUNT = 44

pytestmark = pytest.mark.integration


# ======================================================
# The shipped backend
# ======================================================


def test_the_shipped_backend_loads_every_profile(nordic44_backend):
    """RdflibGraphBackend merges the CIM/XML profiles into one graph."""
    assert len(nordic44_backend.graph) > 20_000


def test_the_shipped_backend_answers_sparql(nordic44_backend):
    result = nordic44_backend.execute(
        f"SELECT (COUNT(?s) AS ?n) WHERE {{ ?s a <{CIM}ACLineSegment> }}"
    )

    assert int(result["results"]["bindings"][0]["n"]["value"]) == ACLINESEGMENT_COUNT


def test_profiles_share_resources_across_files(nordic44_backend):
    """A Terminal declared in EQ carries state from SSH and SV on the same URI."""
    result = nordic44_backend.execute(
        f"""
        SELECT (COUNT(DISTINCT ?t) AS ?n) WHERE {{
            ?t a <{CIM}Terminal> .
            ?sv <{CIM}SvPowerFlow.Terminal> ?t .
        }}
        """
    )

    assert int(result["results"]["bindings"][0]["n"]["value"]) > 0


# ======================================================
# Querying
# ======================================================


def test_counting_a_cim_class(nordic44_repository):
    repo, _ = nordic44_repository

    assert repo.query(L.ACLineSegments).count() == ACLINESEGMENT_COUNT
    assert repo.query(L.Substations).count() == SUBSTATION_COUNT


def test_materializing_every_line(nordic44_repository):
    repo, _ = nordic44_repository

    lines = repo.query(L.ACLineSegments).all()

    assert len(lines) == ACLINESEGMENT_COUNT
    assert all(type(line).__name__ == "ACLineSegment" for line in lines)
    assert all(line.mRID for line in lines)


def test_filtering_by_name(nordic44_repository):
    repo, _ = nordic44_repository

    hjalta = repo.query(L.ACLineSegments).where(F.name.contains("HJALTA")).all()

    assert hjalta
    assert all("HJALTA" in line.name for line in hjalta)


def test_combining_filters(nordic44_repository):
    repo, _ = nordic44_repository

    matches = (
        repo.query(L.ACLineSegments)
        .where(F.name.contains("HJALTA") | F.name.contains("KRISTIAN"))
        .all()
    )

    assert len(matches) > 1
    assert all("HJALTA" in line.name or "KRISTIAN" in line.name for line in matches)


def test_first_and_exists(nordic44_repository):
    repo, _ = nordic44_repository

    assert repo.query(L.ACLineSegments).exists() is True
    assert repo.query(L.ACLineSegments).first() is not None
    assert repo.query(L.ACLineSegments).where(F.name == "NOT A LINE").exists() is False


# ======================================================
# Ontology-driven typing
# ======================================================


def test_the_real_ontology_drives_the_generated_model(nordic44_repository):
    """Fields come from the CGMES RDFS profiles, not just from observed data."""
    repo, _ = nordic44_repository

    line = repo.query(L.ACLineSegments).first()
    fields = type(line).model_fields

    assert "mRID" in fields
    assert "name" in fields
    # Declared by the Equipment profile on Conductor/ACLineSegment.
    assert {"r", "x", "length"} & set(fields)


def test_the_inheritance_chain_is_discovered(nordic44_repository):
    repo, _ = nordic44_repository

    chain = repo._inheritance_chain(f"{CIM}ACLineSegment")

    assert chain[0] == f"{CIM}ACLineSegment"
    assert f"{CIM}Conductor" in chain
    assert f"{CIM}IdentifiedObject" in chain


def test_the_real_ontology_is_small_enough_to_index(nordic44_repository):
    """The three projections a bulk ontology index would need stay tiny.

    Full CGMES RDFS is tens of megabytes, but almost all of it is labels and
    annotations. What the schema layer actually reads is a few hundred rows.
    """
    repo, _ = nordic44_repository

    subclasses = repo._query(
        "SELECT (COUNT(*) AS ?n) WHERE "
        "{ ?c <http://www.w3.org/2000/01/rdf-schema#subClassOf> ?p }"
    )
    domains = repo._query(
        "SELECT (COUNT(*) AS ?n) WHERE "
        "{ ?p <http://www.w3.org/2000/01/rdf-schema#domain> ?d }"
    )

    assert int(subclasses[0]["n"]) < 5_000
    assert int(domains[0]["n"]) < 20_000


# ======================================================
# Navigation
# ======================================================


def test_walking_from_a_line_to_its_connectivity_nodes(nordic44_repository):
    repo, _ = nordic44_repository

    line = repo.query(L.ACLineSegments).where(F.name.contains("HJALTA")).first()
    terminals = line.Terminals

    assert isinstance(terminals, LazyList)
    assert len(terminals) == 2

    for terminal in terminals:
        node = terminal.ConnectivityNode
        assert isinstance(node, LazyObject)
        assert node.name


def test_reverse_relationships_resolve_on_real_data(nordic44_repository):
    """Terminals are found through Terminal.ConductingEquipment pointing back."""
    repo, _ = nordic44_repository

    line = repo.query(L.ACLineSegments).first()

    assert len(line.Terminals) == 2
    for terminal in line.Terminals:
        assert terminal.ConductingEquipment == line


def test_navigation_is_lazy(nordic44_repository):
    repo, store = nordic44_repository
    line = repo.query(L.ACLineSegments).first()

    terminals = line.Terminals
    store.reset_counts()

    assert len(terminals) == 2
    assert store.query_count == 0  # len() reads the URI list, loading nothing


def test_traversing_a_collection_in_a_query(nordic44_repository):
    repo, _ = nordic44_repository

    nodes = repo.query(L.ACLineSegments).Terminals.all()

    assert len(nodes) == ACLINESEGMENT_COUNT * 2
    assert all(type(node).__name__ == "Terminal" for node in nodes)


# ======================================================
# DataFrames
# ======================================================


def test_dataframe_of_scalar_columns(nordic44_repository):
    repo, _ = nordic44_repository

    frame = repo.query(L.ACLineSegments).to_dataframe(name=F.name, mrid=F.mRID)

    assert frame.shape == (ACLINESEGMENT_COUNT, 2)
    assert frame["mrid"].notna().all()
    assert frame["name"].str.contains("HJALTA").any()


def test_dataframe_across_a_relationship(nordic44_repository):
    repo, _ = nordic44_repository

    frame = (
        repo.query(L.ACLineSegments)
        .where(F.name.contains("HJALTA"))
        .to_dataframe(name=F.name, nodes=F.Terminals.ConnectivityNode.name)
    )

    assert not frame.empty
    assert frame["nodes"].apply(len).eq(2).all()


def test_dataframe_projects_the_cim_class(nordic44_repository):
    repo, _ = nordic44_repository

    frame = repo.query(L.ACLineSegments).to_dataframe(
        cls=F.cim_class, cls_uri=F.cim_class_uri
    )

    assert set(frame["cls"]) == {"ACLineSegment"}
    assert set(frame["cls_uri"]) == {f"{CIM}ACLineSegment"}


def test_dataframe_indexed_projection(nordic44_repository):
    repo, _ = nordic44_repository

    frame = repo.query(L.ACLineSegments).to_dataframe(
        first_terminal=F.Terminals[0].mRID,
        second_terminal=F.Terminals[1].mRID,
    )

    assert frame["first_terminal"].notna().all()
    assert frame["second_terminal"].notna().all()
    assert (frame["first_terminal"] != frame["second_terminal"]).all()


# ======================================================
# Writing
# ======================================================


def test_creating_modifying_and_rolling_back(nordic44_repository):
    repo, _ = nordic44_repository
    line = repo.query(L.ACLineSegments).first()
    original = line.name

    line.name = "RENAMED FOR TEST"

    assert repo.status().has_changes is True

    repo.rollback()

    assert line.name == original
    assert repo.status().has_changes is False


def test_committing_a_modification_reaches_the_graph(nordic44_repository):
    repo, store = nordic44_repository
    line = repo.query(L.ACLineSegments).first()
    original = line.name

    try:
        line.name = "RENAMED FOR TEST"
        repo.commit()

        rows = repo._query(
            f"SELECT ?n WHERE {{ <{line.uri}> <{CIM}IdentifiedObject.name> ?n }}"
        )
        assert [row["n"] for row in rows] == ["RENAMED FOR TEST"]
    finally:
        # The graph is session-scoped, so the edit has to be undone.
        store.remove_triple(line.uri, f"{CIM}IdentifiedObject.name", "RENAMED FOR TEST")
        store.add_triple(line.uri, f"{CIM}IdentifiedObject.name", original)


# ======================================================
# Cost on real data
# ======================================================


def test_materializing_every_line_is_bounded(nordic44_repository):
    """Materializing the whole model costs a handful of queries, not one each.

    This is the headline property on real data: 68 ACLineSegments load in a
    bounded number of round trips rather than upwards of 200.
    """
    repo, store = nordic44_repository
    repo.query(L.ACLineSegments).count()  # Warm the ontology caches.
    store.reset_counts()

    lines = repo.query(L.ACLineSegments).all()

    assert len(lines) == ACLINESEGMENT_COUNT
    assert store.query_count < 20


def test_a_relationship_dataframe_is_bounded(nordic44_repository):
    """A projection across a relationship is bounded by path depth, not rows.

    68 lines, each with two terminals and a connectivity node each, in a
    handful of queries rather than several hundred.
    """
    repo, store = nordic44_repository
    repo.query(L.ACLineSegments).count()
    store.reset_counts()

    frame = repo.query(L.ACLineSegments).to_dataframe(
        name=F.name, node=F.Terminals.ConnectivityNode.name
    )

    assert len(frame) == ACLINESEGMENT_COUNT
    assert store.query_count < 30
