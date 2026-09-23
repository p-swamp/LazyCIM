"""Lazy SPARQL-backed queries over CIM resource collections."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

from loguru import logger

from lazycim.constants import RDF_TYPE
from lazycim.expressions import (
    AnyExpression,
    CollectionCount,
    ComparisonExpression,
    ExistsExpression,
    Expression,
    LogicalExpression,
    NotExpression,
    Path,
    StringExpression,
)
from lazycim.lazy import LazyList, LazyObject
from lazycim.models import DynamicCIMObject
from lazycim.sparql import literal as sparql_literal

#: Cast used to force a numeric comparison over CIM/XML's untyped literals.
#: A full IRI, because SPARQL 1.1 predefines no prefixes.
XSD_DOUBLE = "<http://www.w3.org/2001/XMLSchema#double>"

if TYPE_CHECKING:
    from pandas import DataFrame

    from lazycim.repository import CIMRepository


@dataclass(frozen=True)
class _ScopedExpression:
    traversal: tuple[str, ...]
    expression: Expression


@dataclass(frozen=True)
class _CompiledPlan:
    patterns: str
    result_variable: str
    scope_variables: tuple[str, ...]

    def __iter__(self):
        yield self.patterns
        yield self.result_variable


@dataclass(frozen=True)
class CIMQuery:
    """An immutable query rooted in CIM resource URIs or an RDF class type."""

    repository: CIMRepository
    uris: tuple[str, ...]
    traversal: tuple[str, ...] = ()
    expressions: tuple[_ScopedExpression, ...] = ()
    root_class: str | None = None
    root_namespace: str | None = None

    def __getattr__(self, name: str) -> CIMQuery:
        if name.startswith("_"):
            raise AttributeError(name)
        traversal = (*self.traversal, name)
        logger.trace("Extended CIM query traversal: {}", traversal)
        return CIMQuery(
            self.repository,
            self.uris,
            traversal,
            self.expressions,
            self.root_class,
            self.root_namespace,
        )

    def where(self, expression: Expression) -> CIMQuery:
        """Return a query with an additional filter without executing it."""
        if not isinstance(expression, Expression):
            raise TypeError("where() expects a CIM filter expression built from F.")
        if self._has_indexed_path(expression):
            raise ValueError(
                "Indexed CIM paths are supported only in dataframe projections."
            )
        logger.trace(
            "Added CIM query filter at traversal {}: {}", self.traversal, expression
        )
        return CIMQuery(
            self.repository,
            self.uris,
            self.traversal,
            (*self.expressions, _ScopedExpression(self.traversal, expression)),
            self.root_class,
            self.root_namespace,
        )

    @classmethod
    def _has_indexed_path(cls, expression: Expression) -> bool:
        if isinstance(expression, ComparisonExpression):
            path = (
                expression.path.path
                if isinstance(expression.path, CollectionCount)
                else expression.path
            )
            return any(index is not None for index in path.indices)
        if isinstance(expression, (StringExpression, ExistsExpression)):
            return any(index is not None for index in expression.path.indices)
        if isinstance(expression, AnyExpression):
            return any(
                index is not None for index in expression.path.indices
            ) or cls._has_indexed_path(expression.expression)
        if isinstance(expression, NotExpression):
            return cls._has_indexed_path(expression.expression)
        if isinstance(expression, LogicalExpression):
            return cls._has_indexed_path(expression.left) or cls._has_indexed_path(
                expression.right
            )
        return False

    def all(self) -> list[DynamicCIMObject]:
        """Materialize all matching resources through the repository cache.

        The matches are loaded as one batch, so the cost is the plan query plus
        a bounded number of instance queries rather than one per result.
        """
        return self.repository.from_uris(self._matching_uris())

    def first(self) -> DynamicCIMObject | None:
        """Materialize the first matching resource, if present."""
        uris = self._matching_uris(limit=1)
        return self.repository.from_uri(uris[0]) if uris else None

    def count(self) -> int:
        """Return the count of matching resources without loading them."""
        plan = self._compile_plan()
        rows = self.repository._query(
            f"""
            SELECT (COUNT(DISTINCT {plan.result_variable}) AS ?count)
            WHERE {{
                {plan.patterns}
            }}
            """,
            kind="plan",
        )
        return int(rows[0]["count"]) if rows else 0

    def exists(self) -> bool:
        """Return whether at least one matching resource exists."""
        return bool(self._matching_uris(limit=1))

    def to_dataframe(self, depth: int = 0, **columns: Path) -> DataFrame:
        """Materialize matching resources as a flattened pandas DataFrame."""
        import pandas as pd

        if not isinstance(depth, int) or depth < 0:
            raise ValueError("depth must be a non-negative integer.")
        for name, column in columns.items():
            if not isinstance(column, Path):
                raise TypeError(
                    f"DataFrame projection {name!r} must be a Path built from F."
                )

        if not self.uris and self.root_class is None:
            return pd.DataFrame(columns=list(columns))

        plan = self._compile_plan()
        scope_count = len(plan.scope_variables)
        for column in columns.values():
            self._resolve_scope_index(column, scope_count)

        scope_rows = self._scope_rows(plan)
        self._prefetch_for_projection(scope_rows, columns, depth)
        records: list[dict[str, Any]] = []

        for scope_row in scope_rows:
            objects = {
                index: self.repository.from_uri(uri) for index, uri in scope_row.items()
            }
            record: dict[str, Any] = {}

            if columns:
                for name, path in columns.items():
                    scope_index = self._resolve_scope_index(path, scope_count)
                    record[name] = self._flatten_value(
                        self._evaluate_path(objects.get(scope_index), path)
                    )
            else:
                record.update(self._automatic_projection(objects, depth))

            records.append(record)

        return pd.DataFrame(records)

    def _prefetch_for_projection(
        self,
        scope_rows: list[dict[int, str]],
        columns: dict[str, Path],
        depth: int,
    ) -> None:
        """Warm the object cache for everything the projection is about to read.

        Purely advisory: it loads nothing that path evaluation would not load
        anyway, just in batches rather than one object at a time. Evaluation is
        unchanged, so a URI this misses is still resolved correctly on demand
        and an over-fetch changes nothing but the cache. That is deliberate --
        a bug here can cost queries but cannot corrupt a result.

        Cost is bounded by how deep the paths go, not by how many rows there
        are, which is the property the tests assert.
        """
        repository = self.repository

        # 1. Every resource the query itself matched, across all scopes.
        repository.prefetch(
            uri for scope_row in scope_rows for uri in scope_row.values()
        )

        if not columns:
            self._prefetch_automatic_projection(scope_rows, depth)
            return

        # 2. Advance every column one segment at a time, in lockstep, so each
        #    level costs one batch no matter how many columns share it.
        frontiers: list[tuple[Path, list[Any]]] = []
        for path in columns.values():
            scope_index = self._resolve_scope_index(path, len(self.traversal) + 1)
            roots = [
                repository.object_cache.get(scope_row[scope_index])
                for scope_row in scope_rows
                if scope_index in scope_row
            ]
            frontiers.append((path, [root for root in roots if root is not None]))

        longest = max((len(path.segments) for path in columns.values()), default=0)

        # One level past the last segment: flattening a leaf loads it to read
        # its mRID, and a class projection loads it to read its rdf:type.
        #
        # Each level runs in two phases. Everything the level needs is collected
        # and fetched first, and only then expanded -- expanding a collection
        # iterates it, which would otherwise resolve its members one at a time
        # and put the per-row cost straight back.
        for level in range(longest + 1):
            pending: list[str] = []
            stepped: list[tuple[Path, list[Any]]] = []

            for path, values in frontiers:
                if level >= len(path.segments):
                    if level == len(path.segments):
                        self._collect_uris(values, pending)
                    stepped.append((path, []))
                    continue

                containers = self._step_frontier(values, path, level)
                self._collect_uris(
                    containers, pending, index=self._index_at(path, level)
                )
                stepped.append((path, containers))

            if pending:
                repository.prefetch(pending)

            frontiers = [
                (path, self._expand_frontier(containers, path, level))
                for path, containers in stepped
            ]

    @staticmethod
    def _index_at(path: Path, level: int) -> int | None:
        indices = path.indices or (None,) * len(path.segments)
        return indices[level]

    @staticmethod
    def _step_frontier(values: list[Any], path: Path, level: int) -> list[Any]:
        """Read one path segment off every value, without resolving anything."""
        segment = path.segments[level]
        containers: list[Any] = []

        for value in values:
            try:
                containers.append(getattr(value, segment))
            except Exception as error:  # noqa: BLE001 - speculative only
                # This walk is a performance hint, so a segment that does not
                # resolve here simply is not prefetched; evaluation will report
                # it properly. Nothing is swallowed that a caller would see.
                logger.trace(
                    "Not prefetching {segment!r}: {error}", segment=segment, error=error
                )

        return containers

    def _expand_frontier(
        self, containers: list[Any], path: Path, level: int
    ) -> list[Any]:
        """Apply any index, then flatten to the values the next segment steps from."""
        if level >= len(path.segments):
            return []

        index = self._index_at(path, level)
        expanded: list[Any] = []

        for container in containers:
            if index is not None:
                if not isinstance(container, (LazyList, list)):
                    continue
                try:
                    container = container[index]
                except (IndexError, TypeError):
                    continue
            expanded.extend(self._members(container))

        return expanded

    def _prefetch_automatic_projection(
        self, scope_rows: list[dict[int, str]], depth: int
    ) -> None:
        """Warm the one hop an automatic projection expands.

        `_flatten_value` resolves each related object to its mRID, so every
        LazyObject and LazyList field of the projected objects is read exactly
        one level deep.
        """
        repository = self.repository
        pending: list[str] = []

        for scope_row in scope_rows:
            current = max(scope_row, default=0)
            for index in range(current, max(0, current - depth) - 1, -1):
                obj = repository.object_cache.get(scope_row.get(index, ""))
                if obj is None:
                    continue
                for value in self._object_fields(obj).values():
                    self._collect_uris([value], pending)

        if pending:
            repository.prefetch(pending)

    @staticmethod
    def _collect_uris(
        values: list[Any], pending: list[str], index: int | None = None
    ) -> None:
        """Record the URIs of any lazy containers among `values`.

        With `index`, only the element a path selects is recorded, so
        `F.Terminals[0]` does not drag in the rest of the collection.
        """
        for value in values:
            if isinstance(value, LazyObject):
                if value._cached is None:
                    pending.append(value._target_uri)
            elif isinstance(value, LazyList):
                if index is None:
                    pending.extend(
                        uri
                        for uri, cached in zip(value._uris, value._cached, strict=True)
                        if cached is None
                    )
                else:
                    try:
                        if value._cached[index] is None:
                            pending.append(value._uris[index])
                    except IndexError:
                        continue
            elif isinstance(value, list):
                CIMQuery._collect_uris(value, pending, index)

    @staticmethod
    def _members(value: Any) -> list[Any]:
        """Flatten a value into the items a further segment would step through."""
        if isinstance(value, LazyList):
            return list(value)
        if isinstance(value, list):
            members: list[Any] = []
            for item in value:
                members.extend(CIMQuery._members(item))
            return members
        if value is None:
            return []
        return [value]

    def _scope_rows(self, plan: _CompiledPlan) -> list[dict[int, str]]:
        select_variables = " ".join(
            f"({variable} AS ?scope_{index})"
            for index, variable in enumerate(plan.scope_variables)
        )
        rows = self.repository._query(
            f"""
            SELECT DISTINCT {select_variables}
            WHERE {{
                {plan.patterns}
            }}
            """,
            kind="plan",
        )

        scope_rows: list[dict[int, str]] = []
        for row in rows:
            scope_rows.append(
                {
                    index: row[f"scope_{index}"]
                    for index in range(len(plan.scope_variables))
                    if f"scope_{index}" in row
                }
            )
        return scope_rows

    def _resolve_scope_index(self, path: Path, scope_count: int) -> int:
        root = path.root
        if root is None or root == -1:
            index = scope_count - 1
        elif root < 0:
            index = scope_count + root
        else:
            index = root

        if index < 0 or index >= scope_count:
            raise ValueError(
                f"Path index {root} is outside the query path with {scope_count} objects."
            )
        return index

    def _evaluate_path(self, obj: DynamicCIMObject | None, path: Path) -> Any:
        def evaluate(value: Any, segment_index: int) -> Any:
            if value is None:
                return None

            if isinstance(value, (LazyList, list)):
                result: list[Any] = []
                for item in value:
                    item_result = evaluate(item, segment_index)
                    if isinstance(item_result, list):
                        result.extend(item_result)
                    else:
                        result.append(item_result)
                return result

            if segment_index == len(path.segments):
                if path.class_projection:
                    return self._resolve_cim_class(value, path.class_projection)
                return value

            segment = path.segments[segment_index]
            indices = path.indices or (None,) * len(path.segments)
            index = indices[segment_index]
            try:
                next_value = getattr(value, segment)
            except AttributeError:
                if _SparqlCompiler._is_collection(segment) and index is None:
                    return []
                return None

            if index is not None:
                if not isinstance(next_value, (LazyList, list)):
                    raise TypeError(f"Cannot apply a collection index to {segment!r}.")
                try:
                    next_value = next_value[index]
                except IndexError:
                    return None
            return evaluate(next_value, segment_index + 1)

        return evaluate(obj, 0)

    def _resolve_cim_class(self, value: Any, projection: str) -> str | None:
        if isinstance(value, LazyObject):
            value = value.load()
        if value is None:
            return None
        if projection == "uri":
            rdf_type = getattr(value, "_rdf_type", None)
            if rdf_type:
                return rdf_type
            namespace = self.repository.default_namespace or ""
            return f"{namespace}{type(value).__name__}"
        return type(value).__name__

    def _automatic_projection(
        self, objects: dict[int, DynamicCIMObject], depth: int
    ) -> dict[str, Any]:
        if not objects:
            return {}

        current_index = max(objects)
        min_index = max(0, current_index - depth)
        record: dict[str, Any] = {}

        for index in range(current_index, min_index - 1, -1):
            obj = objects.get(index)
            if obj is None:
                continue
            prefix = self._automatic_prefix(index, current_index)
            for name, value in self._object_fields(obj).items():
                record[f"{prefix}{name}"] = self._flatten_value(value)
        return record

    def _automatic_prefix(self, index: int, current_index: int) -> str:
        if index == current_index:
            return ""
        if index == 0:
            return "root."
        return f"{self.traversal[index - 1]}."

    @staticmethod
    def _object_fields(obj: DynamicCIMObject) -> dict[str, Any]:
        fields = obj.model_dump()
        if getattr(obj, "__pydantic_extra__", None):
            fields.update(obj.__pydantic_extra__ or {})
        return {
            key: value
            for key, value in fields.items()
            if not key.startswith("_") and value is not None
        }

    def _flatten_value(self, value: Any) -> Any:
        if isinstance(value, LazyObject):
            return self._object_identifier(value.load(), value._target_uri)
        if isinstance(value, DynamicCIMObject):
            return self._object_identifier(value, getattr(value, "_uri", None))
        if isinstance(value, LazyList):
            return [
                self._object_identifier(item, uri)
                for item, uri in zip(value.load(), value._uris, strict=True)
            ]
        if isinstance(value, list):
            return [self._flatten_value(item) for item in value]
        return value

    @staticmethod
    def _object_identifier(
        obj: DynamicCIMObject | None, fallback_uri: str | None = None
    ) -> str | None:
        if obj is None:
            return fallback_uri
        return getattr(obj, "mRID", None) or fallback_uri or getattr(obj, "_uri", None)

    def _matching_uris(self, limit: int | None = None) -> list[str]:
        if not self.uris and self.root_class is None:
            return []
        plan = self._compile_plan()
        limit_clause = f"LIMIT {limit}" if limit is not None else ""
        rows = self.repository._query(
            f"""
            SELECT DISTINCT ({plan.result_variable} AS ?resource)
            WHERE {{
                {plan.patterns}
            }}
            {limit_clause}
            """,
            kind="plan",
        )
        return [row["resource"] for row in rows if "resource" in row]

    def _compile_plan(self) -> _CompiledPlan:
        logger.trace(
            "Compiling CIM query: root_class={}, namespace={}, uris={}, traversal={}, filters={}",
            self.root_class,
            self.root_namespace,
            len(self.uris),
            self.traversal,
            len(self.expressions),
        )
        compiler = _SparqlCompiler(
            self.repository, self.root_namespace, self.root_class
        )
        root_variable = "?root"
        patterns = [self._root_pattern(root_variable, compiler)]
        scope_variables = [root_variable]
        current_variable = root_variable

        for segment in self.traversal:
            traversal_patterns, current_variable = compiler.traverse(
                current_variable, (segment,)
            )
            patterns.append(traversal_patterns)
            scope_variables.append(current_variable)

        for scoped_expression in self.expressions:
            scope_variable = scope_variables[len(scoped_expression.traversal)]
            patterns.append(
                compiler.expression(scoped_expression.expression, scope_variable)
            )

        plan = "\n".join(patterns)
        logger.trace(
            "Compiled CIM query plan with result variable {}:\n{}",
            current_variable,
            plan,
        )
        return _CompiledPlan(plan, current_variable, tuple(scope_variables))

    def _root_pattern(self, root_variable: str, compiler: _SparqlCompiler) -> str:
        if self.root_class is None:
            values = " ".join(f"<{uri}>" for uri in self.uris)
            return f"VALUES {root_variable} {{ {values} }}"

        if self.root_namespace is not None:
            return f"{root_variable} <{RDF_TYPE}> <{self.root_namespace}{self.root_class}> ."

        type_variable = compiler._variable("root_type")
        return f"""
            {root_variable} <{RDF_TYPE}> {type_variable} .
            FILTER(
                STRENDS(STR({type_variable}), {compiler._literal(f"#{self.root_class}")})
                || STRENDS(STR({type_variable}), {compiler._literal(f"/{self.root_class}")})
            )
        """


class _SparqlCompiler:
    """Compile the backend-neutral expression AST into portable SPARQL 1.1."""

    def __init__(
        self,
        repository: CIMRepository,
        namespace: str | None = None,
        root_class: str | None = None,
    ) -> None:
        self._repository = repository
        self._namespace = namespace
        self._root_class = root_class
        self._index = 0

    def expression(self, expression: Expression, base_variable: str) -> str:
        if isinstance(expression, ComparisonExpression):
            if isinstance(expression.path, CollectionCount):
                return self._collection_count(expression, base_variable)
            return self._scalar(
                expression.path, expression.operator, expression.value, base_variable
            )

        if isinstance(expression, StringExpression):
            function = {
                "contains": "CONTAINS",
                "startswith": "STRSTARTS",
                "endswith": "STRENDS",
            }[expression.operator]
            return self._scalar_function(
                expression.path, function, expression.value, base_variable
            )

        if isinstance(expression, ExistsExpression):
            patterns, _ = self.traverse(base_variable, expression.path.segments)
            return f"FILTER EXISTS {{ {patterns} }}"

        if isinstance(expression, AnyExpression):
            collection_patterns, collection_variable = self.traverse(
                base_variable, expression.path.segments
            )
            child_patterns = self.expression(expression.expression, collection_variable)
            return f"FILTER EXISTS {{ {collection_patterns} {child_patterns} }}"

        if isinstance(expression, NotExpression):
            return f"FILTER NOT EXISTS {{ {self.expression(expression.expression, base_variable)} }}"

        if isinstance(expression, LogicalExpression):
            left = self.expression(expression.left, base_variable)
            right = self.expression(expression.right, base_variable)
            if expression.operator == "and":
                return f"{{ {left} {right} }}"
            return f"{{ {{ {left} }} UNION {{ {right} }} }}"

        raise TypeError(
            f"Unsupported CIM filter expression: {type(expression).__name__}"
        )

    def traverse(
        self, base_variable: str, segments: tuple[str, ...]
    ) -> tuple[str, str]:
        patterns: list[str] = []
        current_variable = base_variable
        for segment in segments:
            next_variable = self._variable("node")
            predicate_variable = self._variable("predicate")
            if self._is_collection(segment):
                source_class = self._singular(segment)
                type_variable = self._variable("type")
                predicates = self._collection_predicates_for(
                    source_class, self._root_class
                )
                if self._namespace is not None and predicates:
                    patterns.append(
                        f"""
                        {next_variable} a <{self._namespace}{source_class}> .
                        {self._predicate_pattern(next_variable, predicate_variable, current_variable, predicates)}
                        """
                    )
                    current_variable = next_variable
                    continue
                patterns.append(
                    f"""
                    {next_variable} a {type_variable} .
                    {next_variable} {predicate_variable} {current_variable} .
                    FILTER(STRENDS(STR({type_variable}), {self._literal(source_class)}))
                    FILTER(CONTAINS(STR({predicate_variable}), {self._literal(f"{source_class}.")}))
                    """
                )
            else:
                predicates = self._predicates_for(segment)
                if self._namespace is not None and predicates:
                    patterns.append(
                        self._predicate_pattern(
                            current_variable,
                            predicate_variable,
                            next_variable,
                            predicates,
                        )
                    )
                    current_variable = next_variable
                    continue
                patterns.append(
                    f"""
                    {current_variable} {predicate_variable} {next_variable} .
                    FILTER(STRENDS(STR({predicate_variable}), {self._literal(f".{segment}")}))
                    """
                )
            current_variable = next_variable
        return "\n".join(patterns), current_variable

    def _scalar(
        self, path: Path, operator: str, value: object, base_variable: str
    ) -> str:
        patterns, value_variable = self._property(path, base_variable)
        return (
            f"{patterns}\nFILTER({self._comparison(value_variable, operator, value)})"
        )

    def _scalar_function(
        self, path: Path, function: str, value: str, base_variable: str
    ) -> str:
        patterns, value_variable = self._property(path, base_variable)
        return f"{patterns}\nFILTER({function}(STR({value_variable}), {self._literal(value)}))"

    def _property(self, path: Path, base_variable: str) -> tuple[str, str]:
        if not path.segments:
            raise ValueError("A CIM property path cannot be empty.")
        traversal_patterns, owner_variable = self.traverse(
            base_variable, path.segments[:-1]
        )
        predicate_variable = self._variable("property")
        value_variable = self._variable("value")
        property_name = path.segments[-1]
        predicates = self._predicates_for(property_name)
        if self._namespace is not None and predicates:
            pattern = self._predicate_pattern(
                owner_variable, predicate_variable, value_variable, predicates
            )
            return f"{traversal_patterns}\n{pattern}", value_variable
        pattern = f"""
            {owner_variable} {predicate_variable} {value_variable} .
            FILTER(STRENDS(STR({predicate_variable}), {self._literal(f".{property_name}")}))
        """
        return f"{traversal_patterns}\n{pattern}", value_variable

    def _collection_count(
        self, expression: ComparisonExpression, base_variable: str
    ) -> str:
        assert isinstance(expression.path, CollectionCount)
        patterns, collection_variable = self.traverse(
            base_variable, expression.path.path.segments
        )
        return f"""
        {{
            SELECT {base_variable}
            WHERE {{ {patterns} }}
            GROUP BY {base_variable}
            HAVING(COUNT(DISTINCT {collection_variable}) {expression.operator} {self._literal(expression.value)})
        }}
        """

    def _variable(self, prefix: str) -> str:
        self._index += 1
        return f"?{prefix}_{self._index}"

    def _predicates_for(self, property_name: str) -> tuple[str, ...]:
        if self._namespace is None:
            return ()
        return self._repository._predicates_for(self._namespace, property_name)

    def _collection_predicates_for(
        self, source_class: str, target_class: str | None
    ) -> tuple[str, ...]:
        if self._namespace is None:
            return ()
        return self._repository._collection_predicates_for(
            self._namespace, source_class, target_class
        )

    @staticmethod
    def _predicate_pattern(
        subject: str,
        predicate_variable: str,
        obj: str,
        predicates: tuple[str, ...],
    ) -> str:
        if len(predicates) == 1:
            return f"{subject} <{predicates[0]}> {obj} ."
        values = " ".join(f"<{predicate}>" for predicate in predicates)
        return f"VALUES {predicate_variable} {{ {values} }}\n{subject} {predicate_variable} {obj} ."

    def _comparison(self, variable: str, operator: str, value: object) -> str:
        if isinstance(value, bool) and operator in {"=", "!="}:
            lexical_values = '"true", "1"' if value else '"false", "0"'
            membership = "IN" if operator == "=" else "NOT IN"
            return f"LCASE(STR({variable})) {membership} ({lexical_values})"
        if isinstance(value, (int, float)) and not isinstance(value, bool):
            # CIM/XML declares no datatypes, so every value arrives as a plain
            # string literal. SPARQL will not order or equate one of those
            # against a number -- rdflib admits every row for an ordering
            # comparison and matches none for an equality -- so the comparison
            # has to be made numeric explicitly. A value that is not a number
            # fails the cast and drops out, which is the right answer for it.
            #
            # Spelled as a full IRI rather than `xsd:double`, because SPARQL 1.1
            # predefines no prefixes. rdflib happens to accept the short form;
            # an endpoint is under no obligation to.
            return f"{XSD_DOUBLE}({variable}) {operator} {self._literal(value)}"
        return f"{variable} {operator} {self._literal(value)}"

    @staticmethod
    def _is_collection(segment: str) -> bool:
        return segment[:1].isupper() and segment.endswith("s")

    @staticmethod
    def _singular(segment: str) -> str:
        return segment[:-3] + "y" if segment.endswith("ies") else segment[:-1]

    #: Shared with the repository, so escaping cannot diverge between the two.
    _literal = staticmethod(sparql_literal)


__all__ = ["CIMQuery"]
