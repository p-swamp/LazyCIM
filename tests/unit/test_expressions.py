"""Unit tests for the filter expression AST built from ``F``."""

import pytest

from lazycim.expressions import (
    AnyExpression,
    CollectionCount,
    ComparisonExpression,
    ExistsExpression,
    F,
    LogicalExpression,
    NotExpression,
    Path,
    StringExpression,
)


def fields(path: Path) -> tuple:
    """Compare paths by value.

    ``Path.__eq__`` is overloaded to build a filter expression, so two paths
    can never be compared with ``==`` in an assertion.
    """
    return (path.segments, path.root, path.indices, path.class_projection)


# ======================================================
# Path construction
# ======================================================


def test_attribute_access_extends_the_path():
    path = F.Terminals.ConnectivityNode.name

    assert path.segments == ("Terminals", "ConnectivityNode", "name")
    assert path.indices == (None, None, None)


def test_private_attributes_are_not_path_segments():
    """Dunder and private lookups must raise, not silently become segments."""
    with pytest.raises(AttributeError, match=r"^_private$"):
        F.name._private

    with pytest.raises(AttributeError, match=r"^_not_a_root$"):
        F._not_a_root


def test_field_builder_rejects_private_names():
    with pytest.raises(AttributeError, match=r"^_nope$"):
        F._nope


def test_root_and_class_projection_entrypoints():
    assert fields(F._root) == fields(Path(root=0))
    assert fields(F.cim_class) == fields(Path(root=0, class_projection="name"))
    assert fields(F.cim_class_uri) == fields(Path(root=0, class_projection="uri"))


def test_path_selects_a_query_scope_by_index():
    assert fields(F.Path(2)) == fields(Path(root=2))


def test_path_requires_an_integer_index():
    with pytest.raises(
        TypeError, match=r"^F\.Path\(\) expects an integer query path index\.$"
    ):
        F.Path("2")


# ======================================================
# Indexing
# ======================================================


def test_indexing_applies_to_the_last_segment():
    path = F.Terminals[1].name

    assert path.segments == ("Terminals", "name")
    assert path.indices == (1, None)


def test_indexing_replaces_only_the_last_index():
    assert F.Terminals.ConductingEquipment[0].indices == (None, 0)


def test_indexing_keeps_the_query_scope():
    assert F.Path(1).Terminals[0].root == 1


def test_a_path_built_without_indices_gets_one_per_segment():
    assert Path(("Terminals",))[0].indices == (0,)
    assert Path(("Terminals",)).name.indices == (None, None)


def test_indexing_accepts_a_negative_index():
    assert F.Terminals[-1].indices == (-1,)


def test_indexing_requires_a_preceding_field():
    with pytest.raises(
        ValueError, match=r"^A CIM relationship index requires a preceding field\.$"
    ):
        F._root[0]


@pytest.mark.parametrize("index", ["0", 1.0, True, None])
def test_indexing_requires_an_integer(index):
    """`bool` is explicitly excluded even though it is an int subclass."""
    with pytest.raises(
        TypeError, match=r"^CIM relationship indexes must be integers\.$"
    ):
        F.Terminals[index]


# ======================================================
# Comparison operators
# ======================================================


@pytest.mark.parametrize(
    ("build", "operator"),
    [
        (lambda p: p == 1, "="),
        (lambda p: p != 1, "!="),
        (lambda p: p < 1, "<"),
        (lambda p: p <= 1, "<="),
        (lambda p: p > 1, ">"),
        (lambda p: p >= 1, ">="),
    ],
)
def test_path_comparisons_build_expressions(build, operator):
    expression = build(F.length)

    assert isinstance(expression, ComparisonExpression)
    assert expression.operator == operator
    assert expression.value == 1
    assert fields(expression.path) == fields(F.length)


@pytest.mark.parametrize(
    ("build", "operator"),
    [
        (lambda c: c == 2, "="),
        (lambda c: c != 2, "!="),
        (lambda c: c < 2, "<"),
        (lambda c: c <= 2, "<="),
        (lambda c: c > 2, ">"),
        (lambda c: c >= 2, ">="),
    ],
)
def test_collection_count_comparisons_build_expressions(build, operator):
    expression = build(F.Terminals.count)

    assert isinstance(expression, ComparisonExpression)
    assert isinstance(expression.path, CollectionCount)
    assert expression.operator == operator
    assert expression.value == 2


def test_count_wraps_the_path():
    assert fields(F.Terminals.count.path) == fields(F.Terminals)


# ======================================================
# String and existence predicates
# ======================================================


@pytest.mark.parametrize(
    ("method", "operator"),
    [("contains", "contains"), ("startswith", "startswith"), ("endswith", "endswith")],
)
def test_string_predicates(method, operator):
    expression = getattr(F.name, method)("ARENDAL")

    assert isinstance(expression, StringExpression)
    assert fields(expression.path) == fields(F.name)
    assert expression.operator == operator
    assert expression.value == "ARENDAL"


def test_has_builds_an_exists_expression():
    expression = F.Location.has()

    assert isinstance(expression, ExistsExpression)
    assert fields(expression.path) == fields(F.Location)


def test_any_builds_a_scoped_expression():
    expression = F.Terminals.any(F.name == "A")

    assert isinstance(expression, AnyExpression)
    assert fields(expression.path) == fields(F.Terminals)
    assert isinstance(expression.expression, ComparisonExpression)
    assert expression.expression.value == "A"


def test_any_requires_an_expression():
    with pytest.raises(
        TypeError, match=r"^any\(\) expects a CIM filter expression built from F\.$"
    ):
        F.Terminals.any("name == 'A'")


# ======================================================
# Boolean composition
# ======================================================


def test_and_or_and_invert_compose_expressions():
    left = F.name == "A"
    right = F.length > 1

    conjunction = left & right
    assert isinstance(conjunction, LogicalExpression)
    assert conjunction.operator == "and"
    assert (conjunction.left, conjunction.right) == (left, right)

    disjunction = left | right
    assert isinstance(disjunction, LogicalExpression)
    assert disjunction.operator == "or"

    negation = ~left
    assert isinstance(negation, NotExpression)
    assert negation.expression is left


def test_expressions_have_no_truth_value():
    """`and`/`or` would silently collapse an expression, so __bool__ refuses."""
    with pytest.raises(
        TypeError,
        match=r"^CIM filter expressions do not have a truth value; use & or \|\.$",
    ):
        bool(F.name == "A")


def test_class_projections_preserve_segments_and_indices():
    path = F.Terminals[0].ConnectivityNode

    assert path.cim_class.class_projection == "name"
    assert path.cim_class.segments == path.segments
    assert path.cim_class.indices == path.indices
    assert path.cim_class_uri.class_projection == "uri"
