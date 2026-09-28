"""SPARQL graph repository and dynamic CIM instance loader."""

from __future__ import annotations

import re
import warnings
from collections.abc import Iterable, Iterator, Sequence
from contextlib import contextmanager
from itertools import groupby
from operator import itemgetter
from time import perf_counter
from typing import Any
from uuid import uuid4

from loguru import logger

from lazycim.changes import ChangeStatus
from lazycim.constants import (
    DEFAULT_BATCH_SIZE,
    RDF_TYPE,
    RDFS_DOMAIN,
    RDFS_RANGE,
    RDFS_SUBCLASS_OF,
    XSD_TYPE_MAP,
)
from lazycim.lazy import (
    CIMClass,
    LazyGraphClasses,
    LazyList,
    LazyObject,
    _RepoBoundClasses,
)
from lazycim.models import DynamicCIMObject, DynamicModelFactory
from lazycim.query import CIMQuery
from lazycim.sparql import iri, values_block
from lazycim.sparql import literal as sparql_literal
from lazycim.stats import QueryStats

# Matches any RFC 3986 URI scheme (e.g. http://, file://, ftp://) so backends
# such as RDFStore that emit file:// resource URIs are still treated as references.
_URI_SCHEME_PATTERN = re.compile(r"^[a-zA-Z][a-zA-Z0-9+.-]*://")


class CIMRepository:
    """Client repository for loading and introspecting CIM models from a SPARQL database.

    Attributes and linked relationships are lazily resolved upon property access.
    If the ontology is missing from the database, models are dynamically generated
    and expanded based on the discovered instance attributes.

    Parameters
    ----------
    cim_db : Any
        A database connection interface providing an `execute(sparql: str)` method.
    default_namespace : str | None
        Namespace used when creating new objects via `L` if none is given explicitly.
    batch_size : int
        How many resources are loaded per round trip. Larger batches mean
        fewer round trips but bigger VALUES blocks; the default keeps a block
        well inside the request-size limits of typical SPARQL endpoints.
    """

    def __init__(
        self,
        cim_db: Any,
        default_namespace: str | None = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
    ) -> None:
        if batch_size < 1:
            raise ValueError(f"batch_size must be at least 1, got {batch_size}")
        self.db = cim_db
        self.batch_size = batch_size
        self.models = DynamicModelFactory()
        self.schema_cache: dict[str, dict[str, type]] = {}
        self.object_cache: dict[str, DynamicCIMObject] = {}
        self._namespace_predicates: dict[str, dict[str, tuple[str, ...]]] = {}
        self._namespace_collection_predicates: dict[
            str, dict[str, tuple[str, ...]]
        ] = {}
        self.default_namespace = self._normalize_namespace(default_namespace)
        self._namespace_warning_emitted = False
        self._ontology_schema_cache: dict[str, dict[str, tuple[type, str]]] = {}
        self._chain_cache: dict[str, tuple[str, ...]] = {}
        self._range_cache: dict[str, str | None] = {}
        self._domain_cache: dict[str, list[tuple[str, str | None]]] = {}
        self._empty_collection_cache: dict[tuple[str, str], str | None] = {}
        self._created: dict[str, DynamicCIMObject] = {}
        self._modified: dict[str, dict[str, tuple[Any, Any]]] = {}
        self._deleted: dict[str, DynamicCIMObject] = {}
        self.stats = QueryStats()
        self.L = _RepoBoundClasses(self)

    # ======================================================
    # Instrumentation
    # ======================================================

    def reset_stats(self) -> None:
        """Zero the backend work counters."""
        self.stats.reset()

    def invalidate_caches(
        self, *, ontology: bool = True, instances: bool = True
    ) -> None:
        """Discard cached discovery, forcing it to be re-read from the backend.

        The ontology caches are a snapshot taken when the repository first
        needed them, so a schema edited by another writer is not picked up
        until they are dropped.

        Pending created, modified and deleted objects are never discarded --
        use `rollback()` for that -- so uncommitted work survives.

        Parameters
        ----------
        ontology : bool
            Drop the class hierarchy, schema, range and predicate catalogs.
        instances : bool
            Drop loaded objects, except those with pending changes.
        """
        if ontology:
            self.schema_cache.clear()
            self._ontology_schema_cache.clear()
            self._chain_cache.clear()
            self._range_cache.clear()
            self._domain_cache.clear()
            self._empty_collection_cache.clear()
            self._namespace_predicates.clear()
            self._namespace_collection_predicates.clear()

        if instances:
            # Anything with uncommitted work stays, or committing it later
            # would write against an object the repository no longer tracks.
            pending = set(self._created) | set(self._modified) | set(self._deleted)
            for key, obj in list(self.object_cache.items()):
                if obj.uri not in pending:
                    del self.object_cache[key]

    @contextmanager
    def measure(self) -> Iterator[QueryStats]:
        """Measure the backend work done inside the block.

        The yielded object is filled in when the block exits, so an assertion
        reads the work of exactly that block rather than of the whole session::

            with repo.measure() as work:
                repo.query(L.ACLineSegments).all()
            assert work.queries == 3
        """
        before = self.stats.copy()
        delta = QueryStats()
        try:
            yield delta
        finally:
            for name, value in vars(self.stats - before).items():
                setattr(delta, name, value)

    # ======================================================
    # Public API
    # ======================================================

    def from_mRID(self, mrid: str) -> DynamicCIMObject:
        """Fetch a CIM object by its unique Master Resource Identifier (`mRID`).

        Parameters
        ----------
        mrid : str
            The unique identifier string of the CIM entity.

        Returns
        -------
        DynamicCIMObject
            The dynamically constructed CIM object instance.

        Raises
        ------
        ValueError
            If no matching entity with the specified `mRID` is found.
        """
        if mrid in self.object_cache:
            return self.object_cache[mrid]

        uri = self._uri_from_mrid(mrid)
        if uri is None:
            raise ValueError(f"Could not find object with mRID={mrid}")

        return self.from_uri(uri)

    def from_uri(self, uri: str) -> DynamicCIMObject:
        """Fetch a CIM object by its full RDF URI.

        Parameters
        ----------
        uri : str
            The RDF resource URI.

        Returns
        -------
        DynamicCIMObject
            The dynamically constructed CIM object instance.
        """
        if uri in self.object_cache:
            logger.trace("Returning cached object for URI {uri}", uri=uri)
            return self.object_cache[uri]

        forward, reverse = self._fetch_instance_rows([uri])
        values, rdf_types = self._group_instance_rows(
            uri, forward.get(uri, []), reverse.get(uri, [])
        )
        return self._materialize(uri, values, rdf_types)

    def from_uris(self, uris: Iterable[str]) -> list[DynamicCIMObject]:
        """Fetch many CIM objects at once, in the order requested.

        Costs a bounded number of queries rather than a multiple of the number
        of objects; see :meth:`prefetch`.
        """
        requested = list(uris)
        self.prefetch(requested)
        return [self.from_uri(uri) for uri in requested]

    def prefetch(self, uris: Iterable[str]) -> None:
        """Load every not-yet-cached resource in `uris` in bounded queries.

        Idempotent, and never reloads something already in the cache: doing so
        would replace an object a caller still holds, discarding any pending
        edits on it.
        """
        pending: list[str] = []
        seen: set[str] = set()

        for uri in uris:
            if uri in seen or uri in self.object_cache or not self._looks_like_uri(uri):
                continue
            seen.add(uri)
            pending.append(uri)

        if not pending:
            return

        logger.trace("Prefetching {count} CIM resources", count=len(pending))
        forward, reverse = self._fetch_instance_rows(pending)

        for uri in pending:
            if uri in self.object_cache:
                continue
            values, rdf_types = self._group_instance_rows(
                uri, forward.get(uri, []), reverse.get(uri, [])
            )
            self._materialize(uri, values, rdf_types)

    def _materialize(
        self, uri: str, values: dict[str, Any], rdf_types: list[str]
    ) -> DynamicCIMObject:
        """Build, validate and cache the object for one resource's field values."""
        rdf_type = self._resolve_rdf_type(rdf_types)
        if rdf_type:
            class_name = (
                rdf_type.split("#")[-1] if "#" in rdf_type else rdf_type.split("/")[-1]
            )
            logger.trace(
                "Resolved RDF type for {uri}: {rdf_type} -> class {class_name}",
                uri=uri,
                rdf_type=rdf_type,
                class_name=class_name,
            )
        else:
            class_name = "DynamicCIMObject"
            logger.trace(
                "No RDF type available for {uri}; falling back to generic DynamicCIMObject",
                uri=uri,
            )

        # 1. Discover schema from ontology if present
        schema = self._get_schema(rdf_type) if rdf_type else {}

        # Fields present before discovery augmentation are ontology-sourced and
        # must never be retyped once known (unlike discovered fields, which may
        # be safely widened from int to float).
        ontology_field_names = frozenset(schema)

        # Ontology info was resolvable (more than the always-present mRID), yet
        # there is no namespace to stamp `_ontology_fields` with below -- warn
        # once so debug_object()'s UNKNOWN provenance isn't a silent surprise.
        if (
            not self._namespace_warning_emitted
            and not self.default_namespace
            and ontology_field_names - {"mRID"}
        ):
            self._namespace_warning_emitted = True
            warnings.warn(
                f"Ontology definitions were found for {class_name!r} but this "
                "CIMRepository has no default_namespace set; debug_object() "
                "provenance and strict field validation will be unavailable. "
                "Pass default_namespace=<namespace> to CIMRepository to enable them.",
                UserWarning,
                stacklevel=2,
            )

        # 2. Augment schema based on discovered attributes if ontology is missing or incomplete
        new_fields = []
        for field_name, value in values.items():
            if field_name not in schema:
                schema[field_name] = self._infer_python_type(value)
                new_fields.append(field_name)

        if new_fields:
            logger.trace(
                "Ontology schema incomplete for {class_name}; added discovered fields: {fields}",
                class_name=class_name,
                fields=new_fields,
            )

        # 3. Create or fetch dynamic Pydantic model
        model_cls = self.models.get_or_create(
            class_name, schema, ontology_field_names=ontology_field_names
        )

        # Stamp strict ontology-only fields (never discovered ones) when a default
        # namespace is configured, so later modifications can be validated against it.
        if self.default_namespace and rdf_type:
            ontology_schema = self._get_ontology_schema(
                class_name, self.default_namespace
            )
            ontology_fields = frozenset(ontology_schema) | {"mRID"}
            self.models.ontology_fields[class_name] = ontology_fields
            model_cls._ontology_fields = ontology_fields

        # 4. Instantiate and validate
        obj = model_cls.model_validate(values)
        obj._repo = self
        obj._uri = uri
        obj._rdf_type = rdf_type
        logger.trace(
            "Validated object {class_name} for {uri} with {field_count} values",
            class_name=class_name,
            uri=uri,
            field_count=len(values),
        )

        self.object_cache[uri] = obj
        mrid = getattr(obj, "mRID", None)
        if mrid:
            self.object_cache[mrid] = obj

        return obj

    def _resolve_rdf_type(self, candidates: list[str]) -> str | None:
        """Pick the most specific rdf:type among those declared on a resource."""
        if not candidates:
            return None

        # Filter out root OWL/RDFS generic types if a more specific CIM type exists
        meaningful = [
            candidate
            for candidate in candidates
            if not candidate.endswith(("#Thing", "#Resource", "/Thing", "/Resource"))
        ]
        return self._most_specific_type(meaningful or candidates)

    def query(self, cim_class: CIMClass, namespace: str | None = None) -> CIMQuery:
        """Create a lazy query rooted in all instances of a CIM class."""
        if namespace is None:
            namespace = self.default_namespace

        if not isinstance(cim_class, CIMClass):
            raise TypeError("query() expects a CIM class token from L.")
        return CIMQuery(
            self,
            (),
            root_class=cim_class.class_name,
            root_namespace=self._normalize_namespace(namespace),
        )

    # ======================================================
    # Object creation and change tracking
    # ======================================================

    def status(self) -> ChangeStatus:
        """Return a snapshot of pending created, modified, and deleted objects."""
        return ChangeStatus(
            created=list(self._created.values()),
            modified={uri: dict(fields) for uri, fields in self._modified.items()},
            deleted=list(self._deleted.values()),
        )

    def add(self, obj: DynamicCIMObject) -> DynamicCIMObject:
        """Register an object (e.g. built off-repository) as created and track it."""
        uri = obj.uri
        if uri is None:
            raise ValueError("Cannot track an object without a URI.")
        obj._repo = self
        self._created[uri] = obj
        self.object_cache[uri] = obj
        if obj.mRID:
            self.object_cache[obj.mRID] = obj
        return obj

    def delete(self, obj: DynamicCIMObject) -> None:
        """Mark an object for deletion; takes effect on the next `commit()`."""
        uri = obj.uri
        if uri is None:
            raise ValueError("Cannot delete an object without a URI.")
        self._deleted[uri] = obj

    def commit(self) -> None:
        """Persist all pending created, modified, and deleted changes to the backend.

        Operations are collected in order and then coalesced into contiguous
        runs of additions and removals, so a commit costs a handful of backend
        calls instead of one per triple.

        The order is preserved rather than grouped by kind: a removal can match
        a triple added earlier in the same commit, so running every addition
        first would change what a commit means.
        """
        operations: list[tuple[str, tuple]] = []

        for uri, obj in list(self._created.items()):
            operations.extend(self._created_operations(uri, obj))

        # Within the modification phase the removals are grouped ahead of the
        # additions, which keeps them to two runs instead of two per field. It
        # is safe only here: a removal targets (uri, predicate, old value) and
        # the same uri and predicate is modified at most once, so it cannot
        # match an addition made for another field or another object.
        modification_removals: list[tuple[str, tuple]] = []
        modification_additions: list[tuple[str, tuple]] = []
        for uri, field_changes in list(self._modified.items()):
            for name, (old_value, new_value) in field_changes.items():
                for operation in self._modification_operations(
                    uri, name, old_value, new_value
                ):
                    target = (
                        modification_removals
                        if operation[0] == "remove"
                        else modification_additions
                    )
                    target.append(operation)
        operations.extend(modification_removals)
        operations.extend(modification_additions)

        for uri in list(self._deleted):
            operations.extend(self._deletion_operations(uri))

        for kind, run in groupby(operations, key=itemgetter(0)):
            triples = [operation for _kind, operation in run]
            if kind == "add":
                self._write_triples(triples)
            else:
                self._remove_triples(triples)

        self._created.clear()
        self._modified.clear()
        self._deleted.clear()

    def _write_triples(self, triples: list[tuple]) -> None:
        """Send additions to the backend, in one call when it supports it."""
        if not triples:
            return
        # Duck-typed backends predate the batch API and do not inherit the
        # Protocol default, so capability is probed rather than assumed.
        batch = getattr(self.db, "add_triples", None)
        if batch is not None:
            batch(triples)
        else:
            for subject, predicate, obj in triples:
                self.db.add_triple(subject, predicate, obj)
        self.stats.record_write(written=len(triples))

    def _remove_triples(self, patterns: list[tuple]) -> None:
        """Send removals to the backend, in one call when it supports it."""
        if not patterns:
            return
        batch = getattr(self.db, "remove_triples", None)
        if batch is not None:
            batch(patterns)
        else:
            for subject, predicate, obj in patterns:
                self.db.remove_triple(subject, predicate, obj)
        self.stats.record_write(removed=len(patterns))

    def rollback(self) -> None:
        """Discard all pending created, modified, and deleted changes."""
        for uri, field_changes in self._modified.items():
            obj = self.object_cache.get(uri)
            if obj is None:
                continue
            for name, (old_value, _new_value) in field_changes.items():
                self._set_field_untracked(obj, name, old_value)

        for uri, obj in self._created.items():
            self.object_cache.pop(uri, None)
            if obj.mRID:
                self.object_cache.pop(obj.mRID, None)

        self._created.clear()
        self._modified.clear()
        self._deleted.clear()

    def _create_object(
        self, class_name: str, namespace: str | None, fields: dict[str, Any]
    ) -> DynamicCIMObject:
        """Build, validate, and track a new ontology-driven object (used by `repo.L`)."""
        resolved_namespace = (
            self._normalize_namespace(namespace) or self.default_namespace
        )
        if resolved_namespace is None:
            raise ValueError(
                "No namespace provided and repository has no default_namespace."
            )

        ontology = self._get_ontology_schema(class_name, resolved_namespace)
        unknown_fields = set(fields) - set(ontology) - {"mRID"}
        if unknown_fields:
            raise TypeError(
                f"{class_name} has no ontology field(s): {', '.join(sorted(unknown_fields))}"
            )

        model_cls = self.models.get_or_create_ontology_only(
            class_name,
            {name: field_type for name, (field_type, _predicate) in ontology.items()},
        )

        mrid = fields.pop("mRID", None) or str(uuid4())
        uri = f"urn:uuid:{mrid}"

        obj = model_cls.model_validate({"mRID": mrid, **fields})
        obj._repo = self
        obj._uri = uri

        self._created[uri] = obj
        self.object_cache[uri] = obj
        self.object_cache[mrid] = obj
        return obj

    def _resolve_child_predicate(
        self,
        child_class: str,
        field_name: str,
        owner: DynamicCIMObject,
        owner_class: str | None = None,
    ) -> str:
        """Resolve which ontology field on `child_class` points back to `owner`."""
        namespace = self.default_namespace
        if namespace is None:
            raise ValueError(
                "Repository has no default_namespace to resolve relationships."
            )

        ontology = self._get_ontology_schema(child_class, namespace)
        owner_type = f"{namespace}{owner_class or type(owner).__name__}"
        candidates = [
            name
            for name, (_field_type, predicate) in ontology.items()
            if self._range_matches(self._predicate_range(predicate), owner_type)
        ]
        if len(candidates) != 1:
            raise ValueError(
                f"Cannot resolve a unique relationship field on {child_class} for "
                f"'{field_name}' (found {len(candidates)} candidate(s))."
            )
        return candidates[0]

    def _resolve_empty_collection(
        self,
        class_name: str,
        uri: str,
        field_name: str,
        owner_class: str | None = None,
    ) -> LazyList | None:
        """Return an empty, attachable `LazyList` if the ontology defines this reverse collection.

        `DynamicCIMObject.__getattribute__` calls this for every capitalized
        attribute that reads as None, so it runs constantly. Only the
        *resolution* is cached, never the returned list: each caller gets its
        own, bound to its own owner.
        """
        namespace = self.default_namespace
        if namespace is None or field_name.startswith("_"):
            return None

        capitalized = field_name[:1].upper() + field_name[1:]
        cache_key = (class_name, capitalized)

        if cache_key in self._empty_collection_cache:
            resolved = self._empty_collection_cache[cache_key]
        else:
            resolved = self._resolve_collection_predicate(
                class_name, capitalized, namespace
            )
            self._empty_collection_cache[cache_key] = resolved

        if resolved is None:
            return None

        return LazyList(
            self,
            [],
            owner_uri=uri,
            field_name=capitalized,
            owner_class=owner_class or class_name,
        )

    def _resolve_collection_predicate(
        self, class_name: str, capitalized: str, namespace: str
    ) -> str | None:
        """Find the predicate on the owning class that ranges over `class_name`."""
        owner_class_name = LazyGraphClasses._singular(capitalized)
        owner_schema = self._get_ontology_schema(owner_class_name, namespace)
        target_rdf_type = f"{namespace}{class_name}"

        for _field_type, predicate in owner_schema.values():
            if predicate == f"{namespace}IdentifiedObject.mRID":
                continue
            if self._range_matches(self._predicate_range(predicate), target_rdf_type):
                return predicate
        return None

    def _predicate_range(self, predicate_uri: str) -> str | None:
        """Return the rdfs:range URI declared for `predicate_uri`, if any.

        Memoized including the absent case: this is called once per ontology
        predicate while resolving a relationship, so an uncached miss is
        re-queried on every attribute access.
        """
        if predicate_uri in self._range_cache:
            return self._range_cache[predicate_uri]

        rows = self._query(
            f"""
            SELECT ?range
            WHERE {{
                {iri(predicate_uri)} <{RDFS_RANGE}> ?range .
            }}
            """,
            kind="ontology",
        )
        declared = rows[0]["range"] if rows else None
        self._range_cache[predicate_uri] = declared
        return declared

    def _domain_properties(
        self, classes: Sequence[str]
    ) -> dict[str, list[tuple[str, str | None]]]:
        """Return `{class: [(property, range), ...]}` for every class given.

        Asked for the whole inheritance chain in one query rather than one per
        class: a CGMES leaf sits six levels deep, so the per-class form costs
        six round trips to learn one schema.
        """
        unknown = [cls for cls in classes if cls not in self._domain_cache]

        if unknown:
            rows = self._query(
                f"""
                SELECT ?cls ?property ?range
                WHERE {{
                    {values_block("?cls", unknown)}
                    ?property <{RDFS_DOMAIN}> ?cls .
                    OPTIONAL {{ ?property <{RDFS_RANGE}> ?range . }}
                }}
                """,
                kind="ontology",
            )

            discovered: dict[str, list[tuple[str, str | None]]] = {
                cls: [] for cls in unknown
            }
            for row in rows:
                cls = row.get("cls")
                property_uri = row.get("property")
                if not cls or not property_uri:
                    continue
                discovered.setdefault(cls, []).append((property_uri, row.get("range")))

            for cls, properties in discovered.items():
                # Sorted so a colliding local name resolves the same way on
                # every run; SPARQL does not promise an order.
                self._domain_cache[cls] = sorted(properties)

        return {cls: self._domain_cache.get(cls, []) for cls in classes}

    def _range_matches(self, range_uri: str | None, concrete_rdf_type: str) -> bool:
        """Return True if `concrete_rdf_type` is (or is a subclass of) `range_uri`.

        Real ontologies often declare a relationship's range as an ancestor class
        (e.g. `Measurement.Terminal` ranges over `ACDCTerminal`, not `Terminal`).
        """
        if range_uri is None:
            return False
        return range_uri in self._inheritance_chain(concrete_rdf_type)

    def _record_modification(
        self, obj: DynamicCIMObject, name: str, old_value: Any, new_value: Any
    ) -> None:
        """Track a field change on an already-tracked object, unless it is still pending creation."""
        uri = obj.uri
        if uri is None or old_value == new_value or uri in self._created:
            return
        field_changes = self._modified.setdefault(uri, {})
        if name in field_changes:
            original_old, _ = field_changes[name]
            if original_old == new_value:
                del field_changes[name]
                if not field_changes:
                    del self._modified[uri]
                return
            field_changes[name] = (original_old, new_value)
        else:
            field_changes[name] = (old_value, new_value)

    @staticmethod
    def _set_field_untracked(obj: DynamicCIMObject, name: str, value: Any) -> None:
        """Restore a field value on `obj` without recording it as a further change."""
        repo = obj._repo
        obj._repo = None
        try:
            setattr(obj, name, value)
        finally:
            obj._repo = repo

    @staticmethod
    def _triple_value(value: Any) -> Any:
        """Reduce a field value to something writable as an RDF triple object."""
        if isinstance(value, (DynamicCIMObject, LazyObject)):
            return value.uri
        return value

    def _created_operations(
        self, uri: str, obj: DynamicCIMObject
    ) -> list[tuple[str, tuple]]:
        """Return the additions that persist a newly created object."""
        class_name = type(obj).__name__
        namespace = self.default_namespace
        ontology = self._get_ontology_schema(class_name, namespace)

        operations: list[tuple[str, tuple]] = [
            ("add", (uri, RDF_TYPE, f"{namespace}{class_name}"))
        ]
        obj._rdf_type = f"{namespace}{class_name}"
        for field_name, (_field_type, predicate) in ontology.items():
            value = getattr(obj, field_name, None)
            if value is None or isinstance(value, LazyList):
                # A to-many association has no single triple object: each member
                # carries the link on its own side (see `LazyList.add`). Reading
                # such a field also materializes an empty `LazyList` rather than
                # None (`DynamicCIMObject.__getattribute__`), so without this
                # guard every unset collection would be written to the graph as
                # the literal "<LazyList count=0>".
                continue
            operations.append(("add", (uri, predicate, self._triple_value(value))))

        self.object_cache[uri] = obj
        if obj.mRID:
            self.object_cache[obj.mRID] = obj

        return operations

    def _modification_operations(
        self, uri: str, field_name: str, old_value: Any, new_value: Any
    ) -> list[tuple[str, tuple]]:
        """Return the removal and addition that replace one field value."""
        obj = self.object_cache.get(uri)
        class_name = type(obj).__name__ if obj is not None else None
        namespace = self.default_namespace
        predicate = None
        if class_name and namespace:
            ontology = self._get_ontology_schema(class_name, namespace)
            predicate = ontology.get(field_name, (None, None))[1]
        if predicate is None:
            return []

        operations: list[tuple[str, tuple]] = []
        if old_value is not None:
            operations.append(
                ("remove", (uri, predicate, self._triple_value(old_value)))
            )
        if new_value is not None:
            operations.append(("add", (uri, predicate, self._triple_value(new_value))))
        return operations

    def _deletion_operations(self, uri: str) -> list[tuple[str, tuple]]:
        """Return the removals that erase an object and every reference to it."""
        obj = self._deleted.get(uri)
        self.object_cache.pop(uri, None)
        if obj is not None and obj.mRID:
            self.object_cache.pop(obj.mRID, None)

        return [("remove", (uri, None, None)), ("remove", (None, None, uri))]

    # ======================================================
    # Query wrapper
    # ======================================================

    def _query(self, sparql: str, *, kind: str = "other") -> list[dict[str, str]]:
        """Execute a SPARQL query and normalize result bindings into a list of string dicts.

        Parameters
        ----------
        sparql : str
            The query to execute.
        kind : str
            What the query is for, recorded in `repo.stats.by_kind`. Keyword-only
            with a default so existing call sites keep working; see
            :data:`lazycim.stats.QUERY_KINDS`.
        """
        logger.trace("Executing CIM SPARQL query:\n{}", sparql)
        started = perf_counter()
        result = self.db.execute(sparql)

        if isinstance(result, list):
            rows = result
        else:
            bindings = result.get("results", {}).get("bindings", [])
            rows = []

            for row in bindings:
                normalized: dict[str, str] = {}
                for key, value in row.items():
                    if isinstance(value, dict) and "value" in value:
                        normalized[key] = value["value"]
                    else:
                        normalized[key] = str(value)
                rows.append(normalized)

        self.stats.record_query(kind, len(rows), perf_counter() - started)
        return rows

    def _predicates_for(self, namespace: str, property_name: str) -> tuple[str, ...]:
        """Return cached predicate URIs with a CIM local property name."""
        predicates = self._namespace_predicates.get(namespace)
        if predicates is None:
            logger.trace("Discovering CIM predicates for namespace {}", namespace)
            namespace_literal = sparql_literal(namespace)
            rows = self._query(
                f"""
                SELECT DISTINCT ?predicate
                WHERE {{
                    ?subject ?predicate ?object .
                    FILTER(STRSTARTS(STR(?predicate), {namespace_literal}))
                }}
                """,
                kind="catalog",
            )
            grouped: dict[str, list[str]] = {}
            for row in rows:
                predicate = row.get("predicate")
                if predicate is None:
                    continue
                grouped.setdefault(self._cim_property_name(predicate), []).append(
                    predicate
                )
            predicates = {
                name: tuple(sorted(set(uris))) for name, uris in grouped.items()
            }
            self._namespace_predicates[namespace] = predicates
            logger.trace(
                "Cached {} CIM predicate names for namespace {}",
                len(predicates),
                namespace,
            )
        else:
            logger.trace("Reusing CIM predicate catalog for namespace {}", namespace)
        return predicates.get(property_name, ())

    def _collection_predicates_for(
        self, namespace: str, source_class: str, target_class: str | None = None
    ) -> tuple[str, ...]:
        """Return cached collection predicates, optionally targeting a CIM class."""
        collections = self._namespace_collection_predicates.get(namespace)
        if collections is None:
            logger.trace(
                "Building CIM collection predicate catalog for namespace {}", namespace
            )
            self._predicates_for(namespace, "")
            collections = {}
            for predicates in self._namespace_predicates[namespace].values():
                for predicate in predicates:
                    local_name = predicate.removeprefix(namespace)
                    if "." not in local_name:
                        continue
                    owner, _ = local_name.split(".", maxsplit=1)
                    collections.setdefault(owner, []).append(predicate)
            collections = {
                owner: tuple(sorted(set(uris))) for owner, uris in collections.items()
            }
            self._namespace_collection_predicates[namespace] = collections
            logger.trace(
                "Cached {} CIM collection predicate owners for namespace {}",
                len(collections),
                namespace,
            )
        else:
            logger.trace(
                "Reusing CIM collection predicate catalog for namespace {}", namespace
            )
        predicates = collections.get(source_class, ())
        if target_class is None:
            return predicates
        return tuple(
            predicate
            for predicate in predicates
            if predicate.removeprefix(namespace).endswith(f".{target_class}")
        )

    # ======================================================
    # Helpers
    # ======================================================

    @staticmethod
    def _normalize_namespace(namespace: str | None) -> str | None:
        if namespace is None:
            return None
        if namespace.endswith(("#", "/")):
            return namespace
        return f"{namespace}#"

    @staticmethod
    def _cim_property_name(uri: str) -> str:
        """Extract the local property name from a predicate URI."""
        name = uri.split("#")[-1] if "#" in uri else uri.split("/")[-1]
        if "." in name:
            name = name.split(".")[-1]
        return name

    @staticmethod
    def _looks_like_uri(value: Any) -> bool:
        """Check if a value looks like a URI or URN reference (any scheme, not just http/https)."""
        if not isinstance(value, str):
            return False
        if value.startswith("urn:"):
            return True
        return bool(_URI_SCHEME_PATTERN.match(value))

    @staticmethod
    def _coerce_literal(value: Any) -> Any:
        """Coerce RDF string literals to native Python bool, int, or float when possible."""
        if not isinstance(value, str):
            return value

        lower = value.lower()
        if lower == "true":
            return True
        if lower == "false":
            return False

        try:
            if "." in value or "e" in lower:
                return float(value)
            return int(value)
        except (ValueError, TypeError):
            return value

    def _python_type(self, range_uri: str | None) -> type:
        """Map XSD datatype URI to corresponding Python primitive type."""
        if range_uri is None:
            return Any
        return XSD_TYPE_MAP.get(range_uri, Any)

    @staticmethod
    def _infer_python_type(value: Any) -> type:
        """Infer basic Python type from an instance value."""
        if isinstance(value, bool):
            return bool
        if isinstance(value, int):
            return int
        if isinstance(value, float):
            return float
        if isinstance(value, str):
            return str
        if isinstance(value, (LazyObject, LazyList)):
            return Any
        if isinstance(value, list):
            return list
        if isinstance(value, dict):
            return dict
        return Any

    @staticmethod
    def _pluralize(name: str) -> str:
        """Compute canonical English plural for a CIM class name."""
        if name.endswith(("s", "x", "ch", "sh")):
            return f"{name}es"
        if name.endswith("y") and not name.endswith(("ay", "ey", "oy", "uy")):
            return f"{name[:-1]}ies"
        return f"{name}s"

    # ======================================================
    # Lookup by MRID
    # ======================================================

    def _uri_from_mrid(self, mrid: str) -> str | None:
        """Find the subject URI for a given mRID literal.

        When a default namespace is configured the search is restricted to the
        predicates that actually carry an mRID; otherwise every triple in the
        store has to be considered, which is the slowest lookup the library can
        issue. The catalog it reads is already cached, so binding costs nothing.
        """
        value = sparql_literal(mrid)
        predicate_pattern, predicate_variable = self._mrid_predicate_pattern()

        # Plain-literal match first: it is the case an index can serve.
        rows = self._query(
            f"""
            SELECT ?s
            WHERE {{
                {predicate_pattern}
                ?s {predicate_variable} {value} .
            }}
            LIMIT 1
            """,
            kind="lookup",
        )
        if rows:
            return rows[0]["s"]

        # Fall back to a string comparison, which also matches typed literals.
        rows = self._query(
            f"""
            SELECT ?s
            WHERE {{
                {predicate_pattern}
                ?s {predicate_variable} ?val .
                FILTER(STR(?val) = {value})
            }}
            LIMIT 1
            """,
            kind="lookup",
        )
        if rows:
            return rows[0]["s"]

        return None

    def _mrid_predicate_pattern(self) -> tuple[str, str]:
        """Return the `VALUES` block and variable binding the mRID predicates.

        Falls back to an unconstrained `?p` when the namespace is unknown or
        declares no mRID predicate, preserving the behaviour of an
        ontology-less store at the cost of a full scan.
        """
        if self.default_namespace is None:
            return "", "?p"

        predicates = self._predicates_for(self.default_namespace, "mRID")
        if not predicates:
            return "", "?p"

        return values_block("?mrid_predicate", predicates), "?mrid_predicate"

    # ======================================================
    # RDF Type
    # ======================================================

    def _get_rdf_type(self, uri: str) -> str:
        """Get the primary rdf:type URI for a given resource."""
        query = f"""
        SELECT ?type
        WHERE {{
            <{uri}> <{RDF_TYPE}> ?type .
        }}
        """
        rows = self._query(query, kind="instance")
        if not rows:
            query_alt = f"""
            SELECT ?type
            WHERE {{
                <{uri}> a ?type .
            }}
            """
            rows = self._query(query_alt, kind="instance")

        if not rows:
            raise ValueError(f"No rdf:type found for {uri}")

        types = [r["type"] for r in rows if "type" in r]
        # Filter out root OWL/RDFS generic types if a more specific CIM type exists
        meaningful_types = [
            t
            for t in types
            if not t.endswith(("#Thing", "#Resource", "/Thing", "/Resource"))
        ]
        candidates = meaningful_types or types
        return self._most_specific_type(candidates)

    def _most_specific_type(self, candidates: list[str]) -> str:
        """Pick the leaf/most-derived type among candidates sharing an rdfs:subClassOf chain.

        Reasoners (e.g. GraphDB) often materialize rdf:type triples for every
        ancestor class of an instance, and SPARQL row order is not guaranteed,
        so the first candidate cannot be trusted as the leaf type.
        """
        if len(candidates) <= 1:
            return candidates[0]

        chains = {t: set(self._inheritance_chain(t)) for t in candidates}
        for candidate, chain in chains.items():
            if all(other in chain for other in candidates if other != candidate):
                return candidate

        return candidates[0]

    # ======================================================
    # Schema Discovery
    # ======================================================

    def _get_schema(self, rdf_type: str) -> dict[str, type]:
        """Discover property names and types for an RDF type via ontology domain/range."""
        if rdf_type in self.schema_cache:
            logger.trace(
                "Ontology schema cache hit for {rdf_type}: {fields}",
                rdf_type=rdf_type,
                fields=sorted(self.schema_cache[rdf_type]),
            )
            return self.schema_cache[rdf_type]

        schema: dict[str, type] = {"mRID": str}

        try:
            chain = self._inheritance_chain(rdf_type)
            by_class = self._domain_properties(chain)
            # Leaf first, ancestors after, each overwriting: the most distant
            # ancestor wins a colliding local name. Preserved deliberately --
            # it is what makes `name` resolve to IdentifiedObject.name.
            for cls in chain:
                for property_uri, range_uri in by_class.get(cls, []):
                    field_name = self._cim_property_name(property_uri)
                    schema[field_name] = self._python_type(range_uri)
            logger.trace(
                "Ontology schema discovered for {rdf_type}: {fields}",
                rdf_type=rdf_type,
                fields=sorted(schema),
            )
        except (ValueError, KeyError):
            logger.trace(
                "Failed to discover ontology schema for {rdf_type}", rdf_type=rdf_type
            )
            # pass

        self.schema_cache[rdf_type] = schema
        return schema

    def _get_ontology_schema(
        self, class_name: str, namespace: str
    ) -> dict[str, tuple[type, str]]:
        """Discover field -> (type, predicate) strictly from the ontology (no discovered fields)."""
        cache_key = f"{namespace}{class_name}"
        if cache_key in self._ontology_schema_cache:
            return self._ontology_schema_cache[cache_key]

        rdf_type = f"{namespace}{class_name}"
        schema: dict[str, tuple[type, str]] = {
            "mRID": (str, f"{namespace}IdentifiedObject.mRID"),
        }

        chain = self._inheritance_chain(rdf_type)
        by_class = self._domain_properties(chain)
        for cls in chain:
            for property_uri, range_uri in by_class.get(cls, []):
                field_name = self._cim_property_name(property_uri)
                schema[field_name] = (self._python_type(range_uri), property_uri)

        self._ontology_schema_cache[cache_key] = schema
        return schema

    # ======================================================
    # Inheritance Discovery
    # ======================================================

    def _inheritance_chain(self, rdf_type: str) -> list[str]:
        """Discover the full rdfs:subClassOf inheritance hierarchy for an RDF class.

        The result is memoized per class, including every ancestor resolved
        along the way. This is the hottest ontology lookup in the library --
        schema discovery, leaf-type resolution and range matching all walk it --
        and without the cache each walk costs one query per class, every time.

        Returns a fresh list, so a caller mutating it cannot corrupt the cache.
        """
        chain, _complete = self._resolve_inheritance_chain(rdf_type, set())
        return list(chain)

    def _resolve_inheritance_chain(
        self, rdf_type: str, in_progress: set[str]
    ) -> tuple[tuple[str, ...], bool]:
        """Resolve one class's chain, reporting whether it is safe to cache.

        `in_progress` holds the classes whose resolution is still unwinding, so
        a cyclic `rdfs:subClassOf` terminates. Tracking only the current chain
        would not be enough: the recursive call for a parent starts from a
        fresh chain and would not see the child it came from.

        A chain that ran into a cycle is returned but never cached, because it
        is truncated at the point the cycle was cut and is therefore not the
        answer a standalone lookup should get.
        """
        cached = self._chain_cache.get(rdf_type)
        if cached is not None:
            return cached, True

        if rdf_type in in_progress:
            return (), False

        in_progress.add(rdf_type)
        chain = [rdf_type]
        complete = True
        try:
            query = f"""
            SELECT ?parent
            WHERE {{
                 <{rdf_type}> <{RDFS_SUBCLASS_OF}> ?parent .
            }}
            """
            rows = self._query(query, kind="ontology")
            for row in rows:
                parent = row.get("parent")
                if not parent:
                    continue
                ancestors, ancestors_complete = self._resolve_inheritance_chain(
                    parent, in_progress
                )
                chain.extend(ancestors)
                complete = complete and ancestors_complete
        except (ValueError, KeyError):
            pass
        finally:
            in_progress.discard(rdf_type)

        resolved = tuple(dict.fromkeys(chain))
        if complete:
            self._chain_cache[rdf_type] = resolved
        return resolved, complete

    # ======================================================
    # Instance Loading
    # ======================================================

    def _load_instance(self, uri: str) -> dict[str, Any]:
        """Load direct outgoing and incoming CIM links for a resource.

        Retained as the single-resource form of the batch path.
        """
        forward, reverse = self._fetch_instance_rows([uri])
        values, _types = self._group_instance_rows(
            uri, forward.get(uri, []), reverse.get(uri, [])
        )
        return values

    def _fetch_instance_rows(
        self, uris: Sequence[str]
    ) -> tuple[dict[str, list[dict[str, str]]], dict[str, list[dict[str, str]]]]:
        """Fetch the forward and reverse triples of every URI, in chunks.

        Two queries per chunk regardless of how many resources it holds, which
        is what makes loading N objects cost a bounded number of round trips
        instead of 3N.
        """
        forward: dict[str, list[dict[str, str]]] = {uri: [] for uri in uris}
        reverse: dict[str, list[dict[str, str]]] = {uri: [] for uri in uris}

        for start in range(0, len(uris), self.batch_size):
            chunk = uris[start : start + self.batch_size]

            # rdf:type is selected rather than filtered out, so the type no
            # longer needs a query of its own.
            for row in self._query(
                f"""
                SELECT ?s ?p ?o
                WHERE {{
                    {values_block("?s", chunk)}
                    ?s ?p ?o .
                }}
                """,
                kind="instance",
            ):
                subject = row.get("s")
                if subject in forward:
                    forward[subject].append(row)

            try:
                reverse_rows = self._query(
                    f"""
                    SELECT ?target ?s ?p ?type
                    WHERE {{
                        {values_block("?target", chunk)}
                        ?s ?p ?target .
                        OPTIONAL {{ ?s <{RDF_TYPE}> ?type . }}
                    }}
                    """,
                    kind="instance",
                )
            except (ValueError, KeyError):
                # Some backends reject the reverse pattern; forward fields must
                # still load, as they did before batching.
                reverse_rows = []

            for row in reverse_rows:
                target = row.get("target")
                if target in reverse:
                    reverse[target].append(row)

        return forward, reverse

    def _group_instance_rows(
        self,
        uri: str,
        forward_rows: list[dict[str, str]],
        reverse_rows: list[dict[str, str]],
    ) -> tuple[dict[str, Any], list[str]]:
        """Turn one resource's rows into field values plus its rdf:type candidates.

        Pure: no I/O, so the single and batch paths share every decision about
        literal coercion, reference detection and reverse-collection naming.
        """
        result: dict[str, Any] = {}
        references: dict[str, list[str]] = {}
        rdf_types: list[str] = []

        for row in forward_rows:
            p = row.get("p")
            o = row.get("o")
            if not p or o is None:
                continue

            if p == RDF_TYPE:
                rdf_types.append(o)
                continue

            field_name = self._cim_property_name(p)

            if self._looks_like_uri(o):
                references.setdefault(field_name, []).append(o)
            else:
                result[field_name] = self._coerce_literal(o)

        for field_name, values in references.items():
            if len(values) == 1:
                result[field_name] = LazyObject(self, values[0])
            else:
                result[field_name] = LazyList(self, values)

        logger.trace(
            "Loaded {forward_count} forward fields for {uri} (plus {ref_count} linked references)",
            forward_count=len(result),
            uri=uri,
            ref_count=len(references),
        )

        reverse_references: dict[str, list[str]] = {}

        for row in reverse_rows:
            s = row.get("s")
            p = row.get("p")
            t = row.get("type")
            if not s or not p or p == RDF_TYPE:
                continue

            # Derive canonical plural name for reverse collection
            p_name = p.split("#")[-1] if "#" in p else p.split("/")[-1]
            if "." in p_name:
                source_class = p_name.split(".")[0]
            elif t:
                source_class = t.split("#")[-1] if "#" in t else t.split("/")[-1]
            else:
                source_class = p_name

            canonical_plural = self._pluralize(source_class)

            if s not in reverse_references.setdefault(canonical_plural, []):
                reverse_references[canonical_plural].append(s)

        for field_name, uris in reverse_references.items():
            if field_name not in result:
                result[field_name] = LazyList(
                    self, uris, owner_uri=uri, field_name=field_name
                )

        if reverse_references:
            logger.trace(
                "Discovered reverse links for {uri}: {fields}",
                uri=uri,
                fields=sorted(reverse_references),
            )

        return result, rdf_types


def debug_object(obj: Any) -> None:
    """Print an inspection summary of a DynamicCIMObject and its lazy fields."""
    if isinstance(obj, LazyObject):
        state = "LAZY" if obj._cached is None else "LOADED"
        print(f"\n<LazyObject uri={obj._target_uri}> [{state}]")
        debug_object(obj.load())
        return

    if isinstance(obj, LazyList):
        state = (
            f"LOADED ({obj.loaded_count}/{len(obj)})"
            if obj.is_loaded
            else f"LAZY_LIST ({obj.loaded_count}/{len(obj)})"
        )
        print(f"\n{obj} [{state}]")
        for index, element in enumerate(obj):
            print(f"[{index}]")
            debug_object(element)
        return

    print(f"\n{obj.__class__.__name__}")
    fields: dict[str, Any] = {}
    if hasattr(obj, "__dict__"):
        fields.update(obj.__dict__)
    if hasattr(obj, "__pydantic_extra__") and obj.__pydantic_extra__:
        fields.update(obj.__pydantic_extra__)

    ontology_fields = type(obj)._ontology_fields

    def _provenance(field_name: str, *, is_relationship: bool) -> str:
        if not ontology_fields:
            return "UNKNOWN"
        if field_name in ontology_fields:
            return "ONTOLOGY"
        # Relationship fields not declared on this class are Python-side
        # graph-walking conveniences (e.g. reverse links), not ontology gaps.
        return "TRAVERSAL" if is_relationship else "DISCOVERED"

    for k, v in fields.items():
        if k.startswith("_"):
            continue
        if isinstance(v, LazyObject):
            provenance = _provenance(k, is_relationship=True)
            state = "LAZY" if v._cached is None else "LOADED"
            print(f"{k:30} {state:12} {provenance:10} {v}")
        elif isinstance(v, LazyList):
            provenance = _provenance(k, is_relationship=True)
            if v.is_loaded:
                state = f"LOADED ({v.loaded_count}/{len(v)})"
                print(f"{k:30} {state:12} {provenance:10} {v}")
                for index, element in enumerate(v):
                    print(f"    [{index}] {element}")
            else:
                state = f"LAZY_LIST ({v.loaded_count}/{len(v)})"
                print(f"{k:30} {state:12} {provenance:10} {v}")
        else:
            provenance = _provenance(k, is_relationship=False)
            state = "LOADED"
            print(f"{k:30} {state:12} {provenance:10} {v}")
