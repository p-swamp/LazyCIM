"""Immutable expression objects for lazy CIM graph filtering."""

from __future__ import annotations

from dataclasses import dataclass


class Expression:
    """Base class for a predicate that is compiled by a query backend later."""

    def __and__(self, other: Expression) -> LogicalExpression:
        return LogicalExpression("and", self, other)

    def __or__(self, other: Expression) -> LogicalExpression:
        return LogicalExpression("or", self, other)

    def __invert__(self) -> NotExpression:
        return NotExpression(self)

    def __bool__(self) -> bool:
        raise TypeError("CIM filter expressions do not have a truth value; use & or |.")


@dataclass(frozen=True)
class Path:
    """An unresolved CIM property path rooted at the query resource."""

    segments: tuple[str, ...] = ()
    root: int | None = None
    indices: tuple[int | None, ...] = ()
    class_projection: str | None = None

    def __post_init__(self) -> None:
        # One index per segment, so nothing that reads a path has to pad them.
        if not self.indices:
            object.__setattr__(self, "indices", (None,) * len(self.segments))

    def __getattr__(self, name: str) -> Path:
        if name.startswith("_"):
            raise AttributeError(name)
        return Path((*self.segments, name), self.root, (*self.indices, None))

    def __getitem__(self, index: int | str) -> Path:
        if isinstance(index, str) and _is_qualified(index):
            # A name that carries its namespace (``eu:Terminals``, or a full
            # IRI) is one more step of the path, as ``.name`` would be.
            return Path((*self.segments, index), self.root, (*self.indices, None))
        if not isinstance(index, int) or isinstance(index, bool):
            raise TypeError("CIM relationship indexes must be integers.")
        if not self.segments:
            raise ValueError("A CIM relationship index requires a preceding field.")

        return Path(self.segments, self.root, (*self.indices[:-1], index))

    def __eq__(self, value: object) -> ComparisonExpression:  # type: ignore[override]
        return ComparisonExpression(self, "=", value)

    def __ne__(self, value: object) -> ComparisonExpression:  # type: ignore[override]
        return ComparisonExpression(self, "!=", value)

    def __lt__(self, value: object) -> ComparisonExpression:
        return ComparisonExpression(self, "<", value)

    def __le__(self, value: object) -> ComparisonExpression:
        return ComparisonExpression(self, "<=", value)

    def __gt__(self, value: object) -> ComparisonExpression:
        return ComparisonExpression(self, ">", value)

    def __ge__(self, value: object) -> ComparisonExpression:
        return ComparisonExpression(self, ">=", value)

    @property
    def count(self) -> CollectionCount:
        return CollectionCount(self)

    @property
    def cim_class(self) -> Path:
        """Resolve to the short CIM class name (e.g. "Analog") instead of the object."""
        return Path(self.segments, self.root, self.indices, class_projection="name")

    @property
    def cim_class_uri(self) -> Path:
        """Resolve to the fully-qualified RDF type URI instead of the object."""
        return Path(self.segments, self.root, self.indices, class_projection="uri")

    def contains(self, value: str) -> StringExpression:
        return StringExpression(self, "contains", value)

    def startswith(self, value: str) -> StringExpression:
        return StringExpression(self, "startswith", value)

    def endswith(self, value: str) -> StringExpression:
        return StringExpression(self, "endswith", value)

    def has(self) -> ExistsExpression:
        return ExistsExpression(self)

    def any(self, expression: Expression) -> AnyExpression:
        if not isinstance(expression, Expression):
            raise TypeError("any() expects a CIM filter expression built from F.")
        return AnyExpression(self, expression)


@dataclass(frozen=True)
class ComparisonExpression(Expression):
    path: Path | CollectionCount
    operator: str
    value: object


@dataclass(frozen=True)
class StringExpression(Expression):
    path: Path
    operator: str
    value: str


@dataclass(frozen=True)
class LogicalExpression(Expression):
    operator: str
    left: Expression
    right: Expression


@dataclass(frozen=True)
class NotExpression(Expression):
    expression: Expression


@dataclass(frozen=True)
class CollectionCount:
    path: Path

    def __eq__(self, value: object) -> ComparisonExpression:  # type: ignore[override]
        return ComparisonExpression(self, "=", value)

    def __ne__(self, value: object) -> ComparisonExpression:  # type: ignore[override]
        return ComparisonExpression(self, "!=", value)

    def __lt__(self, value: object) -> ComparisonExpression:
        return ComparisonExpression(self, "<", value)

    def __le__(self, value: object) -> ComparisonExpression:
        return ComparisonExpression(self, "<=", value)

    def __gt__(self, value: object) -> ComparisonExpression:
        return ComparisonExpression(self, ">", value)

    def __ge__(self, value: object) -> ComparisonExpression:
        return ComparisonExpression(self, ">=", value)


@dataclass(frozen=True)
class ExistsExpression(Expression):
    path: Path


@dataclass(frozen=True)
class AnyExpression(Expression):
    path: Path
    expression: Expression


def _is_qualified(name: str) -> bool:
    """Whether a name states its namespace: ``prefix:local`` or a full IRI."""
    return ":" in name


class FieldBuilder:
    """Entry point for an expression path, exported as :data:`F`.

    ``F.shortName`` names a field by its short name. ``F["eu:IdentifiedObject.shortName"]``
    names it with its namespace, which settles a name two namespaces share.
    """

    def __getitem__(self, name: str) -> Path:
        if not isinstance(name, str) or not name:
            raise TypeError("F[...] expects a field name such as 'eu:X.y'.")
        return Path((name,))

    def __getattr__(self, name: str) -> Path:
        if name == "_root":
            return Path(root=0)
        if name == "cim_class":
            return Path(root=0, class_projection="name")
        if name == "cim_class_uri":
            return Path(root=0, class_projection="uri")
        if name.startswith("_"):
            raise AttributeError(name)
        return Path((name,))

    def Path(self, index: int) -> Path:
        if not isinstance(index, int):
            raise TypeError("F.Path() expects an integer query path index.")
        return Path(root=index)


F = FieldBuilder()

__all__ = [
    "AnyExpression",
    "CollectionCount",
    "ComparisonExpression",
    "ExistsExpression",
    "Expression",
    "F",
    "FieldBuilder",
    "LogicalExpression",
    "NotExpression",
    "Path",
    "StringExpression",
]
