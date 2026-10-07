"""Lazy SPARQL-backed queries over CIM resource collections."""

from __future__ import annotations

from collections.abc import Iterator, Sequence
from dataclasses import dataclass, replace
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
from lazycim.namespaces import NamespaceWarning
from lazycim.sparql import literal as sparql_literal

#: Cast used to force a numeric comparison over CIM/XML's untyped literals.
#: A full IRI, because SPARQL 1.1 predefines no prefixes.
XSD_DOUBLE = "<http://www.w3.org/2001/XMLSchema#double>"

#: An IRI nothing is stated with: bound where a name matches no predicate or
#: class, so that the pattern matches nothing.
NO_MATCH = "urn:lazycim:no-match"

if TYPE_CHECKING:
    from pandas import DataFrame

    from lazycim.frame import LiveFrame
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
class _CollectionOrigin:
    """The owned collection a query was filtered from, e.g. ``analog.AnalogValues``.

    The query itself runs over the collection's element URIs; this is kept only
    so that methods users attached with `repo.extend` still resolve on it.
    """

    owner_uri: str
    field_name: str
    owner_class: str | None


@dataclass(frozen=True)
class CIMQuery:
    """An immutable query rooted in CIM resource URIs or an RDF class type."""

    repository: CIMRepository
    uris: tuple[str, ...] = ()
    traversal: tuple[str, ...] = ()
    expressions: tuple[_ScopedExpression, ...] = ()
    root_class: str | None = None
    root_namespace: str | None = None
    _origin: _CollectionOrigin | None = None
    # Set when `root_namespace` is only the repository's default, because the
    # caller named none: the namespace that declares the class is looked up when
    # the query is compiled, so that building a query still costs nothing.
    _root_inferred: bool = False
    #: Whether a class stands for its subclasses too. False matches the exact
    #: ``rdf:type`` the data states, at the root and at every collection hop.
    polymorphic: bool = True

    def __getattr__(self, name: str) -> Any:
        if name.startswith("_"):
            raise AttributeError(name)
        if name in self.repository._extensions.names:
            from lazycim.extensions import bind_query

            return bind_query(self, name)
        return replace(self, traversal=(*self.traversal, name))

    def where(self, expression: Expression) -> CIMQuery:
        """Return a query with an additional filter without executing it."""
        if not isinstance(expression, Expression):
            raise TypeError("where() expects a CIM filter expression built from F.")
        if self._has_indexed_path(expression):
            raise ValueError(
                "Indexed CIM paths are supported only in dataframe projections."
            )
        scoped = _ScopedExpression(self.traversal, expression)
        return replace(self, expressions=(*self.expressions, scoped))

    @staticmethod
    def _has_indexed_path(expression: Expression) -> bool:
        return any(
            index is not None for path in _paths(expression) for index in path.indices
        )

    @staticmethod
    def _check_fresh(fresh: object) -> None:
        if not isinstance(fresh, bool):
            raise TypeError(
                f"fresh must be a bool, got {type(fresh).__name__}; it is a query "
                "option, so a projection column cannot be called 'fresh'."
            )

    def all(self, *, fresh: bool = False) -> list[DynamicCIMObject]:
        """Materialize all matching resources through the repository cache.

        The matches are loaded as one batch, so the cost is the plan query plus
        a bounded number of instance queries rather than one per result.

        Parameters
        ----------
        fresh : bool
            Read the matches from the store even when they are cached, updating
            the cached objects in place. Another repository's commits show up;
            what the query does not match is left alone.
        """
        self._check_fresh(fresh)
        return self.repository.from_uris(self._matching_uris(), fresh=fresh)

    def first(self, *, fresh: bool = False) -> DynamicCIMObject | None:
        """Materialize the first matching resource, if present.

        Parameters
        ----------
        fresh : bool
            Read it from the store even when it is cached; see :meth:`all`.
        """
        self._check_fresh(fresh)
        uris = self._matching_uris(limit=1)
        # Through the batch path, so an expired cached result is refreshed.
        return self.repository.from_uris(uris, fresh=fresh)[0] if uris else None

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
        # COUNT without GROUP BY always yields exactly one row.
        return int(rows[0]["count"])

    def exists(self) -> bool:
        """Return whether at least one matching resource exists."""
        return bool(self._matching_uris(limit=1))

    def draw(self, kind: str = "topology", **options: Any) -> Any:
        """Draw the grid around the objects this query matches.

        A shortcut for :func:`lazycim.viz.draw_topology` with ``subset=self``:
        the matching objects, and whatever connects them. Needs the ``viz``
        extra (``pip install 'LazyCIM[viz]'``).

        Parameters
        ----------
        kind : str
            The kind of drawing: ``"topology"`` (the default) or ``"sld"``, a
            single-line diagram.
        **options
            Passed on: ``style``, ``title``, ``overlays``, ``layout`` and the
            rest of what ``draw_topology`` takes.

        Returns
        -------
        lazycim.viz.Figure
            Call ``.save("grid.pdf")`` on it.
        """
        if kind not in ("topology", "sld"):
            raise ValueError(
                f"Unknown kind {kind!r}; the available kinds are 'topology' and 'sld'."
            )

        from lazycim import viz

        draw = viz.draw_topology if kind == "topology" else viz.draw_sld
        return draw(self.repository, subset=self, **options)

    def to_dataframe(
        self, depth: int = 0, *, fresh: bool = False, **columns: Path
    ) -> DataFrame:
        """Materialize matching resources as a flattened pandas DataFrame.

        Parameters
        ----------
        depth : int
            How many scopes an automatic projection reaches back.
        fresh : bool
            Read everything the projection touches from the store, even what is
            cached, updating the cached objects in place. Costs one batch per
            level of the paths, however many rows there are. ``fresh`` is an
            option, so it cannot name a column.
        **columns : Path
            Named projections built from ``F``.
        """
        import pandas as pd

        self._check_fresh(fresh)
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
        self._prefetch_for_projection(
            scope_rows, columns, depth, refreshed=set() if fresh else None
        )
        return pd.DataFrame(self._records(scope_rows, columns, depth, scope_count))

    def frame(self, depth: int = 0, **columns: Path) -> LiveFrame:
        """Materialize matching resources as a table that can be refreshed.

        Takes what :meth:`to_dataframe` takes. The result keeps the rows and
        columns, so ``refresh()`` can bring the table up to date later at the
        cost of what expired, not of a new query.
        """
        from lazycim.frame import LiveFrame

        return LiveFrame(self, columns, depth)

    def _records(
        self,
        scope_rows: list[dict[int, str]],
        columns: dict[str, Path],
        depth: int,
        scope_count: int,
    ) -> list[dict[str, Any]]:
        """Evaluate the projection of each scope row from the cached objects."""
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

        return records

    def _prefetch_for_projection(
        self,
        scope_rows: list[dict[int, str]],
        columns: dict[str, Path],
        depth: int,
        refreshed: set[str] | None = None,
    ) -> None:
        """Warm the object cache for everything the projection is about to read.

        Purely advisory: it loads nothing that path evaluation would not load
        anyway, just in batches rather than one object at a time. Evaluation is
        unchanged, so a URI this misses is still resolved correctly on demand
        and an over-fetch changes nothing but the cache. That is deliberate --
        a bug here can cost queries but cannot corrupt a result.

        Cost is bounded by how deep the paths go, not by how many rows there
        are, which is the property the tests assert.

        With `refreshed`, the projection is fresh: everything it reaches is
        read from the store, and `refreshed` records what already was so an
        object reached twice, by two columns or two levels, is read once.
        """
        repository = self.repository

        # 1. Every resource the query itself matched, across all scopes.
        self._prefetch(
            [uri for scope_row in scope_rows for uri in scope_row.values()], refreshed
        )

        if not columns:
            self._prefetch_automatic_projection(scope_rows, depth, refreshed)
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

        longest = max(len(path.segments) for path in columns.values())

        # Each level runs in two phases. Everything the level needs is collected
        # and fetched first, and only then expanded -- expanding a collection
        # iterates it, which would otherwise resolve its members one at a time
        # and put the per-row cost straight back. A leaf is fetched at the level
        # that reads it, so flattening it afterwards costs nothing more.
        for level in range(longest):
            # A path that has run out of segments has nothing left to fetch.
            frontiers = [
                (path, values)
                for path, values in frontiers
                if level < len(path.segments)
            ]
            pending: list[str] = []
            identities: list[str] = []
            stepped: list[tuple[Path, list[Any]]] = []

            for path, values in frontiers:
                containers = self._step_frontier(values, path, level)
                # What is read off the next hop is only its mRID: it must be
                # loaded, but an expired copy is as good as a fresh one.
                reads_identity = level == len(path.segments) - 2 and (
                    path.segments[-1] == "mRID"
                )
                self._collect_uris(
                    containers,
                    identities if reads_identity else pending,
                    index=path.indices[level],
                    refreshed=refreshed,
                )
                stepped.append((path, containers))

            self._prefetch(pending, refreshed, identities)

            frontiers = [
                (path, self._expand_frontier(containers, path, level))
                for path, containers in stepped
            ]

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
                logger.trace("Not prefetching {!r}: {}", segment, error)

        return containers

    def _expand_frontier(
        self, containers: list[Any], path: Path, level: int
    ) -> list[Any]:
        """Apply any index, then flatten to the values the next segment steps from."""
        index = path.indices[level]
        expanded: list[Any] = []

        for container in containers:
            if index is not None:
                if not isinstance(container, LazyList):
                    continue
                try:
                    container = container[index]
                except IndexError:
                    continue
            expanded.extend(self._members(container))

        return expanded

    def _prefetch(
        self,
        uris: list[str],
        refreshed: set[str] | None,
        identities: Sequence[str] = (),
    ) -> None:
        """Load `uris`, reading them from the store when the query is fresh.

        `identities` are loaded when missing and otherwise left as they are,
        unless something else in `uris` reads them for more than their mRID.
        """
        if not uris and not identities:
            return
        options: dict[str, Any] = {}
        if identities:
            options["load_only"] = set(identities).difference(uris)
        if refreshed is None:
            self.repository.prefetch([*uris, *identities], **options)
        else:
            self.repository.prefetch([*uris, *identities], fresh=True, **options)
            refreshed.update(uris)

    def _prefetch_automatic_projection(
        self,
        scope_rows: list[dict[int, str]],
        depth: int,
        refreshed: set[str] | None = None,
    ) -> None:
        """Warm the one hop an automatic projection expands.

        `_flatten_value` resolves each related object to its mRID, so every
        LazyObject and LazyList field of the projected objects is read exactly
        one level deep.
        """
        repository = self.repository
        pending: list[str] = []

        for scope_row in scope_rows:
            current = max(scope_row)
            lowest = max(0, current - depth)
            # A bound one lower only visits index -1, which no row has.
            for index in range(current, lowest - 1, -1):  # pragma: no mutate
                obj = repository.object_cache.get(scope_row.get(index))
                if obj is None:
                    continue
                for value in self._object_fields(obj).values():
                    self._collect_uris([value], pending, refreshed=refreshed)

        self._prefetch(pending, refreshed)

    @staticmethod
    def _needs_loading(
        repository: Any,
        cached: Any,
        uri: str | None = None,
        refreshed: set[str] | None = None,
    ) -> bool:
        """Whether a proxy's target is unresolved, or resolved but expired.

        A fresh query (`refreshed` is a set) also wants a resolved target read
        again, once, which is why it asks about the URI.
        """
        if refreshed is not None:
            return uri not in refreshed
        if cached is None:
            return True
        tracker = getattr(repository, "_expiry", None)
        return tracker is not None and tracker.is_stale(cached)

    @staticmethod
    def _collect_uris(
        values: list[Any],
        pending: list[str],
        index: int | None = None,
        refreshed: set[str] | None = None,
    ) -> None:
        """Record the URIs of any lazy containers among `values`.

        `values` are attribute values, so proxies, objects or scalars -- never
        a plain list. With `index`, only the element a path selects is recorded, so
        `F.Terminals[0]` does not drag in the rest of the collection.
        """
        for value in values:
            if isinstance(value, LazyObject):
                if CIMQuery._needs_loading(
                    value._repo, value._cached, value._target_uri, refreshed
                ):
                    pending.append(value._target_uri)
            elif isinstance(value, LazyList):
                if index is None:
                    pending.extend(
                        value._uris[position]
                        for position, cached in enumerate(value._cached)
                        if CIMQuery._needs_loading(
                            value._repo, cached, value._uris[position], refreshed
                        )
                    )
                else:
                    try:
                        if CIMQuery._needs_loading(
                            value._repo,
                            value._cached[index],
                            value._uris[index],
                            refreshed,
                        ):
                            pending.append(value._uris[index])
                    except IndexError:
                        continue

    @staticmethod
    def _members(value: Any) -> list[Any]:
        """Flatten a value into the items a further segment would step through."""
        if isinstance(value, LazyList):
            return list(value)
        # Stepping from a None member only fails and is skipped, so keeping
        # one costs a log line, never a query or a value.
        return [] if value is None else [value]  # pragma: no mutate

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
            index = path.indices[segment_index]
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
            if value._type_iri():
                return value._type_iri()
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
        """Every field that holds a value, declared or extra."""
        return {
            key: value
            for key, value in obj._field_values().items()
            if value is not None
        }

    def _flatten_value(self, value: Any) -> Any:
        """Reduce related objects to identifiers, however they are held."""
        if isinstance(value, LazyObject):
            return self._identifier(value.load())
        if isinstance(value, DynamicCIMObject):
            return self._identifier(value)
        if isinstance(value, LazyList):
            return [self._identifier(item) for item in value.load()]
        if isinstance(value, list):
            return [self._flatten_value(item) for item in value]
        return value

    @staticmethod
    def _identifier(obj: DynamicCIMObject) -> str | None:
        """An object's mRID, or its URI when it has none."""
        return obj.mRID or obj.uri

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

    def _root_class_namespace(self) -> str | None:
        """The namespace the root class lives in.

        What the caller named. When none was named, the one that declares a
        class of that name, with the default namespace as the pick where it is
        one of several: so a class that only the ontology of another namespace
        declares is found without being asked for by namespace.
        """
        if not self._root_inferred or self.root_class is None:
            return self.root_namespace
        repository = self.repository
        # A default namespace is what makes the root inferred, so the class has
        # an IRI at the very least in it.
        class_iri = (
            repository._class_iri_for(self.root_class)
            or f"{self.root_namespace}{self.root_class}"
        )
        return repository._registry.split(class_iri)[0]

    def _root_class_iri(self) -> str | None:
        """The IRI of the root class, or None when it is named in no namespace."""
        namespace = self._root_class_namespace()
        if self.root_class is None or namespace is None:
            return None
        return f"{namespace}{self.root_class}"

    def _compile_plan(self) -> _CompiledPlan:
        compiler = _SparqlCompiler(
            self.repository,
            self._root_class_namespace(),
            self.root_class,
            polymorphic=self.polymorphic,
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
        return _CompiledPlan(plan, current_variable, tuple(scope_variables))

    def _root_pattern(self, root_variable: str, compiler: _SparqlCompiler) -> str:
        if self.root_class is None:
            values = " ".join(f"<{uri}>" for uri in self.uris)
            return f"VALUES {root_variable} {{ {values} }}"

        if compiler._namespace is not None:
            # One class: the exact form; several (its subclasses, the names
            # an alias gives them): any of them.
            types = compiler._classes[root_variable]
            if len(types) == 1:
                return f"{root_variable} <{RDF_TYPE}> <{types[0]}> ."
            return compiler._type_pattern(root_variable, types)

        type_variable = compiler._variable("root_type")
        return f"""
            {root_variable} <{RDF_TYPE}> {type_variable} .
            FILTER(
                STRENDS(STR({type_variable}), {compiler._literal(f"#{self.root_class}")})
                || STRENDS(STR({type_variable}), {compiler._literal(f"/{self.root_class}")})
            )
        """


def _paths(expression: Expression) -> Iterator[Path]:
    """Every property path an expression reads, however deeply nested."""
    if isinstance(expression, ComparisonExpression):
        path = expression.path
        # A Path's .path is another Path with the same indices, so reading
        # it for a plain path would find the same indices.
        if isinstance(path, CollectionCount):  # pragma: no mutate
            path = path.path
        yield path
    elif isinstance(expression, (StringExpression, ExistsExpression)):
        yield expression.path
    elif isinstance(expression, AnyExpression):
        yield expression.path
        yield from _paths(expression.expression)
    elif isinstance(expression, NotExpression):
        yield from _paths(expression.expression)
    elif isinstance(expression, LogicalExpression):
        yield from _paths(expression.left)
        yield from _paths(expression.right)


class _SparqlCompiler:
    """Compile the backend-neutral expression AST into portable SPARQL 1.1."""

    def __init__(
        self,
        repository: CIMRepository,
        namespace: str | None = None,
        root_class: str | None = None,
        *,
        polymorphic: bool = True,
    ) -> None:
        self._repository = repository
        self._polymorphic = polymorphic
        self._registry = repository._registry
        self._catalog = repository._predicates
        self._namespace = namespace
        self._root_class = root_class
        self._index = 0
        self._legacy_mode: bool | None = None
        #: Variable -> the classes (IRIs) its resources are known to have.
        self._classes: dict[str, tuple[str, ...]] = {}
        if namespace is not None and root_class is not None:
            self._classes["?root"] = self._family((f"{namespace}{root_class}",))

    @property
    def _legacy(self) -> bool:
        """Whether no namespace is known, so names are matched by their suffix.

        Neither the query nor the repository names one, and the store declares
        none. Decided once per compilation: it may cost the one query that
        discovers the store's namespaces, and only for a repository that names
        none.
        """
        if self._legacy_mode is None:
            self._legacy_mode = self._namespace is None and self._registry.is_legacy()
        return self._legacy_mode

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
        """Walk `segments` from `base_variable`; return the patterns and the end."""
        patterns: list[str] = []
        current_variable = base_variable
        for segment in self._merge_prefixes(segments):
            next_variable = self._variable("node")
            predicate_variable = self._variable("predicate")
            if self._is_collection_segment(segment):
                pattern = self._collection_hop(
                    current_variable, predicate_variable, next_variable, segment
                )
            else:
                pattern = self._property_pattern(
                    current_variable, predicate_variable, next_variable, segment
                )
            patterns.append(pattern)
            current_variable = next_variable
        return "\n".join(patterns), current_variable

    def _merge_prefixes(self, segments: tuple[str, ...]) -> tuple[str, ...]:
        """Read ``F.eu.shortName`` as the qualified ``eu:shortName``.

        Only a lowercase segment that is a registered prefix, followed by
        another segment. A field that has the prefix's name wins, since it
        was there first, and a warning says the prefix was not used.
        """
        if self._legacy or not any(
            segment[:1].islower() and ":" not in segment for segment in segments[:-1]
        ):
            return segments
        merged: list[str] = []
        position = 0
        while position < len(segments):
            segment = segments[position]
            if (
                position + 1 < len(segments)
                and segment[:1].islower()
                and ":" not in segment
                and self._registry.namespace_for(segment) is not None
            ):
                if self._catalog.named_any(segment):
                    self._registry.warn_once(
                        ("prefix-or-field", (segment,)),
                        f"{segment!r} is both a namespace prefix and a field here; "
                        f"reading it as the field. To use the namespace, write "
                        f"{segment}:{segments[position + 1]!r} instead.",
                        NamespaceWarning,
                    )
                else:
                    merged.append(f"{segment}:{segments[position + 1]}")
                    position += 2
                    continue
            merged.append(segment)
            position += 1
        return tuple(merged)

    def _collection_hop(
        self, owner: str, predicate_variable: str, member: str, segment: str
    ) -> str:
        """Bind `member` to each resource of the collection `segment` on `owner`.

        A collection is the reverse of a link: its members point at the owner.
        The link is the predicate of the member class whose range is the owner's
        class, and the members are typed by the class the data states.
        """
        qualified = self._qualified_class(segment)
        source_class = (
            self._registry.split(qualified)[1] if qualified else self._singular(segment)
        )
        if self._legacy:
            return self._suffix_hop(owner, predicate_variable, member, source_class)
        predicates = self._widen(self._link_predicates(source_class, owner, qualified))
        types = self._family(self._member_types(source_class, predicates, qualified))
        self._classes[member] = types
        type_pattern = self._type_pattern(member, types)
        predicate_pattern = self._predicate_pattern(
            member, predicate_variable, owner, predicates
        )
        return f"{type_pattern}\n{predicate_pattern}"

    def _suffix_hop(
        self, owner: str, predicate_variable: str, member: str, source_class: str
    ) -> str:
        """A collection hop in a store that names no namespace: match by suffix."""
        type_variable = self._variable("type")
        ends = " || ".join(
            f"STRENDS(STR({type_variable}), {self._literal(mark + source_class)})"
            for mark in "#/"
        )
        contains = " || ".join(
            f"CONTAINS(STR({predicate_variable}), "
            f"{self._literal(mark + source_class + '.')})"
            for mark in "#/"
        )
        return f"""
            {member} a {type_variable} .
            {member} {predicate_variable} {owner} .
            FILTER({ends})
            FILTER({contains})
        """

    def _link_predicates(
        self, source_class: str, owner: str, qualified: str | None
    ) -> tuple[str, ...]:
        """The predicates of `source_class` that can point at the owner variable.

        Those named for the owner's class (``Terminal.ConnectivityNode``), else
        those whose range is the owner's class or one of its ancestors (the
        ontology's ``Terminal.ConductingEquipment`` for a line), else every
        predicate of the class: it is the class's own, whatever it points at.
        """
        candidates = self._catalog.owned_by_any(source_class)
        if qualified:
            namespaces = {
                self._registry.split(iri)[0]
                for iri in self._registry.equivalents(qualified)
            }
            candidates = tuple(
                p for p in candidates if self._registry.split(p)[0] in namespaces
            )
        owners = self._classes.get(owner, ())
        if len(candidates) < 2 or not owners:
            return candidates
        by_name = tuple(
            p
            for p in candidates
            if any(p.endswith(f".{self._registry.split(c)[1]}") for c in owners)
        )
        if by_name:
            return by_name
        if not self._registry.has_ontology():
            return candidates
        ontology = self._repository._ontology
        by_range = tuple(
            p
            for p in candidates
            if any(ontology.range_matches(ontology.range_of(p), c) for c in owners)
        )
        return by_range or candidates

    def _member_types(
        self, source_class: str, predicates: tuple[str, ...], qualified: str | None
    ) -> tuple[str, ...]:
        """The class IRIs the members of a collection are typed with.

        What the data states for that class name, else the namespaces of the
        predicates that link it.
        """
        if qualified:
            return tuple(sorted(self._registry.equivalents(qualified)))
        observed = self._catalog.types_named(source_class)
        if observed:
            return observed
        return tuple(
            sorted({f"{self._registry.split(p)[0]}{source_class}" for p in predicates})
        )

    def _family(self, classes: tuple[str, ...]) -> tuple[str, ...]:
        """What a pattern typed with `classes` has to accept.

        The classes, each under the names the data may give it (a namespace the
        data states beside the ontology's), and unless the query is exact,
        every class beneath them. A single class that nothing else stands for
        stays as it is, so the pattern keeps its plain form.
        """
        registry = self._registry
        family = dict.fromkeys(classes)
        if self._polymorphic and classes:
            ontology = self._repository._ontology
            for seed in sorted({e for c in classes for e in registry.equivalents(c)}):
                family.update(dict.fromkeys(ontology.descendants(seed)))
        for member in list(family):
            family.update(dict.fromkeys(registry.equivalents(member)))
        return tuple(family)

    def _type_pattern(self, variable: str, types: tuple[str, ...]) -> str:
        """Bind `variable` to resources typed with one of `types`."""
        types = types or (NO_MATCH,)
        if len(types) == 1:
            return f"{variable} a <{types[0]}> ."
        type_variable = self._variable("type")
        values = " ".join(f"<{iri}>" for iri in types)
        return f"VALUES {type_variable} {{ {values} }}\n{variable} a {type_variable} ."

    def _property_pattern(
        self, owner: str, predicate_variable: str, value: str, name: str
    ) -> str:
        """Bind `value` to the property `name` of `owner`.

        Through the predicates the data states for it, in any namespace; none,
        in a store that names namespaces, matches nothing. Only a store that
        names none falls back to any predicate whose local name ends in it.
        """
        if self._legacy and not self._is_qualified(name):
            return f"""
            {owner} {predicate_variable} {value} .
            FILTER(STRENDS(STR({predicate_variable}), {self._literal(f".{name}")}))
        """
        predicates = self._widen(
            self._predicates_for(name, self._classes.get(owner, ()))
        )
        return self._predicate_pattern(owner, predicate_variable, value, predicates)

    def _widen(self, iris: tuple[str, ...]) -> tuple[str, ...]:
        """`iris` and every IRI an alias makes them equal to, sorted.

        The vocabulary declares one spelling; data stated under an alias
        namespace (Nordic44's ``CIM100-EuropeanExtension/1/0#`` for the
        ontology's ``CIM100-European#``) uses the other, and must match too.
        """
        if not iris:
            return iris
        return tuple(
            sorted({same for iri in iris for same in self._registry.equivalents(iri)})
        )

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
        segments = self._merge_prefixes(path.segments)
        traversal_patterns, owner_variable = self.traverse(base_variable, segments[:-1])
        predicate_variable = self._variable("property")
        value_variable = self._variable("value")
        pattern = self._property_pattern(
            owner_variable, predicate_variable, value_variable, segments[-1]
        )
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

    def _predicates_for(
        self, name: str, classes: tuple[str, ...] = ()
    ) -> tuple[str, ...]:
        """The predicates a property name can mean, in any namespace.

        A qualified name is exactly its predicate (and its aliases); with no
        owner (``eu:shortName``, which is ``F.eu.shortName``) it is every
        predicate of that short name in that namespace. A short name is every
        predicate of that name the data states, narrowed to those the data
        states for the owner's class when that is known: ``name`` on a line is
        not ``Terminal.name``.
        """
        if self._is_qualified(name):
            equivalents = self._registry.equivalents(self._registry.expand(name))
            local = self._registry.split(equivalents[0])[1]
            if "." in local:
                return tuple(sorted(equivalents))
            namespaces = {self._registry.split(e)[0] for e in equivalents}
            return tuple(
                p
                for p in self._catalog.named_any(local)
                if self._registry.split(p)[0] in namespaces
            )
        if self._legacy:
            return ()
        candidates = self._catalog.named_any(name)
        if not classes or len(candidates) < 2:
            return candidates
        observed: set[str] = set()
        for iri in classes:
            for equivalent in self._registry.equivalents(iri):
                observed |= self._catalog.used_on(equivalent)
        return tuple(p for p in candidates if p in observed) or candidates

    @staticmethod
    def _is_qualified(name: str) -> bool:
        """Whether a path segment names its namespace (``eu:X.y`` or a full IRI)."""
        return ":" in name

    def _qualified_class(self, segment: str) -> str | None:
        """The class IRI a qualified collection segment names, else None."""
        if not self._is_qualified(segment):
            return None
        namespace, local = self._registry.split(self._registry.expand(segment))
        return f"{namespace}{self._singular(local)}"

    def _is_collection_segment(self, segment: str) -> bool:
        """Whether a path segment, qualified or not, names a collection."""
        if self._is_qualified(segment):
            local = self._registry.split(self._registry.expand(segment))[1]
            return "." not in local and self._is_collection(local)
        return self._is_collection(segment)

    @staticmethod
    def _predicate_pattern(
        subject: str,
        predicate_variable: str,
        obj: str,
        predicates: tuple[str, ...],
    ) -> str:
        """Bind `predicate_variable` to `predicates`, or write the one directly.

        No predicate binds the one IRI that nothing is stated with, so the
        pattern matches nothing: an empty VALUES block would say the same, but
        rdflib cannot evaluate one that stands alone.
        """
        predicates = predicates or (NO_MATCH,)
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
