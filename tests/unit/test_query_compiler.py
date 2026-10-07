"""Unit tests for CIMQuery's compilation, validation and projection helpers."""

import pandas as pd
import pytest

from lazycim import CIMRepository, F, L
from lazycim.expressions import Expression, Path
from lazycim.lazy import LazyList, LazyObject
from lazycim.query import CIMQuery, _SparqlCompiler

from ..conftest import RecordingRDFStore
from ..fixtures.graphs import (
    CIM,
    graph_from_triples,
    sample_cim_graph,
    topology_graph,
)

LINE_URI = "http://grid/Line_1"


@pytest.fixture
def repo() -> CIMRepository:
    return CIMRepository(RecordingRDFStore(topology_graph()))


@pytest.fixture
def compiler(repo) -> _SparqlCompiler:
    return _SparqlCompiler(repo, CIM, "ConnectivityNode")


# ======================================================
# Query construction
# ======================================================


def test_traversal_rejects_private_names(repo):
    with pytest.raises(AttributeError, match=r"^_private$"):
        repo.query(L.ConnectivityNodes)._private


def test_where_requires_an_expression(repo):
    with pytest.raises(
        TypeError, match=r"^where\(\) expects a CIM filter expression built from F\.$"
    ):
        repo.query(L.ConnectivityNodes).where("name == 'A'")


def test_an_expression_of_no_known_kind_has_no_indexed_path():
    assert CIMQuery._has_indexed_path(Expression()) is False


def test_where_rejects_indexed_paths(repo):
    """Indexing has no SPARQL equivalent, so it is confined to projections."""
    with pytest.raises(ValueError, match="Indexed CIM paths"):
        repo.query(L.ConnectivityNodes).where(F.Terminals[0].name == "A")


@pytest.mark.parametrize(
    "expression",
    [
        F.Terminals[0].name == "A",
        F.Terminals[0].name.contains("A"),
        F.Terminals[0].name.has(),
        F.Terminals[0].count > 1,
        F.Terminals.any(F.Nested[0].name == "A"),
        ~(F.Terminals[0].name == "A"),
        (F.name == "A") & (F.Terminals[0].name == "B"),
        (F.Terminals[0].name == "B") & (F.name == "A"),
        (F.name == "A") | (F.Terminals[0].name == "B"),
    ],
)
def test_indexed_paths_are_detected_through_every_expression_kind(repo, expression):
    with pytest.raises(
        ValueError,
        match=r"^Indexed CIM paths are supported only in dataframe projections\.$",
    ):
        repo.query(L.ConnectivityNodes).where(expression)


def test_unindexed_expressions_are_accepted(repo):
    query = repo.query(L.ConnectivityNodes).where(~(F.name == "A") | F.Terminals.has())

    assert isinstance(query, CIMQuery)


# ======================================================
# Empty queries short-circuit
# ======================================================


def test_an_empty_uri_query_matches_nothing(repo):
    query = CIMQuery(repo, ())

    assert query.all() == []
    assert query.first() is None
    assert query.exists() is False


def test_an_empty_uri_query_produces_an_empty_dataframe(repo):
    frame = CIMQuery(repo, ()).to_dataframe(node=F.name)

    assert list(frame.columns) == ["node"]
    assert frame.empty


def test_an_empty_uri_query_without_columns_produces_an_empty_dataframe(repo):
    assert CIMQuery(repo, ()).to_dataframe().empty


# ======================================================
# Projection validation
# ======================================================


def test_dataframe_rejects_a_negative_depth(repo):
    with pytest.raises(ValueError, match="non-negative integer"):
        repo.query(L.ConnectivityNodes).to_dataframe(depth=-1)


def test_dataframe_rejects_a_non_integer_depth(repo):
    with pytest.raises(ValueError, match="non-negative integer"):
        repo.query(L.ConnectivityNodes).to_dataframe(depth="1")


def test_dataframe_rejects_a_column_that_is_not_a_path(repo):
    with pytest.raises(TypeError, match="must be a Path built from F"):
        repo.query(L.ConnectivityNodes).to_dataframe(node="name")


@pytest.mark.parametrize("root", [5, -5])
def test_dataframe_rejects_a_scope_index_outside_the_query(repo, root):
    with pytest.raises(ValueError, match="outside the query path"):
        repo.query(L.ConnectivityNodes).to_dataframe(node=F.Path(root).name)


def test_scope_index_resolution(repo):
    """None and -1 both mean "the current scope"; negatives count back from it."""
    query = repo.query(L.ConnectivityNodes).Terminals

    assert query._resolve_scope_index(Path(root=None), 2) == 1
    assert query._resolve_scope_index(Path(root=-1), 2) == 1
    assert query._resolve_scope_index(Path(root=-2), 2) == 0
    assert query._resolve_scope_index(Path(root=0), 2) == 0
    assert query._resolve_scope_index(Path(root=1), 3) == 1


def test_a_scope_index_equal_to_the_scope_count_is_outside(repo):
    query = repo.query(L.ConnectivityNodes).Terminals

    with pytest.raises(
        ValueError, match=r"^Path index 2 is outside the query path with 2 objects\.$"
    ):
        query._resolve_scope_index(Path(root=2), 2)


# ======================================================
# Path evaluation
# ======================================================


def test_evaluating_a_path_on_a_missing_object_yields_none(repo):
    query = repo.query(L.ConnectivityNodes)

    assert query._evaluate_path(None, F.name) is None


def test_indexing_a_scalar_is_rejected(repo):
    node = repo.from_mRID("CN-ARENDAL")
    query = repo.query(L.ConnectivityNodes)

    with pytest.raises(TypeError, match="Cannot apply a collection index"):
        query._evaluate_path(node, F.name[0])


def test_an_out_of_range_index_yields_none(repo):
    node = repo.from_mRID("CN-ARENDAL")
    query = repo.query(L.ConnectivityNodes)

    assert query._evaluate_path(node, F.Terminals[99].name) is None


def test_a_missing_collection_yields_an_empty_list(repo):
    """A capitalized plural that resolves to nothing reads as empty, not missing."""
    node = repo.from_mRID("CN-ARENDAL")
    query = repo.query(L.ConnectivityNodes)

    assert query._evaluate_path(node, F.Transformers.name) == []


def test_a_missing_scalar_yields_none(repo):
    node = repo.from_mRID("CN-ARENDAL")
    query = repo.query(L.ConnectivityNodes)

    assert query._evaluate_path(node, F.nonsense) is None


def test_class_projection_of_a_missing_value_is_none(repo):
    query = repo.query(L.ConnectivityNodes)

    assert query._resolve_cim_class(None, "name") is None


def test_class_projection_falls_back_to_the_default_namespace():
    """Without a stored rdf:type, the URI is rebuilt from the namespace."""
    repo = CIMRepository(RecordingRDFStore(sample_cim_graph()), default_namespace=CIM)
    query = repo.query(L.ACLineSegments)
    line = repo.from_uri(LINE_URI)
    line._rdf_type = None

    assert query._resolve_cim_class(line, "uri") == f"{CIM}ACLineSegment"


def test_related_objects_flatten_to_their_mrid_or_else_their_uri(repo):
    """Whether held directly, behind a proxy, or in a collection."""
    node = repo.from_mRID("CN-ARENDAL")
    unnamed = repo.from_mRID("TERM-A2")
    object.__setattr__(unnamed, "mRID", None)
    query = repo.query(L.ConnectivityNodes)

    assert query._flatten_value(node) == "CN-ARENDAL"
    assert query._flatten_value(unnamed) == unnamed.uri
    assert query._flatten_value(LazyObject(repo, node.uri)) == "CN-ARENDAL"
    assert query._flatten_value(LazyList(repo, [node.uri, unnamed.uri])) == [
        "CN-ARENDAL",
        unnamed.uri,
    ]
    assert query._flatten_value([node, "plain"]) == ["CN-ARENDAL", "plain"]


# ======================================================
# Automatic projection
# ======================================================


def test_automatic_projection_of_no_objects_is_empty(repo):
    assert repo.query(L.ConnectivityNodes)._automatic_projection({}, 0) == {}


def test_automatic_projection_prefixes_by_traversal_segment(repo):
    frame = repo.query(L.ConnectivityNodes).Terminals.to_dataframe(depth=1)

    assert any(column.startswith("root.") for column in frame.columns)


def test_automatic_projection_skips_missing_scopes(repo):
    query = repo.query(L.ConnectivityNodes).Terminals
    node = repo.from_mRID("CN-ARENDAL")

    record = query._automatic_projection({1: node}, 1)

    assert record
    assert not any(key.startswith("root.") for key in record)


def test_automatic_prefix_uses_root_for_the_first_scope(repo):
    query = repo.query(L.ConnectivityNodes).Terminals

    assert query._automatic_prefix(1, 1) == ""
    assert query._automatic_prefix(0, 1) == "root."


def test_automatic_prefix_names_an_intermediate_scope_by_its_segment(repo):
    query = repo.query(L.ConnectivityNodes).Terminals.ConductingEquipment

    assert query._automatic_prefix(1, 2) == "Terminals."


def test_automatic_projection_reaches_past_a_missing_scope(repo):
    query = repo.query(L.ConnectivityNodes).Terminals.ConductingEquipment
    node = repo.from_mRID("CN-ARENDAL")
    line = repo.from_mRID("LINE-1")

    record = query._automatic_projection({0: node, 2: line}, 2)

    assert record["mRID"] == "LINE-1"
    assert record["root.mRID"] == "CN-ARENDAL"


def test_automatic_projection_lists_set_fields_and_extras_only(repo):
    node = repo.from_mRID("CN-ARENDAL")
    node.__pydantic_extra__["note"] = "kept"
    node.__pydantic_extra__["blank"] = None

    record = repo.query(L.ConnectivityNodes)._automatic_projection({0: node}, 0)

    assert record["note"] == "kept"
    assert "blank" not in record
    assert record["Terminals"] == ["TERM-A1", "TERM-A2"]


# ======================================================
# SPARQL compilation
# ======================================================


def test_compiler_rejects_an_unknown_expression(compiler):
    class _Unsupported(Expression):
        pass

    with pytest.raises(
        TypeError, match=r"^Unsupported CIM filter expression: _Unsupported$"
    ):
        compiler.expression(_Unsupported(), "?root")


def test_compiler_rejects_an_empty_property_path(compiler):
    with pytest.raises(ValueError, match=r"^A CIM property path cannot be empty\.$"):
        compiler._property(Path(), "?root")


@pytest.mark.parametrize(
    ("value", "expected"),
    [(True, "true"), (False, "false"), (42, "42"), (3.5, "3.5"), ("a", '"a"')],
)
def test_literal_rendering(value, expected):
    assert _SparqlCompiler._literal(value) == expected


@pytest.mark.parametrize("value", [None, [1], {"a": 1}, object()])
def test_literal_rejects_unsupported_types(value):
    with pytest.raises(TypeError, match="Unsupported CIM filter literal"):
        _SparqlCompiler._literal(value)


def test_predicate_pattern_uses_a_direct_triple_for_one_predicate():
    pattern = _SparqlCompiler._predicate_pattern("?s", "?p", "?o", ("http://grid/p",))

    assert pattern == "?s <http://grid/p> ?o ."


def test_predicate_pattern_uses_values_for_several_predicates():
    pattern = _SparqlCompiler._predicate_pattern(
        "?s", "?p", "?o", ("http://grid/p1", "http://grid/p2")
    )

    assert "VALUES ?p { <http://grid/p1> <http://grid/p2> }" in pattern
    assert "?s ?p ?o ." in pattern


def test_boolean_comparison_matches_both_lexical_forms(compiler):
    assert compiler._comparison("?v", "=", True) == ('LCASE(STR(?v)) IN ("true", "1")')
    assert compiler._comparison("?v", "=", False) == (
        'LCASE(STR(?v)) IN ("false", "0")'
    )
    assert compiler._comparison("?v", "!=", True) == (
        'LCASE(STR(?v)) NOT IN ("true", "1")'
    )


def test_a_numeric_comparison_casts_the_variable(compiler):
    """See tests/unit/test_numeric_filters.py for why the cast is needed."""
    assert (
        compiler._comparison("?v", ">", 3)
        == "<http://www.w3.org/2001/XMLSchema#double>(?v) > 3"
    )


def test_a_string_comparison_renders_the_literal(compiler):
    assert compiler._comparison("?v", ">", "abc") == '?v > "abc"'


def test_boolean_comparison_with_an_ordering_operator_is_literal(compiler):
    """Only = and != get the lexical treatment; < and > compare as written."""
    assert compiler._comparison("?v", "<", True) == "?v < true"


@pytest.mark.parametrize(
    ("segment", "expected"),
    [
        ("Terminals", True),
        ("Batteries", True),
        ("Terminal", False),
        ("name", False),
        ("names", False),
        ("", False),
    ],
)
def test_collection_detection(segment, expected):
    """A collection segment is capitalized and plural."""
    assert _SparqlCompiler._is_collection(segment) is expected


@pytest.mark.parametrize(
    ("segment", "expected"),
    [("Terminals", "Terminal"), ("Batteries", "Battery")],
)
def test_compiler_singularization(segment, expected):
    assert _SparqlCompiler._singular(segment) == expected


def test_variables_are_unique_within_one_compilation(compiler):
    assert compiler._variable("node") == "?node_1"
    assert compiler._variable("node") == "?node_2"
    assert compiler._variable("value") == "?value_3"


def test_compiler_without_a_namespace_resolves_no_predicates(repo):
    plain = _SparqlCompiler(repo, None, None)

    assert plain._predicates_for("name") == ()
    assert plain._collection_predicates_for("Terminal", None) == ()


def test_not_and_union_compile_to_sparql(repo):
    """NOT and OR have distinct SPARQL forms that the happy-path tests never hit."""
    plan = (
        repo.query(L.ConnectivityNodes, namespace=CIM)
        .where(~(F.name == "OSLO CN 001") | (F.name == "ARENDAL CN 002"))
        ._compile_plan()
    )

    assert "FILTER NOT EXISTS" in plan.patterns
    assert "UNION" in plan.patterns


def test_untyped_root_matches_the_class_by_suffix(repo):
    """Without a namespace the root class is matched on the type URI's tail."""
    plan = repo.query(L.ConnectivityNodes)._compile_plan()

    assert "STRENDS" in plan.patterns
    assert '"#ConnectivityNode"' in plan.patterns


def test_results_are_materialized_through_the_repository_cache(repo):
    nodes = repo.query(L.ConnectivityNodes, namespace=CIM).all()

    assert len(nodes) == 3
    assert all(node is repo.from_uri(node.uri) for node in nodes)


def test_dataframe_returns_a_pandas_frame(repo):
    frame = repo.query(L.ConnectivityNodes, namespace=CIM).to_dataframe(name=F.name)

    assert isinstance(frame, pd.DataFrame)
    assert sorted(frame["name"]) == [
        "ARENDAL CN 002",
        "KRISTIANSAND CN 003",
        "OSLO CN 001",
    ]


# ======================================================
# Result helpers
# ======================================================


@pytest.mark.parametrize("method", ["first", "exists"])
def test_first_and_exists_ask_for_one_row(repo, method):
    store = repo.db

    getattr(repo.query(L.ConnectivityNodes), method)()

    (plan,) = [query for query in store.queries if "AS ?resource" in query]
    assert " ".join(plan.split()).endswith("LIMIT 1")


def test_count_is_zero_when_nothing_matches(repo):
    assert repo.query(L.ConnectivityNodes).where(F.name == "NONE").count() == 0


def test_a_negative_depth_is_refused_with_its_reason(repo):
    with pytest.raises(ValueError, match=r"^depth must be a non-negative integer\.$"):
        repo.query(L.ConnectivityNodes).to_dataframe(depth=-1)


def test_a_projection_costs_one_plan_query(repo):
    with repo.measure() as work:
        repo.query(L.ConnectivityNodes).to_dataframe(name=F.name)

    assert work.by_kind["plan"] == 1


def test_an_indexed_projection_loads_only_the_indexed_element(repo):
    frame = (
        repo.query(L.ConnectivityNodes)
        .where(F.name == "ARENDAL CN 002")
        .to_dataframe(first=F.Terminals[0].mRID)
    )

    # Arendal has two terminals, in no promised order; only one is read.
    terminals = {"http://grid/terminal-a1", "http://grid/terminal-a2"}
    (loaded,) = terminals & set(repo.object_cache)
    assert list(frame["first"]) == [repo.object_cache[loaded].mRID]


def test_an_untyped_resource_projects_its_python_class_without_a_namespace():
    graph = graph_from_triples([("http://grid/orphan", f"{CIM}Thing.name", "O")])
    repo = CIMRepository(RecordingRDFStore(graph))
    orphan = repo.from_uri("http://grid/orphan")

    query = repo.query(L.Things)
    assert query._resolve_cim_class(orphan, "uri") == "DynamicCIMObject"
