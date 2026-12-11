"""SPARQL graph repository and dynamic CIM instance loader."""

from __future__ import annotations

import functools
import os
import warnings
from collections.abc import (
    Callable,
    Collection,
    Iterable,
    Iterator,
    Mapping,
    Sequence,
)
from contextlib import contextmanager
from dataclasses import replace
from datetime import UTC, datetime
from itertools import groupby
from operator import itemgetter
from time import monotonic, perf_counter
from types import EllipsisType
from typing import TYPE_CHECKING, Any
from uuid import uuid4

from loguru import logger
from rdflib import URIRef

from lazycim._catalog import PredicateCatalog
from lazycim._names import local_name, property_name
from lazycim._namespaces import NamespaceRegistry, is_iri
from lazycim._ontology import Ontology
from lazycim._rdf import Term, decode, encode, lexical_form, to_term
from lazycim._rows import (
    forward_fields,
    looks_like_uri,
    reverse_collection_predicates,
    reverse_collections,
)
from lazycim.cache import TOMBSTONE, CachePolicy, Clock, _ExpiryTracker
from lazycim.changes import ChangeStatus
from lazycim.constants import (
    CIMS_STEREOTYPE,
    DEFAULT_BATCH_SIZE,
    RDF_TYPE,
    UML_ENUMERATION,
    XSD_TYPE_MAP,
)
from lazycim.debug import debug_object  # noqa: F401  (kept importable from here)
from lazycim.export import (
    DEFAULT_PRECEDENCE,
    ExportReport,
    PendingChangesError,
    ProfileIndex,
    RouteHook,
    export_files,
)
from lazycim.extensions import ExtensionRegistry
from lazycim.graphs import GraphLayout, NamedGraphWarning
from lazycim.history import (
    DEFAULT_GRAPH,
    ChangeSet,
    CommitWriter,
    Quad,
    Revision,
    changeset_from_operations,
    exact_changeset,
    fallback_identity,
    object_changes,
    profile_of,
    quad,
)
from lazycim.history.config import HistoryConfig
from lazycim.history.errors import (
    HistoryLayoutError,
    HistoryNotEnabledError,
    ReadOnlyRepositoryError,
)
from lazycim.history.history import History
from lazycim.history.store import HistoryStore
from lazycim.history.vocab import HEAD as HISTORY_HEAD
from lazycim.lazy import (
    CIMClass,
    CIMField,
    LazyGraphClasses,
    LazyList,
    LazyObject,
    _RepoBoundClasses,
)
from lazycim.models import DynamicCIMObject, DynamicModelFactory
from lazycim.namespaces import NamespaceView
from lazycim.probe import ChangeToken, probe_query
from lazycim.query import CIMQuery
from lazycim.sparql import literal as sparql_literal
from lazycim.sparql import values_block, with_dataset
from lazycim.stats import QueryStats

if TYPE_CHECKING:
    from pathlib import Path

#: Warnings skip every frame under this directory to reach the user's code.
_PACKAGE_DIR = os.path.dirname(__file__)

#: The most IRIs one query that describes a commit's objects binds.
_HISTORY_CHUNK = 1000

#: Why history cannot run without a graph layout.
_NO_LAYOUT = (
    "History needs a graph layout: every quad belongs to a profile. "
    "Pass graphs='discover' or a GraphLayout"
)
_UNDISCOVERABLE = (
    "This store keeps a LazyCIM history, but none of its graphs is named "
    "cgmes:model:<keyword>; pass graphs= to CIMRepository"
)
_UNRECORDED = (
    "This store keeps a LazyCIM history, which a commit without history= "
    "would not record"
)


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
    cache_policy : CachePolicy | None
        How long each loaded field may be served from the cache before it is
        read again. ``None`` reads the default TTL from ``LAZYCIM_CACHE_TTL``
        and, when that is unset, nothing ever expires. See
        :class:`~lazycim.cache.CachePolicy`.
    clock : Callable[[], float]
        Where expiry reads the time, in seconds; :func:`time.monotonic` unless
        a test drives time by hand.
    namespaces : Mapping[str, str] | None
        ``{prefix: namespace IRI}`` for namespaces to know by name, such as
        ``{"cim": CIM, "eu": EU}``. Prefixes are labels: prefer naming them
        here on a store that holds several CIM versions, where the labels a
        store binds depend on load order.
    search_order : Sequence[str] | None
        Prefixes (or namespace IRIs), most preferred first. A short name that
        several namespaces declare means the first of these that has it, else
        the `default_namespace` one; with neither it is an
        :class:`~lazycim.namespaces.AmbiguousNameError` naming the qualified
        spellings. A qualified name such as ``eu:BoundaryPoint`` is never
        ambiguous.
    namespace_mode : {"auto", "explicit"}
        Where namespaces come from. ``"auto"`` (the default) combines
        `namespaces` with those the store's RDFS declares and its backend
        binds, an explicit prefix winning a clash. ``"explicit"`` uses only
        `namespaces` and `default_namespace`, and reads nothing from the store.
    namespace_aliases : {"apply", "off"} | Mapping[str, str]
        Namespaces the data states under another IRI than the ontology's.
        ``"apply"`` (the default) looks for them in the prefixes the store
        binds and treats each pair as one namespace; ``"off"`` does not look.
        ``{data IRI: ontology IRI}`` names them outright, for a store that
        binds no prefixes, such as a SPARQL server.
    graphs : GraphLayout | Mapping[str, str] | "discover" | None
        The named graphs the data and its vocabularies live in, for a store
        that keeps each CGMES profile in a graph of its own. ``None`` (the
        default) reads the store's default graph, as always. A
        :class:`~lazycim.graphs.GraphLayout`, or ``{profile keyword: graph
        IRI}`` for the data graphs, says where they are; ``"discover"`` reads
        the store's graph names once and follows the ``cgmes:model:<keyword>``
        and ``cgmes:schema:<keyword>`` convention.
    on_commit : Iterable[Callable[[Revision], None]]
        Called in order with each commit's
        :class:`~lazycim.history.Revision`, once the store holds it. A hook
        that raises is logged, not raised. With a hook, each commit's
        revision is exact, at the cost of one query.
    read_only : bool
        Refuse every write: setting a field, creating, adding or deleting an
        object, and committing each raise
        :class:`~lazycim.history.ReadOnlyRepositoryError`, and change
        nothing. Reading and refreshing work as always. ``as_of`` views are
        read-only.
    history : bool | HistoryConfig | None
        Keep a linear, valid-time history of every commit in the store,
        written in the same request as the data; ``True`` is
        ``HistoryConfig()``. Off by default. It needs a graph layout and a
        backend with ``apply()`` and ``update()``. See ``repo.history``.

    Raises
    ------
    ValueError
        For `batch_size` below 1, or a namespace or graphs option outside its
        choices, or a layout with a graph inside the history namespace.
    HistoryLayoutError
        With `history`, for a backend without ``apply()`` or ``update()``, or
        no graph layout.
    """

    def __init__(
        self,
        cim_db: Any,
        default_namespace: str | None = None,
        batch_size: int = DEFAULT_BATCH_SIZE,
        *,
        cache_policy: CachePolicy | None = None,
        clock: Clock = monotonic,
        namespaces: Mapping[str, str] | None = None,
        search_order: Sequence[str] | None = None,
        namespace_mode: str = "auto",
        namespace_aliases: str | Mapping[str, str] = "apply",
        graphs: GraphLayout | Mapping[str, str] | str | None = None,
        on_commit: Iterable[Callable[[Revision], None]] = (),
        read_only: bool = False,
        history: bool | HistoryConfig | None = None,
    ) -> None:
        if batch_size < 1:
            raise ValueError(f"batch_size must be at least 1, got {batch_size}")
        self._discover_graphs = graphs == "discover"
        self._layout = None if self._discover_graphs else self._graph_layout(graphs)
        # Without a layout, a store that keeps a history is read through the
        # layout its graph names spell, since its default graph may be the
        # union of every graph, history copies included.
        self._layout_from_history = graphs is None
        # Whether the store keeps a history, asked once (_store_keeps_history).
        self._store_history: bool | None = None
        self._history_config = self._checked_history(history, cim_db, graphs)
        self._history: History | None = None
        # What a view of this store's past (as_of) is made with.
        self._view_settings: dict[str, Any] = {
            "default_namespace": default_namespace,
            "batch_size": batch_size,
            "namespaces": namespaces,
            "search_order": search_order,
            "namespace_mode": namespace_mode,
            "namespace_aliases": namespace_aliases,
        }
        self._reading_graphs = False
        self._profiles: ProfileIndex | None = None
        self._named_graphs_checked = False
        if cache_policy is None:
            cache_policy = CachePolicy.from_env()
        elif not isinstance(cache_policy, CachePolicy):
            raise TypeError(
                f"cache_policy must be a CachePolicy, got {type(cache_policy).__name__}"
            )
        self.db = cim_db
        self.batch_size = batch_size
        self.models = DynamicModelFactory()
        self._ontology = Ontology(
            self._query,
            canonical=lambda iri: self._registry.ontology_form(iri),
            canonical_if_known=lambda iri: self._registry.known_ontology_form(iri),
        )
        self.object_cache: dict[str, DynamicCIMObject] = {}
        self._predicates = PredicateCatalog(
            self._query,
            lambda iri: self._registry.split(iri),
            lambda: self._registry.has_ontology(),
        )
        self.default_namespace = self._normalize_namespace(default_namespace)
        self._registry = NamespaceRegistry(
            self._query,
            cim_db,
            namespaces=namespaces,
            default_namespace=self.default_namespace,
            search_order=search_order,
            mode=namespace_mode,
            aliases=namespace_aliases,
        )
        # Only ever read for its truth, so False and None are the same here.
        self._namespace_warning_emitted = False  # pragma: no mutate
        self._empty_collection_cache: dict[tuple[str, str], str | None] = {}
        self._created: dict[str, DynamicCIMObject] = {}
        self._modified: dict[str, dict[str, tuple[Any, Any]]] = {}
        # (uri, name) -> when it was last edited, to tell which of a predicate's
        # two spellings (short name, IRI) was edited last.
        self._edited_at: dict[tuple[str, str], int] = {}
        self._edit_count = 0
        self._deleted: dict[str, DynamicCIMObject] = {}
        # Range IRI -> whether it is an enumeration, asked once per range.
        self._enumerations: dict[str, bool] = {}
        # The seam a history store plugs into commit(); None sends the runs.
        self._commit_writer: CommitWriter | None = None
        if self._history_config is not None:
            self._commit_writer = self._history_writer
        self._on_commit: tuple[Callable[[Revision], None], ...] = tuple(on_commit)
        self._read_only = read_only
        self.stats = QueryStats()
        self.L = _RepoBoundClasses(self)
        self._extensions = ExtensionRegistry(self)
        self._expiry = _ExpiryTracker(self, cache_policy, clock)

    @property
    def cache_policy(self) -> CachePolicy:
        """How long loaded fields may be served from the cache.

        Assigning a new policy applies at once, to objects already loaded as
        well as to those loaded later.
        """
        return self._expiry.policy

    @cache_policy.setter
    def cache_policy(self, policy: CachePolicy) -> None:
        if not isinstance(policy, CachePolicy):
            raise TypeError(
                f"cache_policy must be a CachePolicy, got {type(policy).__name__}"
            )
        self._expiry.policy = policy

    @property
    def read_only(self) -> bool:
        """Whether this repository refuses every write."""
        return self._read_only

    def _check_writable(self, action: str) -> None:
        """Refuse `action` on a read-only repository, before anything changes.

        Raises
        ------
        ReadOnlyRepositoryError
            When the repository is read-only.
        """
        if self._read_only:
            raise ReadOnlyRepositoryError(action)

    @property
    def namespaces(self) -> NamespaceView:
        """The namespaces this repository knows, as a read-only mapping.

        Reading it runs namespace discovery if nothing has yet: one query on a
        store that declares an ontology.

        Examples
        --------
        >>> from lazycim.demo import load_toy
        >>> "cim" in load_toy().namespaces
        True
        """
        return self._registry.view()

    @property
    def graphs(self) -> GraphLayout | None:
        """The named graphs this repository reads and writes, or None.

        None reads and writes the store's default graph. With
        ``graphs="discover"``, the first look reads the store's graph names,
        once; a store with no graph named by the convention has no layout.
        Made with ``graphs=None``, a repository over a store that keeps a
        LazyCIM history discovers its layout the same way, so that it reads
        the latest version and never the history's copies.

        Raises
        ------
        HistoryLayoutError
            Made with ``graphs=None``, when the store keeps a history but no
            graph is named by the convention.
        """
        if self._discover_graphs and self._layout is None:
            self._layout = self._discovered_layout()
            self._discover_graphs = False
        if self._layout_from_history:
            if self._store_keeps_history():
                layout = self._discovered_layout()
                if layout is None:
                    raise HistoryLayoutError(_UNDISCOVERABLE)
                logger.info(
                    "The store keeps a LazyCIM history; reading its discovered "
                    "layout {}",
                    sorted(layout.model),
                )
                self._layout = layout
            self._layout_from_history = False
        return self._layout

    def _store_keeps_history(self) -> bool:
        """Whether the store has a LazyCIM history head, asked once.

        It looks in the default history namespace: a history kept under
        another ``HistoryConfig.namespace`` is not found.
        """
        if self._store_history is None:
            meta = HistoryConfig().meta_graph()
            try:
                rows = self._query(
                    f"SELECT ?h WHERE {{ GRAPH <{meta}> {{ <{meta}> <{HISTORY_HEAD}> ?h }} }} "
                    "LIMIT 1",
                    kind="history",
                    scope="named",
                )
            except Exception:  # noqa: BLE001
                # A store that cannot be asked about named graphs (rdflib
                # raises a bare Exception for GRAPH on a plain graph) keeps none.
                rows = []
            self._store_history = bool(rows and rows[0].get("h"))
        return self._store_history

    @property
    def history(self) -> History:
        """The history of this repository's store: its revisions and past views.

        Raises
        ------
        HistoryNotEnabledError
            When the repository was made without ``history=``.
        HistoryLayoutError
            With ``graphs="discover"``, when the store has no graph layout.
        """
        if self._history_config is None:
            raise HistoryNotEnabledError()
        return self._history_engine()

    def _view_options(self) -> dict[str, Any]:
        """The constructor options a view of this store's past is made with.

        ``default_namespace``, ``batch_size``, ``namespaces``,
        ``search_order``, ``namespace_mode`` and ``namespace_aliases``, as
        they were given.
        """
        return dict(self._view_settings)

    def _checked_history(
        self, history: bool | HistoryConfig | None, db: Any, graphs: object
    ) -> HistoryConfig | None:
        """The history config ``history=`` gives, once the store can hold it.

        A discovered layout is checked on first use instead, by
        :meth:`_history_engine`.
        """
        if history is None or history is False:
            return None
        config = HistoryConfig() if history is True else history
        missing = [
            f"{name}()"
            for name in ("apply", "update")
            if not callable(getattr(db, name, None))
        ]
        if missing:
            raise HistoryLayoutError(
                "History needs a backend with apply() and update(); "
                f"{type(db).__name__} lacks {', '.join(missing)}"
            )
        if graphs is None:
            raise HistoryLayoutError(_NO_LAYOUT)
        if self._layout is not None:
            self._layout.validate_reserved(config.namespace)
        return config

    def _history_engine(self) -> History:
        """The history, built on first use once the layout is known and checked."""
        if self._history is None:
            config = self._history_config
            assert config is not None  # every caller checked
            layout = self.graphs
            if layout is None:
                raise HistoryLayoutError(_NO_LAYOUT)
            layout.validate_reserved(config.namespace)
            store = HistoryStore(
                config,
                layout,
                query=functools.partial(self._query, kind="history", scope="named"),
                update=self.db.update,
            )
            self._history = History(self, store)
        return self._history

    @staticmethod
    def _graph_layout(graphs: object) -> GraphLayout | None:
        """The layout a ``graphs=`` value gives, other than ``"discover"``."""
        if graphs is None or isinstance(graphs, GraphLayout):
            return graphs
        if isinstance(graphs, Mapping):
            return GraphLayout(model=graphs)
        raise ValueError(
            "graphs must be None, 'discover', a GraphLayout or a mapping of "
            f"profile keyword to graph IRI, got {graphs!r}"
        )

    def _discovered_layout(self) -> GraphLayout | None:
        """The layout the store's graph names spell, read in one query."""
        self._reading_graphs = True
        try:
            rows = self._query(
                "SELECT DISTINCT ?g WHERE { GRAPH ?g { } }", kind="ontology"
            )
        finally:
            self._reading_graphs = False
        try:
            return GraphLayout.from_graph_names(row["g"] for row in rows if "g" in row)
        except ValueError:
            return None

    @property
    def schema_cache(self) -> dict[str, dict[str, type]]:
        """Field types per rdf:type, as discovered so far.

        Dropped by `invalidate_caches(ontology=True)`.
        """
        return self._ontology.schemas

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
            self._ontology.clear()
            self._registry.invalidate()
            self._empty_collection_cache.clear()
            self._predicates.clear()
            self._profiles = None
            self._extensions.clear_cache()
            # TTLs were resolved against the class chains just dropped.
            self._expiry.forget_resolution()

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
            self.stats.cache_hits += 1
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
            # Expired fields are not checked here but when they are read, so
            # holding an object costs nothing until its data is used.
            self.stats.cache_hits += 1
        else:
            self._load([uri])
        return self.object_cache[uri]

    def from_uris(
        self, uris: Iterable[str], *, fresh: bool = False
    ) -> list[DynamicCIMObject]:
        """Fetch many CIM objects at once, in the order requested.

        Costs a bounded number of queries rather than a multiple of the number
        of objects; see :meth:`prefetch`.

        Parameters
        ----------
        uris : Iterable[str]
            The resources to fetch.
        fresh : bool
            Read every one from the store, including those already cached.
        """
        requested = list(uris)
        self.prefetch(requested, fresh=fresh)
        return [self.from_uri(uri) for uri in requested]

    def prefetch(
        self,
        uris: Iterable[str],
        *,
        fresh: bool = False,
        load_only: Collection[str] = (),
    ) -> None:
        """Load every resource in `uris` that is missing or expired, in bounded queries.

        Missing resources are loaded; cached ones whose fields expired under
        the :attr:`cache_policy` are refreshed in place, in the same batch.
        A cached object is never replaced -- a caller may still hold it, with
        pending edits on it -- so the call is idempotent.

        Parameters
        ----------
        uris : Iterable[str]
            The resources to load.
        fresh : bool
            Treat every cached resource as expired, whatever its policy says.
        load_only : Collection[str]
            Resources to load when missing but never to refresh, for a caller
            that reads nothing off them but their mRID, which never expires.
        """
        missing: list[str] = []
        expired: list[DynamicCIMObject] = []
        seen: set[str] = set()
        now = self._expiry.clock()

        for uri in uris:
            if uri in seen or not looks_like_uri(uri):
                continue
            seen.add(uri)
            cached = self.object_cache.get(uri)
            if cached is None:
                missing.append(uri)
            elif uri in load_only:
                continue
            elif fresh:
                # Same exemptions as a refresh(): pending work is not the
                # store's to overwrite.
                if uri not in self._created and uri not in self._deleted:
                    expired.append(cached)
            elif self._expiry.is_stale(cached, now):
                expired.append(cached)

        if not missing and not expired:
            return

        logger.trace(
            "Prefetching {missing} CIM resources and refreshing {expired}",
            missing=len(missing),
            expired=len(expired),
        )
        self.stats.objects_expired += len(expired)
        self._load_batch(missing, expired)

    # ======================================================
    # Refreshing
    # ======================================================

    def refresh_all(self) -> None:
        """Reload every loaded object from the store, in place, in one batch.

        The answer to another repository having committed: whatever this one
        holds is read again, and anything still referencing those objects sees
        the new values. Pending edits, created and deleted objects are treated
        as in :meth:`refresh`.

        The ontology catalogs are not touched, so a schema edited elsewhere
        still needs ``invalidate_caches(ontology=True)``.
        """
        self._refresh_objects(self.object_cache.values())

    def refresh(self, *targets: Any) -> None:
        """Reload objects from the store and update them in place, in one batch.

        Whatever holds these objects sees the new values: they keep their
        identity. Fields with pending, uncommitted edits keep the edit, which
        is rebased onto the value the store now holds. Objects pending
        creation or deletion are skipped. An object the store no longer holds
        is evicted from the cache, and reading its fields raises
        :class:`~lazycim.cache.ObjectDeletedError`; this method itself does
        not raise for it.

        Parameters
        ----------
        *targets : DynamicCIMObject | LazyObject | LazyList | Iterable
            Objects, or proxies whose resolved objects should be refreshed.
            A proxy that never loaded has nothing stale and costs nothing.
        """
        objects: list[DynamicCIMObject] = []

        def collect(target: Any) -> None:
            if isinstance(target, DynamicCIMObject):
                objects.append(target)
            elif isinstance(target, LazyObject):
                if target._cached is not None:
                    objects.append(target._cached)
            elif isinstance(target, LazyList):
                objects.extend(item for item in target._cached if item is not None)
            elif isinstance(target, Iterable) and not isinstance(target, str):
                for item in target:
                    collect(item)
            else:
                raise TypeError(f"Cannot refresh {target!r}")

        for target in targets:
            collect(target)
        self._refresh_objects(objects)

    def expire(self, *targets: Any, profile: str | None = None) -> None:
        """Treat fields as expired now, so their next read refetches.

        Useful when something outside the store says data changed, such as a
        message that a new SV snapshot was written. Nothing is queried here.

        Parameters
        ----------
        *targets : DynamicCIMObject | CIMClass | CIMField
            An object; ``L.Class``, every loaded instance of it or of its
            subclasses; or ``L.Class.field``, that field on those. With no
            target, every loaded object.
        profile : str | None
            Only the fields the profile declares, by keyword (``"SV"``) or IRI.

        Raises
        ------
        TypeError
            For a target that is none of the above.
        """
        loaded = list({id(obj): obj for obj in self.object_cache.values()}.values())
        selected: list[tuple[DynamicCIMObject, set[str] | None]] = []

        if not targets:
            selected = [(obj, None) for obj in loaded]
        for target in targets:
            if isinstance(target, DynamicCIMObject):
                selected.append((target, None))
            elif isinstance(target, CIMClass):
                selected.extend(
                    (obj, None)
                    for obj in loaded
                    if target.class_name in self._expiry.class_names(obj)
                )
            elif isinstance(target, CIMField):
                selected.extend(
                    (obj, {target.field_name})
                    for obj in loaded
                    if target.class_name in self._expiry.class_names(obj)
                )
            else:
                raise TypeError(
                    f"expire() takes objects, L.Class or L.Class.field, not {target!r}"
                )

        self._expiry.expire(selected, profile=profile)

    def _refresh_objects(self, objects: Iterable[DynamicCIMObject]) -> None:
        """Refetch `objects` in one batch, skipping pending work and repeats."""
        targets: list[DynamicCIMObject] = []
        seen: set[int] = set()
        for obj in objects:
            uri = obj._uri
            if (
                uri is None
                or id(obj) in seen
                or uri in self._created
                or uri in self._deleted
            ):
                continue
            seen.add(id(obj))
            targets.append(obj)

        if targets:
            self._load_batch([], targets)

    def _load_batch(self, missing: list[str], expired: list[DynamicCIMObject]) -> None:
        """Load `missing` and refresh `expired` with one fetch.

        Everything fetched together shares one fetch group, so a later read
        of an expired field can refresh the group's other members with it.
        """
        refreshing = [obj._uri for obj in expired]
        uris = missing + refreshing
        group = tuple(uris)

        self._expiry.refreshing.update(refreshing)
        try:
            forward, reverse = self._fetch_instance_rows(
                uris, kind="instance" if missing else "refresh"
            )

            for uri in missing:
                if uri in self.object_cache:
                    continue
                field_predicates: dict[str, set[str]] = {}
                reverse_fields: set[str] = set()
                values, rdf_types, terms, by_predicate = self._group_instance_rows(
                    uri,
                    forward.get(uri, []),
                    reverse.get(uri, []),
                    field_predicates=field_predicates,
                    reverse_fields=reverse_fields,
                )
                self._materialize(
                    uri,
                    values,
                    rdf_types,
                    terms=terms,
                    by_predicate=by_predicate,
                    field_predicates=field_predicates,
                    reverse_fields=reverse_fields,
                    group=group,
                )

            for obj in expired:
                uri = obj._uri
                self._apply_refresh(
                    obj, forward.get(uri, []), reverse.get(uri, []), group
                )
        finally:
            self._expiry.refreshing.difference_update(refreshing)

    def _apply_refresh(
        self,
        obj: DynamicCIMObject,
        forward_rows: list[dict[str, str]],
        reverse_rows: list[dict[str, str]],
        group: tuple[str, ...],
    ) -> None:
        """Update `obj` in place from freshly fetched rows, or evict it."""
        uri = obj._uri
        # A typed object with no statements left was deleted by someone else.
        # One that never had a type is left alone: it was loaded from nothing
        # in the first place, and "still nothing" is not a deletion.
        if not forward_rows and obj._rdf_type is not None:
            self._evict_deleted(obj)
            return

        field_predicates: dict[str, set[str]] = {}
        reverse_fields: set[str] = set()
        values, rdf_types, terms, by_predicate = self._group_instance_rows(
            uri,
            forward_rows,
            reverse_rows,
            field_predicates=field_predicates,
            reverse_fields=reverse_fields,
        )
        fresh = self._build_instance(uri, values, rdf_types, terms, by_predicate)
        self._transplant(obj, fresh)
        self._expiry.stamp(
            obj,
            group=group,
            field_predicates=field_predicates,
            reverse_fields=reverse_fields,
        )
        self.stats.objects_refreshed += 1

    def _transplant(self, obj: DynamicCIMObject, fresh: DynamicCIMObject) -> None:
        """Copy `fresh`'s values into `obj`, keeping pending edits and proxies.

        Written straight into the object's storage, so nothing is recorded as
        a change and no ontology check runs: this is the store's state, not
        the user's.
        """
        uri = obj._uri
        pending = self._modified.get(uri, {})
        old_mrid = obj.__dict__.get("mRID")
        old_values = obj._field_values()

        # The model may have widened to fit new fields; become that class so
        # its field list matches what the object now holds. Every dynamic
        # model shares DynamicCIMObject's layout, so the swap is safe.
        if type(fresh) is not type(obj):
            if type(fresh).__name__ != type(obj).__name__:
                logger.warning(
                    "{uri} changed type in the store: {old} -> {new}",
                    uri=uri,
                    old=type(obj).__name__,
                    new=type(fresh).__name__,
                )
            object.__setattr__(obj, "__class__", type(fresh))
        obj._rdf_type = fresh._rdf_type
        # What the store holds now, so an edit removes the term it really holds.
        obj._terms = fresh._terms
        # Each predicate's value as the store holds it now, but a pending edit
        # of that predicate, or of its short name, keeps what the user set.
        by_predicate = dict(fresh._values_by_predicate)
        for predicate, value in obj._values_by_predicate.items():
            if predicate in pending or property_name(predicate) in pending:
                by_predicate[predicate] = value
        obj._values_by_predicate = by_predicate

        fresh_fields = dict(fresh.__dict__)
        fresh_extra = dict(fresh.__pydantic_extra__ or {})

        for name, value in fresh_fields.items():
            if name not in pending:
                obj.__dict__[name] = self._keep_proxy(old_values.get(name), value)
        extra = {
            name: (
                old_values.get(name)
                if name in pending
                else self._keep_proxy(old_values.get(name), value)
            )
            for name, value in fresh_extra.items()
        }
        for name in pending:
            if name not in fresh_fields and name not in extra and name in old_values:
                extra[name] = old_values[name]
        object.__setattr__(obj, "__pydantic_extra__", extra)
        object.__setattr__(
            obj,
            "__pydantic_fields_set__",
            set(fresh.__pydantic_fields_set__) | set(pending),
        )

        # A pending edit now changes what the store holds *now*: rebase its
        # recorded old value, so rollback restores it and commit replaces it.
        for name in list(pending):
            _recorded, new_value = pending[name]
            store_value = fresh_fields.get(name, fresh_extra.get(name))
            if store_value == new_value:
                del pending[name]
            else:
                pending[name] = (store_value, new_value)
        if uri in self._modified and not self._modified[uri]:
            del self._modified[uri]

        new_mrid = obj.__dict__.get("mRID")
        if old_mrid != new_mrid and old_mrid and self.object_cache.get(old_mrid) is obj:
            del self.object_cache[old_mrid]
        # An object dropped by invalidate_caches() but still held comes back.
        cached = self.object_cache.setdefault(uri, obj)
        if cached is obj and new_mrid:
            self.object_cache[new_mrid] = obj

    @staticmethod
    def _keep_proxy(old: Any, new: Any) -> Any:
        """Keep an unchanged proxy, so what it already resolved stays resolved."""
        if isinstance(new, LazyObject) and isinstance(old, LazyObject):
            return old if old._target_uri == new._target_uri else new
        if isinstance(new, LazyList) and isinstance(old, LazyList):
            if old._uris == new._uris:
                return old
            # A new list, never the old one mutated: a caller may be iterating
            # it. Members already resolved carry over by URI.
            resolved = {
                uri: item
                for uri, item in zip(old._uris, old._cached, strict=True)
                if item is not None
            }
            new._cached = [resolved.get(uri) for uri in new._uris]
        return new

    def _evict_deleted(self, obj: DynamicCIMObject) -> None:
        """Forget an object the store no longer holds; its reads now raise."""
        uri = obj._uri
        if obj._ttl_fields is not TOMBSTONE:
            self.stats.objects_evicted += 1
        if self.object_cache.get(uri) is obj:
            del self.object_cache[uri]
        mrid = obj.__dict__.get("mRID")
        if mrid and self.object_cache.get(mrid) is obj:
            del self.object_cache[mrid]
        obj._ttl_fields = TOMBSTONE

    def _load(self, uris: Sequence[str]) -> None:
        """Fetch and materialize every resource in `uris`, none of them cached."""
        self._load_batch(list(uris), [])

    def _materialize(
        self,
        uri: str,
        values: dict[str, Any],
        rdf_types: list[str],
        *,
        terms: dict[str, tuple[Term, ...]] | None = None,
        by_predicate: dict[str, Any] | None = None,
        field_predicates: dict[str, set[str]] | None = None,
        reverse_fields: set[str] | None = None,
        group: tuple[str, ...] | None = None,
    ) -> None:
        """Build, validate and cache the object for one resource's field values."""
        obj = self._build_instance(uri, values, rdf_types, terms, by_predicate)
        self._cache(obj)
        self._expiry.stamp(
            obj,
            group=group,
            field_predicates=field_predicates,
            reverse_fields=reverse_fields or (),
        )

    def _build_instance(
        self,
        uri: str,
        values: dict[str, Any],
        rdf_types: list[str],
        terms: dict[str, tuple[Term, ...]] | None = None,
        by_predicate: dict[str, Any] | None = None,
    ) -> DynamicCIMObject:
        """Build and validate the object for one resource's field values, uncached.

        ``terms`` are the RDF terms the store holds for it, by predicate: what
        an edit has to remove, which the coerced field values cannot say.
        ``by_predicate`` is what each predicate holds, by predicate IRI.
        ``by_predicate`` is what each predicate holds, as a field value reads.
        """
        rdf_type = self._ontology.resolve_rdf_type(rdf_types)
        class_name = local_name(rdf_type) if rdf_type else "DynamicCIMObject"

        # Copied, because the fields discovered below belong to this object,
        # not to its class.
        schema = dict(self._ontology.schema(rdf_type)) if rdf_type else {}
        # Ontology fields are never retyped once known; discovered ones may
        # still widen from int to float.
        ontology_field_names = frozenset(schema)
        if ontology_field_names - {"mRID"}:
            self._warn_if_no_namespace(class_name)
        self._keep_strings(values, terms or {})
        for field_name, value in values.items():
            if field_name not in schema:
                schema[field_name] = self._infer_python_type(value)

        model_cls = self.models.get_or_create(
            class_name,
            schema,
            ontology_field_names=ontology_field_names,
            class_iri=rdf_type,
        )
        # The fields are the class's own, in its own namespace: a Network Code
        # object is not described by the default one.
        # Without a default namespace an ontology that says nothing leaves the
        # model unrestricted: a store without RDFS is still editable.
        if (
            rdf_type
            and self._can_stamp()
            and (self.default_namespace or ontology_field_names - {"mRID"})
        ):
            self.models.stamp_ontology_fields(
                class_name,
                ontology_field_names,
                class_iri=rdf_type,
                field_predicates=self._field_predicates_of(rdf_type),
            )

        obj = model_cls.model_validate(values)
        obj._repo = self
        obj._uri = uri
        obj._rdf_type = rdf_type
        obj._terms = dict(terms or {})
        obj._values_by_predicate = dict(by_predicate or {})
        logger.trace("Materialized {} as {}", uri, class_name)
        return obj

    def _keep_strings(
        self, values: dict[str, Any], terms: dict[str, tuple[Term, ...]]
    ) -> None:
        """Undo, in `values`, the reading of a string as a number.

        A plain literal carries no datatype, so reading it takes a guess from
        its look: ``"007"`` is a number. Where the ontology says the field's
        range is ``xsd:string`` the guess is wrong, and the stored text is the
        value. The range is the one read with the class's own ontology, so this
        costs no query.
        """
        for predicate, stored in terms.items():
            if XSD_TYPE_MAP.get(self._ontology.declared_range(predicate)) is not str:
                continue
            name = property_name(predicate)
            guessed = values.get(name)
            if not isinstance(guessed, (bool, int, float)):
                continue
            for term in stored:
                if (
                    not term.is_reference
                    and term.datatype is None
                    and not term.lang
                    and type(guessed) is type(decode(term))
                    and decode(term) == guessed
                ):
                    values[name] = term.value
                    break

    def _class_iri_for(self, reference: str | None) -> str | None:
        """The IRI of the class a reference names, or None when there is none.

        A full IRI and a qualified ``eu:BoundaryPoint`` name their class. A
        local name is settled by the namespace registry among the namespaces
        that declare a class of that name, with the default namespace as the
        pick when it is one of them (and, as before namespaces were tracked,
        when none of them is).

        Raises
        ------
        KeyError
            For a qualified name with a prefix no namespace has.
        AmbiguousNameError
            When several namespaces declare it and neither the search order
            nor the default namespace has one.
        """
        if not reference:
            return None
        qualified = self._registry.expand(reference)
        if qualified is not None:
            return qualified
        legacy = (
            f"{self.default_namespace}{reference}" if self.default_namespace else None
        )
        candidates = self._registry.classes_named(reference)
        if not candidates:
            return legacy
        return self._registry.choose(reference, candidates, legacy_pick=legacy)

    def _field_predicates_of(self, class_iri: str) -> dict[str, tuple[str, ...]]:
        """The predicates each field of a class can mean; empty if it is unknown."""
        try:
            return self._ontology.field_predicates_for(class_iri)
        except (ValueError, KeyError):
            return {}

    def _field_predicate(
        self, class_iri: str | None, name: str, held: Sequence[str] = ()
    ) -> str | None:
        """The predicate the short name `name` means on a class.

        A name that only one predicate can mean is that predicate; a field of
        another namespace than its class's needs no prefix. A choice arises only
        on a real conflict: several predicates of that name, in different
        namespaces, all applicable to the class. `held` are the predicates the
        object already states for it; one of them is the value being read or
        replaced, so it is kept (an alias of a declared predicate counts). Only
        when the object holds none, or several that conflict, does the rule of
        ``NamespaceRegistry.choose`` decide: the first of the search order, else
        the default namespace's, else it is an error.

        Returns
        -------
        str | None
            The predicate, or None when no predicate is known for the name.
        """
        candidates = (
            self._field_predicates_of(class_iri).get(name, ()) if class_iri else ()
        )
        legacy = candidates[-1] if candidates else None
        pool = self._held_for(candidates, tuple(dict.fromkeys(held)))
        if len(pool) == 1:
            return pool[0]
        if not pool:
            pool = candidates
        if not pool:
            return None
        if candidates and len({self._registry.split(p)[0] for p in pool}) > 1:
            return self._registry.choose(
                name, pool, legacy_pick=legacy if legacy in pool else None
            )
        if legacy in pool:
            return legacy
        # Predicates of no known class: the default namespace's, else the last.
        in_default = [
            p
            for p in pool
            if self.default_namespace and p.startswith(self.default_namespace)
        ]
        return in_default[-1] if in_default else max(pool)

    def _held_for(
        self, candidates: Sequence[str], held: tuple[str, ...]
    ) -> tuple[str, ...]:
        """The held predicates that stand for a field: declared ones, or aliases of them.

        With no declared predicate every held one stands for the field, as the
        data is all there is to go by.
        """
        if not held or not candidates:
            return held
        direct = tuple(p for p in held if p in candidates)
        if direct or not held:
            return direct
        equivalents = {e for c in candidates for e in self._registry.equivalents(c)}
        return tuple(p for p in held if p in equivalents)

    def _settle_shared_names(
        self, values: dict[str, Any], by_predicate: dict[str, Any], rdf_types: list[str]
    ) -> None:
        """Make a short name that two predicates state read one of them, by policy.

        Reading a resource folds each predicate into the field of its local
        name, and the last one stated used to win, so which did depended on row
        order. The value is now the one :meth:`_field_predicate` picks: the
        policy's choice between namespaces, else the ancestor's (what the name
        has always meant). Links of one namespace are the exception: they stay
        one collection of every link stated.
        """
        grouped: dict[str, list[str]] = {}
        for predicate in by_predicate:
            grouped.setdefault(property_name(predicate), []).append(predicate)
        for name, predicates in grouped.items():
            if len(predicates) < 2:
                continue
            across = len({self._registry.split(p)[0] for p in predicates}) > 1
            if not across and any(
                isinstance(by_predicate[p], (LazyObject, LazyList)) for p in predicates
            ):
                continue
            class_iri = (
                self._ontology.resolve_rdf_type(rdf_types) if rdf_types else None
            )
            picked = self._field_predicate(class_iri, name, predicates)
            if picked in by_predicate:
                values[name] = by_predicate[picked]

    def _can_stamp(self) -> bool:
        """Whether an object of a known type is stamped with its ontology fields.

        Always, unless the repository knows no namespace at all: no default and
        none named, in a mode that will not discover any.
        """
        return bool(self.default_namespace) or not self._registry.is_empty()

    def _warn_if_no_namespace(self, class_name: str) -> None:
        """Warn, once, that the ontology was found but cannot be stamped.

        Without a namespace there is nothing to stamp `_ontology_fields` with,
        and debug_object()'s UNKNOWN provenance would be a silent surprise.
        """
        if self._can_stamp() or self._namespace_warning_emitted:
            return
        self._namespace_warning_emitted = True
        warnings.warn(
            f"Ontology definitions were found for {class_name!r} but this "
            "CIMRepository has no default_namespace set; debug_object() "
            "provenance and strict field validation will be unavailable. "
            "Pass default_namespace=<namespace> to CIMRepository to enable them.",
            # A UserWarning, the default category. Objects are built at varying
            # depths inside the library, so skip all of it rather than count
            # frames to the caller.
            skip_file_prefixes=(_PACKAGE_DIR,),
        )

    def _cache(self, obj: DynamicCIMObject) -> None:
        """Make `obj` reachable by its URI and, when it has one, its mRID."""
        self.object_cache[obj.uri] = obj
        if obj.mRID:
            self.object_cache[obj.mRID] = obj

    def _uncache(self, obj: DynamicCIMObject) -> None:
        """Forget `obj` under both of the keys `_cache` may have used.

        The mRID is read without a freshness check: an object the store has
        dropped must still leave the cache, after a commit deleted it too.
        """
        self.object_cache.pop(obj.uri, None)
        mrid = obj.__dict__.get("mRID")
        if mrid:
            self.object_cache.pop(mrid, None)

    def extend(
        self,
        cim_class: CIMClass,
        *,
        accepts_filters: bool = False,
        **methods: Callable[..., Any],
    ) -> None:
        """Attach user functions as terminal methods on collections of a CIM class.

        Each function becomes callable on every lazy collection whose elements
        are `cim_class` or a subclass of it, whatever path leads there -- a
        `LazyList` such as ``analog.AnalogValues`` or a query such as
        ``repo.query(L.Analogs).AnalogValues``. It is called as
        ``fn(ctx, *args, **kwargs)`` with a
        :class:`~lazycim.extensions.CollectionContext`, and whatever it returns
        is handed back unchanged. This is how data kept outside the graph, such
        as a historian's readings, is reached without LazyCIM knowing about it.

        Registering a name again replaces it.

        Parameters
        ----------
        cim_class : CIMClass
            The element class, as a token from `L` (e.g. ``L.AnalogValues``).
        accepts_filters : bool
            Whether the functions handle filters placed on the collection
            itself (``ctx.filters``). When False, calling one on a filtered
            collection raises rather than silently dropping the filter.
        **methods : Callable[..., Any]
            Method name to function.

        Raises
        ------
        ValueError
            If a name is private or is already a collection method, such as
            ``all`` or ``where``.
        TypeError
            If a method is not callable.

        Examples
        --------
        >>> from lazycim import L
        >>> from lazycim.demo import load_toy
        >>> repo = load_toy()
        >>> repo.extend(L.AnalogValues, historic=lambda ctx, start, end: [])
        """
        self._extensions.register(cim_class, methods, accepts_filters=accepts_filters)

    def query(
        self,
        cim_class: CIMClass | str,
        namespace: str | None = None,
        *,
        polymorphic: bool = True,
    ) -> CIMQuery:
        """Create a lazy query rooted in all instances of a CIM class.

        The class is a token from ``L`` (``L.ACLineSegments``, or
        ``L.eu.BoundaryPoints`` for one in a namespace), or a name that states
        its namespace: ``"eu:BoundaryPoint"`` or a full IRI. A bare string such
        as ``"ACLineSegment"`` is not accepted. `namespace` is a prefix or an
        IRI; naming a different one than the class's own is a ``ValueError``.

        A class stands for its subclasses too: ``L.ConductingEquipments`` is
        every conducting equipment, whatever concrete class the data types it
        with, and the same goes for the collections the query steps through.
        ``polymorphic=False`` matches only the exact ``rdf:type`` the data
        states.
        """
        if isinstance(cim_class, str):
            cim_class = self._class_token(cim_class)
        if not isinstance(cim_class, CIMClass):
            raise TypeError("query() expects a CIM class token from L.")
        chained = self._chained_namespace(cim_class.namespace, namespace)
        explicit = self._query_namespace(chained)
        return CIMQuery(
            self,
            root_class=cim_class.class_name,
            root_namespace=explicit or self.default_namespace,
            # Only with a default namespace to start from: without one the
            # class is matched in any namespace, as before.
            _root_inferred=not explicit and self.default_namespace is not None,
            polymorphic=polymorphic,
        )

    def _class_token(self, text: str) -> CIMClass:
        """The token for a class written with its namespace (``eu:X``, or an IRI).

        Raises
        ------
        TypeError
            For a bare name, which names no namespace.
        KeyError
            For a prefix no namespace has.
        """
        iri = self._registry.expand(text)
        if iri is None:
            raise TypeError("query() expects a CIM class token from L.")
        namespace, local = self._registry.split(iri)
        return CIMClass(requested_name=local, class_name=local, namespace=namespace)

    def _chained_namespace(
        self, prefix: str | None, namespace: str | None
    ) -> str | None:
        """The namespace a class token or ``namespace=`` names, the two agreeing.

        `prefix` is the one a token carries (``L.eu.X``): a registered prefix or
        an IRI. Without it, `namespace` is returned as it was written.

        Raises
        ------
        ValueError
            When both are given and name different namespaces.
        KeyError
            For a prefix no namespace has.
        """
        if prefix is None:
            return namespace
        chained = self._registry.namespace_for(
            prefix
        ) or self._registry.prefix_namespace(prefix)
        if namespace:
            given = self._registry.namespace_for(
                namespace
            ) or self._normalize_namespace(namespace)
            if given != chained:
                raise ValueError(
                    f"The class is in {chained} but namespace={namespace!r} names "
                    f"{given}; give one or the other."
                )
        return chained

    def _query_namespace(self, namespace: str | None) -> str | None:
        """A namespace given as a prefix or an IRI, as an IRI; None stays None."""
        if namespace is None:
            return None
        return self._registry.namespace_for(namespace) or self._normalize_namespace(
            namespace
        )

    # ======================================================
    # Change detection
    # ======================================================

    def change_token(self, scope: CIMClass | None = None) -> ChangeToken:
        """Fingerprint the store, to later learn whether it changed.

        There is no change feed, so this runs one aggregate query over the
        triples and costs a scan of them: cheap beside reloading every object,
        not free on a very large store. Limit it with `scope` when only one
        class matters.

        The fingerprint is a heuristic. A difference proves the data changed; no
        difference means it almost certainly did not, but an edit that leaves
        the triple count, the total length and numeric sum of the values, and
        their digests' checksum all unchanged would go unseen.

        Parameters
        ----------
        scope : CIMClass | None
            Cover only the instances of this class, as ``repo.query`` would
            match them. ``None`` covers every triple.

        Returns
        -------
        ChangeToken
            Opaque; compare it with :meth:`changed_since`.
        """
        if scope is None:
            return self._probe(None)
        if not isinstance(scope, CIMClass):
            raise TypeError("change_token() expects a CIM class token from L.")
        namespace = self.default_namespace
        return self._probe((scope.class_name, namespace or ""))

    def changed_since(self, token: ChangeToken) -> bool:
        """Whether the store differs from when `token` was taken.

        Probes the same scope the token covers. Loads and refreshes nothing, so
        what to do about a change, such as :meth:`refresh_all`, is up to the
        caller.

        Parameters
        ----------
        token : ChangeToken
            From :meth:`change_token`.
        """
        return self._probe_since(token, "changed_since") != token

    def refresh_if_changed(self, token: ChangeToken) -> ChangeToken:
        """Reload every loaded object, but only if the store changed since `token`.

        The polling form of :meth:`refresh_all`: one probe when nothing changed,
        the probe plus one reload batch when something did. Keep the returned
        token and pass it to the next call::

            token = repo.change_token()
            while True:
                token = repo.refresh_if_changed(token)

        The token returned is the one probed *before* reloading, so a write
        landing during the reload is noticed by the next call rather than lost.

        Parameters
        ----------
        token : ChangeToken
            From :meth:`change_token`, or a previous call to this method. A
            scoped token only decides *whether* to reload; everything loaded
            is reloaded, as with :meth:`refresh_all`.

        Returns
        -------
        ChangeToken
            `token` itself when nothing changed, else the new fingerprint.
        """
        current = self._probe_since(token, "refresh_if_changed")
        if current == token:
            return token
        self.refresh_all()
        return current

    def _probe_since(self, token: ChangeToken, caller: str) -> ChangeToken:
        """Probe the scope `token` covers, after checking it is a token."""
        if not isinstance(token, ChangeToken):
            raise TypeError(f"{caller}() expects a ChangeToken, got {token!r}")
        return self._probe(token.scope)

    def _probe(self, scope: tuple[str, str] | None) -> ChangeToken:
        """Run the fingerprint query for `scope` and wrap its one row."""
        if scope is None:
            sparql = probe_query()
        else:
            class_name, namespace = scope
            plan = CIMQuery(
                self, root_class=class_name, root_namespace=namespace or None
            )._compile_plan()
            sparql = probe_query(plan.patterns, plan.result_variable)
        # An aggregate without GROUP BY always yields exactly one row.
        (row,) = self._query(sparql, kind="probe")
        return ChangeToken.from_row(scope, row)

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
        self._check_writable("add")
        uri = obj.uri
        if uri is None:
            raise ValueError("Cannot track an object without a URI.")
        obj._repo = self
        self._created[uri] = obj
        self._cache(obj)
        return obj

    def delete(self, obj: DynamicCIMObject) -> None:
        """Mark an object for deletion; takes effect on the next `commit()`."""
        self._check_writable("delete")
        uri = obj.uri
        if uri is None:
            raise ValueError("Cannot delete an object without a URI.")
        self._deleted[uri] = obj

    def commit(self, *, valid_time: datetime | None = None) -> Revision | None:
        """Persist all pending created, modified, and deleted changes to the backend.

        Operations are collected in order and then coalesced into contiguous
        runs of additions and removals, so a commit costs a handful of backend
        calls instead of one per triple.

        The order is preserved rather than grouped by kind: a removal can match
        a triple added earlier in the same commit, so running every addition
        first would change what a commit means.

        Parameters
        ----------
        valid_time : datetime | None
            When the change is valid, timezone-aware; now when ``None``.

        Returns
        -------
        Revision | None
            What the commit did, per object and per triple; ``None`` when it
            changed nothing. Without hooks it is built from the edits alone,
            at no cost; a deletion then lists only what the repository read.

        Raises
        ------
        ValueError
            For a naive `valid_time`, before anything is sent.
        ReadOnlyRepositoryError
            On a read-only repository.
        HistoryNotEnabledError
            Made without ``history=``, when the store keeps a LazyCIM history
            that the commit would not record; nothing is sent and the edits
            stay pending. Whether it keeps one is asked once per repository.
        """
        self._check_writable("commit")
        committed_at = datetime.now(UTC)
        if valid_time is not None and valid_time.utcoffset() is None:
            raise ValueError("valid_time must be timezone-aware")
        valid_time = committed_at if valid_time is None else valid_time.astimezone(UTC)

        operations = self._pending_operations()
        if operations and self._history_config is None and self._store_keeps_history():
            raise HistoryNotEnabledError(_UNRECORDED)
        layout = self.graphs
        if layout is None and operations:
            self._warn_if_named_graphs()
        placed = operations if layout is None else self._placed(operations, layout)
        runs = [
            (kind, [operation for _kind, operation in run])
            for kind, run in groupby(placed, key=itemgetter(0))
        ]

        writer = self._commit_writer or self._write_runs
        if writer == self._history_writer:
            # Read the head before netting: the guard must protect the head the
            # change set is computed on, or a rival commit landing in between
            # would pass it.
            head = self._history_engine()._store.read_head()
            writer = functools.partial(
                self._history_writer, expected_head=head.id if head else None
            )

        exact = self._needs_exact_changes()
        if exact:
            changeset = self._net_changeset(placed, layout)
        else:
            changeset = changeset_from_operations(
                self._as_quads(placed, layout),
                layout,
                self._known_quads(self._deleted.values(), layout),
            )
        if changeset.is_empty():
            if not exact:
                # A wildcard deletion of an object never read can still matter.
                self._apply_runs(runs, quads=layout is not None)
            self._finish_commit(operations)
            return None

        draft = Revision(
            id=f"urn:uuid:{uuid4()}",
            seq=-1,
            previous=None,
            valid_time=valid_time,
            committed_at=committed_at,
            source="commit",
            changes=object_changes(
                changeset,
                lambda iris: self._describe(iris, changeset, query=exact),
                range_of=self._ontology.declared_range,
                is_enumeration=(
                    self._is_enumeration if exact else self._known_enumeration
                ),
            ),
            changeset=changeset,
        )
        revision = writer(runs, changeset, draft)
        self._finish_commit(operations)
        self._run_hooks(revision)
        return revision

    def _run_hooks(self, revision: Revision) -> None:
        """Hand a committed revision to each hook; a failing hook is only logged."""
        for hook in self._on_commit:
            try:
                hook(revision)
            except Exception:  # noqa: BLE001
                # The commit already happened: a hook must never undo or hide it.
                logger.exception("on_commit hook {!r} failed", hook)

    def _needs_exact_changes(self) -> bool:
        """Whether a commit must net its changes against the store."""
        return bool(self._on_commit) or self._commit_writer is not None

    def _write_runs(
        self,
        runs: list[tuple[str, list[tuple]]],
        changeset: ChangeSet,
        draft: Revision,
    ) -> Revision:
        """The commit writer without history: send the runs, keep the draft."""
        self._apply_runs(runs, quads=self.graphs is not None)
        return draft

    def _history_writer(
        self,
        runs: list[tuple[str, list[tuple]]],
        changeset: ChangeSet,
        draft: Revision,
        *,
        expected_head: str | EllipsisType | None = ...,
    ) -> Revision:
        """The commit writer with history: the change set in one guarded request.

        The runs are not sent: the exact change set replaces them.
        :meth:`commit` passes `expected_head`, the head it read before netting
        the change set; without it, the head is read here.
        """
        if expected_head is ...:
            head = self._history_engine()._store.read_head()
            expected_head = head.id if head else None
        return self._commit_changeset(
            changeset,
            valid_time=draft.valid_time,
            source=draft.source,
            expected_head=expected_head,
            draft=draft,
        )

    def _commit_changeset(
        self,
        changeset: ChangeSet,
        *,
        valid_time: datetime,
        source: str,
        expected_head: str | None = None,
        draft: Revision | None = None,
    ) -> Revision:
        """Write a change set as one revision, guarded on the history head.

        It needs no pending edits, so that an imported difference commits the
        same way. It runs no hooks and clears no caches: its caller does.

        Parameters
        ----------
        changeset : ChangeSet
            The exact change to write.
        valid_time : datetime
            When the change is valid; timezone-aware.
        source : str
            ``"commit"``, or ``"import:<model urn>"``.
        expected_head : str | None
            The head the change was computed on; ``None`` for none.
        draft : Revision | None
            The revision as commit built it; built here from `changeset`
            when ``None``.

        Returns
        -------
        Revision
            The revision as stored, with its seq and previous revision.

        Raises
        ------
        ValueError
            For a naive `valid_time`.
        BackdatedChangeError, HistoryConflictError
            When the head forbids the write; nothing is sent.
        """
        if valid_time.utcoffset() is None:
            raise ValueError("valid_time must be timezone-aware")
        if draft is None:
            draft = Revision(
                id=f"urn:uuid:{uuid4()}",
                seq=-1,
                previous=None,
                valid_time=valid_time.astimezone(UTC),
                committed_at=datetime.now(UTC),
                source=source,
                changes=object_changes(
                    changeset,
                    lambda iris: self._describe(iris, changeset, query=True),
                    range_of=self._ontology.declared_range,
                    is_enumeration=self._is_enumeration,
                ),
                changeset=changeset,
            )
        return self._history_engine()._store.commit(changeset, draft, expected_head)

    def _known_quads(
        self, objects: Iterable[DynamicCIMObject], layout: GraphLayout | None
    ) -> list[Quad]:
        """The quads the repository read for `objects`, with their types.

        Each object's terms in the graph they were read from (the default
        graph without a layout; terms read from no graph of the layout are
        left out), and its type in each of those graphs, or in every data
        graph when none is known.
        """
        quads: list[Quad] = []
        for obj in objects:
            uri = obj.uri
            if uri is None:
                continue
            graphs: set[str] = set()
            for predicate, terms in obj._terms.items():
                for term in terms:
                    graph = DEFAULT_GRAPH if layout is None else term.graph
                    if graph is None or profile_of(graph, layout) is None:
                        continue
                    graphs.add(graph)
                    quads.append(quad(uri, predicate, term.to_rdflib(), graph))
            type_iri = obj._type_iri()
            if type_iri is None:
                continue
            if not graphs:
                graphs = {DEFAULT_GRAPH} if layout is None else set(layout.data_graphs)
            quads.extend(quad(uri, RDF_TYPE, type_iri, g) for g in sorted(graphs))
        return quads

    def _finish_commit(self, operations: list[tuple[str, tuple]]) -> None:
        """Bring the cache in line with a commit that is in the store now."""
        # Only now that the store no longer holds them do deleted objects
        # leave the cache: collecting a commit's operations changes nothing.
        for obj in self._deleted.values():
            self._uncache(obj)
        self._refresh_terms(operations)
        self._record_in_catalog(operations)

        # Created objects are in the store now, so from here on they age like
        # anything loaded from it.
        for obj in self._created.values():
            self._expiry.stamp(obj)

        self._created.clear()
        self._modified.clear()
        self._edited_at.clear()
        self._deleted.clear()

    def _pending_operations(self, *, dry_run: bool = False) -> list[tuple[str, tuple]]:
        """The additions and removals that persist every pending edit, in order.

        With `dry_run`, nothing about the objects changes: new objects keep
        their type and cache entries, and edited ones their values by
        predicate.
        """
        operations: list[tuple[str, tuple]] = []

        for uri, obj in list(self._created.items()):
            operations.extend(self._created_operations(uri, obj, dry_run=dry_run))

        # Within the modification phase the removals are grouped ahead of the
        # additions, which keeps them to two runs instead of two per field. It
        # is safe only here: a removal targets (uri, predicate, old value) and
        # the same uri and predicate is modified at most once, so it cannot
        # match an addition made for another field or another object.
        modification_removals: list[tuple[str, tuple]] = []
        # A predicate can be edited under its short name and under its IRI
        # (``line.shortName`` and ``line["eu:IdentifiedObject.shortName"]``);
        # the later edit is the value, so one addition is kept per predicate.
        modification_additions: dict[tuple[str, str], tuple[str, tuple]] = {}
        for uri, field_changes in list(self._modified.items()):
            # Oldest edit first, so the last edit of a predicate is the one kept.
            for name, (old_value, new_value) in sorted(
                field_changes.items(),
                key=lambda change: self._edited_at.get((uri, change[0]), 0),
            ):
                for operation in self._modification_operations(
                    uri, name, old_value, new_value, dry_run=dry_run
                ):
                    if operation[0] == "remove":
                        modification_removals.append(operation)
                    else:
                        _kind, (subject, predicate, _value) = operation
                        modification_additions[subject, predicate] = operation
        operations.extend(modification_removals)
        operations.extend(modification_additions.values())

        for obj in list(self._deleted.values()):
            operations.extend(self._deletion_operations(obj))
        return operations

    def _warn_if_named_graphs(self) -> None:
        """Warn, once, that a store with named graphs is written without a layout.

        Asked on the first commit only: one row of the store's graph names.
        """
        if self._named_graphs_checked:
            return
        self._named_graphs_checked = True
        try:
            rows = self._query("SELECT ?g WHERE { GRAPH ?g { } } LIMIT 1", kind="other")
        except Exception:  # noqa: BLE001
            # A store that cannot even be asked (rdflib raises a bare Exception
            # for GRAPH on a plain graph) has no named graphs to warn about, and
            # a warning must never stop a commit.
            return
        if rows and rows[0].get("g"):
            warnings.warn(
                NamedGraphWarning(rows[0]["g"]), skip_file_prefixes=(_PACKAGE_DIR,)
            )

    def pending_changeset(self) -> ChangeSet:
        """The exact change the next :meth:`commit` would make, without making it.

        The pending edits are placed as a commit places them, and the store is
        asked which of their triples it holds: one query per thousand triples,
        plus one per thousand deleted objects. Nothing is written and no object
        changes.

        Returns
        -------
        ChangeSet
            The triples the commit would add and remove, per profile; empty
            when nothing is pending.
        """
        operations = self._pending_operations(dry_run=True)
        if not operations:
            return ChangeSet({})
        layout = self.graphs
        placed = operations if layout is None else self._placed(operations, layout)
        return self._net_changeset(placed, layout)

    @staticmethod
    def _as_quads(
        placed: list[tuple[str, tuple]], layout: GraphLayout | None
    ) -> list[tuple[str, tuple]]:
        """Placed operations as quads; without a layout, in the default graph."""
        if layout is not None:
            return placed
        quads: list[tuple[str, tuple]] = []
        for kind, (subject, predicate, value) in placed:
            graph = DEFAULT_GRAPH if predicate is not None else (DEFAULT_GRAPH,)
            quads.append((kind, (subject, predicate, value, graph)))
        return quads

    def _history_query(self, sparql: str) -> list[dict[str, object]]:
        """Run a history query, each cell an rdflib term spelled as stored."""
        rows = self._query(sparql, kind="history", terms=True, scope="named")
        return [{key: term.to_rdflib() for key, term in row.items()} for row in rows]

    def _net_changeset(
        self, placed: list[tuple[str, tuple]], layout: GraphLayout | None
    ) -> ChangeSet:
        """The exact change placed operations make, netted against the store."""
        return exact_changeset(
            self._as_quads(placed, layout), self._history_query, layout
        )

    def _describe(
        self, iris: Collection[str], changeset: ChangeSet, *, query: bool
    ) -> dict[str, tuple[str, str]]:
        """``(mrid, local class name)`` for every IRI of a commit's changes.

        Each IRI is resolved from the first of: a cached or deleted object;
        the ``rdf:type`` and ``IdentifiedObject.mRID`` triples of `changeset`;
        when `query` is set, one query per thousand IRIs left; else
        :func:`~lazycim.history.fallback_identity`.
        """
        found: dict[str, tuple[str, str]] = {}
        deleted = {obj.uri: obj for obj in self._deleted.values()}
        for iri in iris:
            obj = self.object_cache.get(iri) or deleted.get(iri)
            if obj is None:
                continue
            fallback_mrid, fallback_class = fallback_identity(iri)
            type_iri = obj._type_iri()
            found[iri] = (
                obj._field_values().get("mRID") or fallback_mrid,
                local_name(type_iri) if type_iri else fallback_class,
            )

        stated: dict[str, dict[str, str]] = {}
        for delta in changeset.deltas.values():
            for subject, predicate, value, _graph in delta.added | delta.removed:
                if predicate == RDF_TYPE:
                    stated.setdefault(subject, {})["class"] = local_name(str(value))
                elif predicate.endswith("IdentifiedObject.mRID"):
                    stated.setdefault(subject, {})["mrid"] = str(value)
        for iri in iris:
            if iri not in found and iri in stated:
                fallback_mrid, fallback_class = fallback_identity(iri)
                found[iri] = (
                    stated[iri].get("mrid", fallback_mrid),
                    stated[iri].get("class", fallback_class),
                )

        # A blank node ("_:label") names nothing a new query could find.
        left = sorted(
            iri for iri in iris if iri not in found and not iri.startswith("_:")
        )
        if query:
            for start in range(0, len(left), _HISTORY_CHUNK):
                found.update(
                    self._stored_identities(left[start : start + _HISTORY_CHUNK])
                )
        for iri in iris:
            if iri not in found:
                found[iri] = fallback_identity(iri)
        return found

    def _stored_identities(self, iris: list[str]) -> dict[str, tuple[str, str]]:
        """``(mrid, local class name)`` of the IRIs the store types; one query."""
        rows = self._query(
            f"SELECT ?s ?type ?mrid WHERE {{ {values_block('?s', iris)} "
            "?s a ?type . OPTIONAL { ?s ?mp ?mrid "
            'FILTER(STRENDS(STR(?mp), "IdentifiedObject.mRID")) } }',
            kind="history",
        )
        types: dict[str, list[str]] = {}
        mrids: dict[str, list[str]] = {}
        for row in rows:
            types.setdefault(row["s"], []).append(row["type"])
            if row.get("mrid"):
                mrids.setdefault(row["s"], []).append(row["mrid"])
        return {
            iri: (
                min(mrids[iri]) if iri in mrids else fallback_identity(iri)[0],
                local_name(min(classes)),
            )
            for iri, classes in types.items()
        }

    def _is_enumeration(self, predicate: str) -> bool:
        """Whether `predicate` ranges over an enumeration; one query per range.

        A predicate whose range the ontology has not read is not one.
        """
        range_iri = self._ontology.declared_range(predicate)
        if range_iri is None:
            return False
        if range_iri not in self._enumerations:
            rows = self._query(
                f"SELECT ?e WHERE {{ {values_block('?e', [range_iri])} "
                f"?e <{CIMS_STEREOTYPE}> <{UML_ENUMERATION}> }} LIMIT 1",
                kind="ontology",
            )
            self._enumerations[range_iri] = bool(rows)
        return self._enumerations[range_iri]

    def _known_enumeration(self, predicate: str) -> bool:
        """Whether `predicate` is known to range over an enumeration; never queries."""
        return self._enumerations.get(
            self._ontology.declared_range(predicate) or "", False
        )

    def _placed(
        self, operations: list[tuple[str, tuple]], layout: GraphLayout
    ) -> list[tuple[str, tuple]]:
        """Each operation as a quad, in the named graph it applies to.

        A removal is made in the graph(s) the removed term was read from; an
        addition goes where the value it replaces is held, else to the graph
        of the profile that owns its predicate (see :meth:`_owner_graph`). A
        new object is typed in every graph that receives one of its values,
        as each profile's file types it. Deleting an object deletes it from
        every data graph, and never from a schema graph.

        Raises
        ------
        UnownedPredicateError
            Before anything is sent, for a new value no profile's graph owns
            when the layout has no unowned graph.
        """
        placed: list[tuple[str, tuple]] = []
        typed: dict[str, set[str]] = {}
        for kind, (subject, predicate, value) in operations:
            if predicate is None:
                placed.append((kind, (subject, predicate, value, layout.data_graphs)))
            elif predicate == RDF_TYPE and kind == "add":
                placed.append((kind, (subject, predicate, value, None)))
            elif kind == "remove":
                graphs = self._graphs_holding(subject, predicate, value)
                for graph in graphs or [self._owner_graph(layout, predicate)]:
                    placed.append((kind, (subject, predicate, value, graph)))
            else:
                held = self._graphs_holding(subject, predicate, None)
                graph = held[0] if held else self._owner_graph(layout, predicate)
                typed.setdefault(subject, set()).add(graph)
                placed.append((kind, (subject, predicate, value, graph)))

        quads: list[tuple[str, tuple]] = []
        for kind, (subject, predicate, value, graph) in placed:
            if graph is not None:
                quads.append((kind, (subject, predicate, value, graph)))
                continue
            graphs = typed.get(subject) or {
                self._owner_graph(layout, None, class_iri=value)
            }
            quads.extend((kind, (subject, predicate, value, g)) for g in sorted(graphs))
        return quads

    def _graphs_holding(self, subject: str, predicate: str, value: Any) -> list[str]:
        """The graphs the object read `predicate` from, for `value` or any."""
        obj = self.object_cache.get(subject) or next(
            (o for o in self._deleted.values() if o.uri == subject), None
        )
        if obj is None:
            return []
        terms = obj._terms.get(predicate, ())
        return sorted(
            {
                term.graph
                for term in terms
                if term.graph is not None
                and (value is None or term.to_rdflib() == value)
            }
        )

    def _owner_graph(
        self, layout: GraphLayout, predicate: str | None, *, class_iri: str = ""
    ) -> str:
        """The graph of the profile whose vocabulary declares `predicate`.

        Or that declares `class_iri`, for a type. When several profiles do,
        the first in CGMES order (EQ, TP, SSH, SV, GL, OP) that the layout
        has a graph for; with none, the layout's unowned graph.
        """
        index = self._profile_index()
        profiles = (
            index.profiles_of_predicate(predicate)
            if predicate is not None
            else index.profiles_of_class(class_iri)
        )
        keywords = {k for k in (index.keyword(p) for p in profiles) if k}
        rank = {keyword: n for n, keyword in enumerate(DEFAULT_PRECEDENCE)}
        ordered = sorted(keywords, key=lambda k: (rank.get(k, len(rank)), k))
        in_layout = [k for k in ordered if k in layout.model]
        keyword = (in_layout or ordered or [None])[0]
        return layout.write_target(keyword, predicate=predicate or class_iri)

    def _profile_index(self) -> ProfileIndex:
        """Which profile's vocabulary declares each predicate, read once."""
        if self._profiles is None:
            self._profiles = ProfileIndex.from_store(self)
        return self._profiles

    def _apply_runs(
        self, runs: list[tuple[str, list[tuple]]], *, quads: bool = False
    ) -> None:
        """Send a commit's runs of additions and removals, in order.

        A backend with ``apply`` takes them all at once, as one request;
        any other gets one call per run. Quads, placed in named graphs, need
        a backend with ``apply``.
        """
        apply = getattr(self.db, "apply", None)
        if apply is None and quads:
            raise TypeError(
                f"{type(self.db).__name__} cannot write to named graphs; use a "
                "backend with apply(), such as GraphDBBackend, or graphs=None"
            )
        if apply is None:
            for kind, triples in runs:
                if kind == "add":
                    self._write_triples(triples)
                else:
                    self._remove_triples(triples)
            return
        if not any(triples for _kind, triples in runs):
            return
        apply(runs)
        self.stats.record_write(
            written=sum(len(t) for kind, t in runs if kind == "add"),
            removed=sum(len(t) for kind, t in runs if kind != "add"),
        )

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

    def export(
        self,
        target_dir: str | Path,
        *,
        mode: str = "patch",
        strict: bool = False,
        bump_header: bool = False,
        precedence: Sequence[str] | None = None,
        route: RouteHook | None = None,
        overwrite: bool = False,
        clock: Callable[[], datetime] | None = None,
        create_missing_profiles: bool = False,
    ) -> ExportReport:
        """Write the model back out as the CGMES files it was loaded from.

        Every statement goes back to the file it came from; a new one goes to
        the file whose profile declares it. Each instance file is written to
        ``target_dir`` under its own name.

        Parameters
        ----------
        target_dir : str | Path
            Directory to write into; created if missing.
        mode : {"patch", "rewrite"}
            ``"patch"`` edits each file's own text, so every line the edits do
            not touch stays byte-identical; a file that cannot be patched is
            written whole instead, with a warning. ``"rewrite"`` re-serialises
            every file whole through kgraphpy.
        strict : bool
            In ``"patch"`` mode, raise rather than fall back to a rewrite.
        bump_header : bool
            Make every file a new model version superseding the one loaded,
            rather than writing its header back as read.
        precedence : Sequence[str] | None
            Profile keywords, most preferred first, for a new statement several
            files could take. Defaults to EQ, TP, SSH, SV, GL, OP.
        route : RouteHook | None
            Decides where a statement the rules cannot place goes -- see
            :func:`lazycim.export.plan_export`.
        create_missing_profiles : bool
            Create an instance file for a vocabulary profile with new data but
            no loaded instance file. The new file is named beside the exchange
            files and gets a fresh model identity and profile header.
        overwrite : bool
            Replace files already in ``target_dir``.
        clock : Callable[[], datetime] | None
            Current time for a bumped header's ``md:Model.created``.

        Returns
        -------
        ExportReport
            Per file: where it was written and which statements changed.

        Raises
        ------
        PendingChangesError
            When there are uncommitted changes; ``commit()`` or ``rollback()``
            first, so the files reflect what the store holds.
        """
        if self.status().has_changes:
            raise PendingChangesError(
                "There are uncommitted changes; commit() or rollback() them "
                "before exporting."
            )
        return export_files(
            self.db,
            target_dir,
            mode=mode,
            strict=strict,
            bump_header=bump_header,
            precedence=DEFAULT_PRECEDENCE if precedence is None else precedence,
            route=route,
            overwrite=overwrite,
            clock=clock,
            create_missing_profiles=create_missing_profiles,
        )

    def rollback(self) -> None:
        """Discard all pending created, modified, and deleted changes."""
        for uri, field_changes in self._modified.items():
            obj = self.object_cache.get(uri)
            if obj is None:
                continue
            # Latest first, so a field edited twice (by its short name and by
            # its IRI) ends at the value it had before the first.
            for name, (old_value, _new_value) in reversed(list(field_changes.items())):
                if is_iri(name):
                    self._restore_qualified(obj, name, old_value)
                else:
                    self._set_field_untracked(obj, name, old_value)

        for obj in self._created.values():
            self._uncache(obj)

        self._created.clear()
        self._modified.clear()
        self._edited_at.clear()
        self._deleted.clear()

    def _create_object(
        self, class_name: str, namespace: str | None, fields: dict[str, Any]
    ) -> DynamicCIMObject:
        """Build, validate, and track a new ontology-driven object (used by `repo.L`)."""
        self._check_writable(f"creating {class_name}")
        class_iri = self._creation_class(class_name, namespace)
        if class_iri is None:
            raise ValueError(
                "No namespace provided and repository has no default_namespace."
            )

        ontology = self._ontology.ontology_schema_for(class_iri)
        # The ontology schema always declares mRID, so it is never unknown.
        unknown_fields = set(fields) - set(ontology)
        if unknown_fields:
            raise TypeError(
                f"{local_name(class_iri)} has no ontology field(s): "
                f"{', '.join(sorted(unknown_fields))}"
            )

        model_cls = self.models.get_or_create_ontology_only(
            local_name(class_iri),
            {name: field_type for name, (field_type, _predicate) in ontology.items()},
            class_iri=class_iri,
        )

        mrid = fields.pop("mRID", None) or str(uuid4())
        uri = f"urn:uuid:{mrid}"

        obj = model_cls.model_validate({"mRID": mrid, **fields})
        obj._repo = self
        obj._uri = uri
        # Remembered so commit types it in the namespace it was created in --
        # a Network Code class need not live in the default one.
        obj._rdf_type = class_iri

        self._created[uri] = obj
        self._cache(obj)
        return obj

    def _creation_class(self, class_name: str, namespace: str | None) -> str | None:
        """The class a new object is made of: an explicit namespace wins.

        A namespace given as an IRI or as a registered prefix is used as it is.
        Without one the name is settled like any other, among the namespaces
        that declare a class of that name, the default namespace being the
        pick when it is one of them.
        """
        if namespace:
            resolved = self._registry.namespace_for(namespace)
            return f"{resolved or self._normalize_namespace(namespace)}{class_name}"
        return self._class_iri_for(class_name)

    def _resolve_child_predicate(
        self,
        child_class: str,
        field_name: str,
        owner: DynamicCIMObject,
        owner_class: str | None = None,
    ) -> str:
        """Resolve which ontology field on `child_class` points back to `owner`.

        Classes are named by local name or by IRI; the owner's own type is used
        when `owner_class` is not given.
        """
        unresolvable = ValueError(
            "Repository has no default_namespace to resolve relationships."
        )
        if self._namespaces_unknown():
            raise unresolvable
        child_iri = self._class_iri_for(child_class)
        owner_iri = (
            self._class_iri_for(owner_class)
            if owner_class
            else owner._type_iri() or self._class_iri_for(type(owner).__name__)
        )
        if child_iri is None or owner_iri is None:
            raise unresolvable

        ontology = self._ontology.ontology_schema_for(child_iri)
        candidates = [
            name
            for name, (_field_type, predicate) in ontology.items()
            if self._ontology.range_matches(
                self._ontology.range_of(predicate), owner_iri
            )
        ]
        if len(candidates) != 1:
            raise ValueError(
                "Cannot resolve a unique relationship field on "
                f"{local_name(child_iri)} for "
                f"'{field_name}' (found {len(candidates)} candidate(s))."
            )
        return candidates[0]

    def _namespaces_unknown(self) -> bool:
        """Whether the repository has no namespace to resolve a relationship in."""
        return self.default_namespace is None and self._registry.is_empty()

    def _resolve_empty_collection(
        self,
        class_name: str,
        uri: str,
        field_name: str,
    ) -> LazyList | None:
        """Return an empty, attachable `LazyList` if the ontology defines this reverse collection.

        `DynamicCIMObject.__getattribute__` calls this for every capitalized
        attribute that reads as None, so it runs constantly. Only the
        *resolution* is cached, never the returned list: each caller gets its
        own, bound to its own owner.

        `class_name` is the object's class: its IRI where known (which tells
        two classes of one local name apart), else a local name.
        """
        if self._namespaces_unknown():
            return None
        class_iri = self._class_iri_for(class_name)
        if class_iri is None:
            return None

        capitalized = field_name[:1].upper() + field_name[1:]
        cache_key = (class_iri, capitalized)

        if cache_key in self._empty_collection_cache:
            resolved = self._empty_collection_cache[cache_key]
        else:
            resolved = self._resolve_collection_predicate(class_iri, capitalized)
            self._empty_collection_cache[cache_key] = resolved

        if resolved is None:
            return None

        return LazyList(
            self, [], owner_uri=uri, field_name=capitalized, owner_class=class_iri
        )

    def _resolve_collection_predicate(
        self, class_iri: str, capitalized: str
    ) -> str | None:
        """Find the predicate on the owning class that ranges over `class_iri`.

        The class owning the predicate is named by the collection
        (``BoundaryPoints`` is held by a ``BoundaryPoint``). Several namespaces
        may declare a class of that name; of those that really have a predicate
        ranging over `class_iri`, the registry picks one.
        """
        owner_name = LazyGraphClasses._singular(capitalized)
        legacy = (
            f"{self.default_namespace}{owner_name}" if self.default_namespace else None
        )
        owners = self._registry.classes_named(owner_name) or (
            [legacy] if legacy else []
        )

        predicates: dict[str, str] = {}
        for owner_iri in owners:
            for _field_type, predicate in self._ontology.ontology_schema_for(
                owner_iri
            ).values():
                if property_name(predicate) == "mRID":
                    continue
                if self._ontology.range_matches(
                    self._ontology.range_of(predicate), class_iri
                ):
                    predicates[owner_iri] = predicate
                    break
        chosen = self._registry.choose(owner_name, list(predicates), legacy_pick=legacy)
        return predicates.get(chosen) if chosen else None

    def _record_modification(
        self, obj: DynamicCIMObject, name: str, old_value: Any, new_value: Any
    ) -> None:
        """Track a field change on an already-tracked object, unless it is still pending creation."""
        uri = obj.uri
        if uri is None or old_value == new_value or uri in self._created:
            return
        self._check_writable(f"setting {name}")
        field_changes = self._modified.setdefault(uri, {})
        self._edit_count += 1
        self._edited_at[uri, name] = self._edit_count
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

    # ------------------------------------------------------
    # Access by qualified name: obj["eu:IdentifiedObject.shortName"]
    # ------------------------------------------------------

    def _predicate_for_key(self, obj: DynamicCIMObject, key: str) -> str | None:
        """The predicate a key on an object names, or None for a bare field name.

        A key is ``prefix:Owner.field`` or a full IRI, or ``Owner.field`` when
        the class (or the object's own data) has one predicate of that name;
        several, in different namespaces, are settled as a short name is.
        A predicate the data states under an alias is the one the object holds.

        Raises
        ------
        KeyError
            For a prefix no namespace has, or an ``Owner.field`` nothing has.
        """
        expanded = self._registry.expand(key)
        if expanded is None:
            if "." not in key:
                return None
            expanded = self._predicate_of_owner_field(obj, key)
        for equivalent in self._registry.equivalents(expanded):
            if equivalent in obj._terms or equivalent in obj._values_by_predicate:
                return equivalent
        return self._registry.canonical(expanded)

    def _predicate_of_owner_field(self, obj: DynamicCIMObject, key: str) -> str:
        """The predicate ``Owner.field`` names on `obj`; see :meth:`_predicate_for_key`."""
        class_iri = obj._type_iri()
        declared = (
            {
                p
                for predicates in self._field_predicates_of(class_iri).values()
                for p in predicates
            }
            if class_iri
            else set()
        )
        found = sorted(p for p in declared | set(obj._terms) if local_name(p) == key)
        if not found:
            raise KeyError(
                f"{key!r} names no predicate this object has; qualify it with "
                "its namespace, e.g. 'eu:IdentifiedObject.shortName'."
            )
        return self._registry.choose(key, found) or found[0]

    def _predicate_shown(
        self, obj: DynamicCIMObject, name: str, value: Any
    ) -> str | None:
        """The predicate the field `name` of `obj` shows, without asking any policy.

        The one the object holds for it; of several, the one holding the field's
        value; else the one the class declares last (what the name has always
        meant). None when nothing is known for the name.
        """
        held = [p for p in obj._values_by_predicate if property_name(p) == name]
        if len(held) > 1:
            same = [p for p in held if obj._values_by_predicate[p] is value]
            held = same or held
        if held:
            return held[0]
        class_iri = obj._type_iri()
        declared = (
            self._field_predicates_of(class_iri).get(name, ()) if class_iri else ()
        )
        return declared[-1] if declared else None

    def _predicates_named(self, obj: DynamicCIMObject, name: str) -> set[str]:
        """Every predicate the short name `name` can mean for `obj`, aliases folded."""
        pool = {
            p
            for p in (*obj._terms, *obj._values_by_predicate)
            if property_name(p) == name
        }
        class_iri = obj._type_iri()
        if class_iri:
            pool.update(self._field_predicates_of(class_iri).get(name, ()))
        return {self._registry.canonical(p) for p in pool}

    def _field_is_predicate(self, obj: DynamicCIMObject, predicate: str) -> bool:
        """Whether the field of `predicate`'s short name can only mean that predicate."""
        name = property_name(predicate)
        return self._predicates_named(obj, name) <= {
            self._registry.canonical(predicate)
        }

    def _read_by_key(self, obj: DynamicCIMObject, key: str) -> Any:
        """The value `key` names on `obj`: ``obj["eu:IdentifiedObject.shortName"]``.

        Raises
        ------
        KeyError
            When the object has no such predicate and its class does not declare it.
        """
        predicate = self._predicate_for_key(obj, key)
        if predicate is None:
            try:
                return getattr(obj, key)
            except AttributeError:
                raise KeyError(key) from None
        name = property_name(predicate)
        pending = obj.uri in self._created or name in self._modified.get(obj.uri, {})
        if pending and self._field_is_predicate(obj, predicate):
            # The short name stands for this predicate alone: the field is
            # the value, edits not yet committed included.
            return obj._field_values().get(name)
        if predicate in obj._values_by_predicate:
            return obj._values_by_predicate[predicate]
        class_iri = obj._type_iri()
        if class_iri and any(
            predicate in self._registry.equivalents(declared)
            for declared in self._field_predicates_of(class_iri).get(name, ())
        ):
            return None
        raise KeyError(f"{obj!r} has no {key!r} ({predicate})")

    def _write_by_key(self, obj: DynamicCIMObject, key: str, value: Any) -> None:
        """Set the value `key` names on `obj`, tracked under the predicate's IRI."""
        predicate = self._predicate_for_key(obj, key)
        if predicate is None:
            setattr(obj, key, value)
            return
        name = property_name(predicate)
        self._check_writable(f"setting {name}")
        fields = type(obj)._ontology_fields
        if fields and name not in fields:
            raise AttributeError(
                f"'{type(obj).__name__}' has no ontology field '{name}'; only "
                "ontology-defined fields may be created or modified."
            )
        try:
            old_value = self._read_by_key(obj, predicate)
        except KeyError:
            old_value = None
        self._store_by_predicate(obj, predicate, value)
        self._record_modification(obj, predicate, old_value, value)

    def _store_by_predicate(
        self, obj: DynamicCIMObject, predicate: str, value: Any
    ) -> None:
        """Hold `value` for `predicate`, and show it in the field it alone stands for."""
        if value is None:
            obj._values_by_predicate.pop(predicate, None)
        else:
            obj._values_by_predicate[predicate] = value
        if self._field_is_predicate(obj, predicate):
            self._set_field_untracked(obj, property_name(predicate), value)

    def _restore_qualified(
        self, obj: DynamicCIMObject, predicate: str, old_value: Any
    ) -> None:
        """Undo a change made by predicate: what `rollback` does for an IRI key."""
        self._store_by_predicate(obj, predicate, old_value)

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

    def _term_for(
        self, value: Any, predicate: str, existing: Term | None = None
    ) -> Any:
        """The RDF term that stores `value` under `predicate`.

        A reference is written as an IRI. Anything else is spelled by
        :func:`lazycim._rdf.encode` from what the store held, the ontology's
        range for the field, and whether the ontology calls it an attribute.
        """
        if isinstance(value, (DynamicCIMObject, LazyObject)):
            return URIRef(value.uri)
        return encode(
            value,
            existing,
            self._ontology.declared_range(predicate),
            self._ontology.is_attribute(predicate),
        )

    @staticmethod
    def _stored_terms_of(
        stored: Sequence[Term], value: Any, range_uri: str | None = None
    ) -> list[Term]:
        """The stored terms that read as `value`, given the range of their predicate."""
        if isinstance(value, (DynamicCIMObject, LazyObject)):
            return [t for t in stored if t.is_reference and t.value == value.uri]

        def reads_as(term: Term) -> bool:
            if term.is_reference:
                return term.value == value
            decoded = decode(term, range_uri)
            # True == 1 in Python, but they are different stored values.
            return decoded == value and isinstance(decoded, bool) == isinstance(
                value, bool
            )

        return [t for t in stored if reads_as(t)]

    def _record_in_catalog(self, operations: list[tuple[str, tuple]]) -> None:
        """Tell the predicate catalog what a commit wrote, so it stays current."""
        for kind, (subject, predicate, value) in operations:
            if kind != "add" or predicate is None:
                continue
            if predicate == RDF_TYPE:
                self._predicates.add(predicate, str(value))
                continue
            owner = self.object_cache.get(subject)
            self._predicates.add(predicate, owner._type_iri() if owner else None)

    def _refresh_terms(self, operations: list[tuple[str, tuple]]) -> None:
        """Bring each object's `_terms` in line with what a commit just wrote.

        Removals that name no subject, predicate or object (deleting a whole
        resource) are skipped: the object they concern is gone.
        """
        for kind, (subject, predicate, value) in operations:
            obj = self.object_cache.get(subject) if subject else None
            if obj is None or predicate is None or predicate == RDF_TYPE:
                continue
            if value is None:
                continue
            term = Term.from_rdflib(to_term(value))
            current = obj._terms.get(predicate, ())
            if kind == "add":
                if term not in current:
                    obj._terms[predicate] = (*current, term)
                continue
            remaining = tuple(t for t in current if t != term)
            if remaining:
                obj._terms[predicate] = remaining
            else:
                obj._terms.pop(predicate, None)

    def _created_operations(
        self, uri: str, obj: DynamicCIMObject, *, dry_run: bool = False
    ) -> list[tuple[str, tuple]]:
        """Return the additions that persist a newly created object.

        Unless `dry_run`, the object is also given its type and cached.
        """
        rdf_type = obj._type_iri() or f"{self.default_namespace}{type(obj).__name__}"
        ontology = self._ontology.ontology_schema_for(rdf_type)

        operations: list[tuple[str, tuple]] = [("add", (uri, RDF_TYPE, rdf_type))]
        if not dry_run:
            obj._rdf_type = rdf_type
        # Every object gets an mRID -- it is how LazyCIM names and caches it --
        # but only an IdentifiedObject has one to state. A PositionPoint or a
        # CurveData stating one would carry an attribute its profile lacks.
        # Matched by local name: a Network Code class in nc: inherits the
        # IdentifiedObject of the cim namespace, whatever its namespace ends in.
        identified = any(
            local_name(ancestor) == "IdentifiedObject"
            for ancestor in self._ontology.chain(rdf_type)
        )
        for field_name, (_field_type, predicate) in ontology.items():
            if field_name == "mRID" and not identified:
                continue
            value = getattr(obj, field_name)
            if value is None or isinstance(value, LazyList):
                # A to-many association has no single triple object: each member
                # carries the link on its own side (see `LazyList.add`). Reading
                # such a field also materializes an empty `LazyList` rather than
                # None (`DynamicCIMObject.__getattribute__`), so without this
                # guard every unset collection would be written to the graph as
                # the literal "<LazyList count=0>".
                continue
            predicate = self._field_predicate(rdf_type, field_name) or predicate
            operations.append(
                ("add", (uri, predicate, self._term_for(value, predicate)))
            )

        # Values set by predicate (``obj["eu:X.y"] = ...``) that no field carries.
        written = {(predicate, value) for _kind, (_s, predicate, value) in operations}
        for predicate, value in obj._values_by_predicate.items():
            term = self._term_for(value, predicate)
            if (predicate, term) not in written:
                operations.append(("add", (uri, predicate, term)))

        if not dry_run:
            self._cache(obj)
        return operations

    def _modification_operations(
        self,
        uri: str,
        field_name: str,
        old_value: Any,
        new_value: Any,
        *,
        dry_run: bool = False,
    ) -> list[tuple[str, tuple]]:
        """Return the removal and addition that replace one field value.

        Unless `dry_run`, the object also records the value by predicate.
        """
        obj = self.object_cache.get(uri)
        if obj is None or self._namespaces_unknown():
            return []
        rdf_type = obj._type_iri() or self._class_iri_for(type(obj).__name__)
        if rdf_type is None:
            return []
        ontology = self._ontology.ontology_schema_for(rdf_type)
        qualified = is_iri(field_name)
        name = property_name(field_name) if qualified else field_name
        if name not in ontology:
            return []
        if qualified:
            # An edit by predicate names it: the field's own choice is not asked.
            predicate = field_name
        else:
            # The predicate the object already states for the field if it does,
            # else the one the field means on this class.
            held = [p for p in obj._terms if property_name(p) == name]
            predicate = self._field_predicate(rdf_type, name, held) or ontology[name][1]
        if not dry_run:
            if new_value is None:
                obj._values_by_predicate.pop(predicate, None)
            else:
                obj._values_by_predicate[predicate] = new_value

        # What the object holds is the coerced Python value, while the store
        # holds a term -- "0.050"^^xsd:double, or a plain "true" -- that never
        # matches it. Remove the terms that were read, exactly; only when the
        # object was not read from the store is there nothing to go by.
        stored = obj._terms.get(predicate, ())
        removed = (
            self._stored_terms_of(
                stored, old_value, self._ontology.declared_range(predicate)
            )
            if old_value is not None
            else []
        )

        operations: list[tuple[str, tuple]] = []
        for term in removed:
            operations.append(("remove", (uri, predicate, term.to_rdflib())))
        if old_value is not None and not removed:
            operations.append(
                ("remove", (uri, predicate, self._triple_value(old_value)))
            )
            # Still only this value: another value of the predicate is not ours.
            if not isinstance(old_value, (str, DynamicCIMObject, LazyObject)):
                operations.append(("remove", (uri, predicate, lexical_form(old_value))))
        if new_value is not None:
            existing = removed[0] if removed else (stored[0] if stored else None)
            operations.append(
                (
                    "add",
                    (uri, predicate, self._term_for(new_value, predicate, existing)),
                )
            )
        return operations

    def _deletion_operations(self, obj: DynamicCIMObject) -> list[tuple[str, tuple]]:
        """Return the removals that erase an object and every reference to it."""
        return [("remove", (obj.uri, None, None)), ("remove", (None, None, obj.uri))]

    # ======================================================
    # Query wrapper
    # ======================================================

    def _dataset_clause(self, kind: str, scope: str | None = None) -> str:
        """The dataset clause (``FROM <g>``…) for a query of `kind`, or ``""``.

        Every query passes through here, so this is the one place that decides
        which graphs a query reads. With no graph layout the store's default
        graph is read, as it always was. With one, a query reads the model
        graphs, or the schema graphs when it reads the vocabulary: `scope`
        says which, else an ``ontology`` query is the vocabulary's. A query
        that matches ``GRAPH ?g`` itself has scope ``"named"`` and no clause.
        """
        if self._reading_graphs or scope == "named":
            return ""
        layout = self.graphs
        if layout is None:
            return ""
        role = scope or ("schema" if kind == "ontology" else "data")
        return layout.dataset("schema" if role == "schema" else "data")

    def _query(
        self,
        sparql: str,
        *,
        kind: str = "other",
        terms: bool | Collection[str] = False,
        scope: str | None = None,
    ) -> list[dict[str, Any]]:
        """Execute a SPARQL query and normalize result bindings into a list of string dicts.

        Parameters
        ----------
        sparql : str
            The query to execute.
        kind : str
            What the query is for, recorded in `repo.stats.by_kind`. Keyword-only
            with a default so existing call sites keep working; see
            :data:`lazycim.stats.QUERY_KINDS`.
        terms : bool | Collection[str]
            The columns to read as :class:`~lazycim._rdf.Term` (kind, datatype
            and language kept) rather than as plain strings: ``True`` for
            every column, or their names. Only what a caller needs, since a
            value fetch has tens of thousands of rows.
        scope : str | None
            ``"data"`` or ``"schema"``: which graphs of a layout it reads;
            ``"named"`` for one that picks its graphs with ``GRAPH ?g``. None
            leaves it to `kind`.
        """
        sparql = with_dataset(sparql, self._dataset_clause(kind, scope))
        logger.trace("Executing {} query:\n{}", kind, sparql)
        started = perf_counter()
        result = self.db.execute(sparql)
        as_terms = None if terms is True else frozenset(terms or ())

        def wanted(key: str) -> bool:
            return as_terms is None or key in as_terms

        if isinstance(result, list):
            rows = result
            if terms:
                rows = [
                    {
                        key: Term.from_binding(value) if wanted(key) else value
                        for key, value in row.items()
                    }
                    for row in result
                ]
        else:
            bindings = result.get("results", {}).get("bindings", [])
            rows = []

            for row in bindings:
                normalized: dict[str, Any] = {}
                for key, value in row.items():
                    if terms and wanted(key):
                        normalized[key] = Term.from_binding(value)
                    elif isinstance(value, dict) and "value" in value:
                        normalized[key] = value["value"]
                    else:
                        normalized[key] = str(value)
                rows.append(normalized)

        self.stats.record_query(kind, len(rows), perf_counter() - started)
        return rows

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

    # ======================================================
    # Lookup by MRID
    # ======================================================

    def _uri_from_mrid(self, mrid: str) -> str | None:
        """Find the subject URI for a given mRID literal.

        The plain-literal match first: with the value fixed it is an index
        lookup whatever the predicate, so the mRID of any namespace is found by
        its local name, even one no vocabulary declares. The string comparison
        that also matches a typed literal cannot use that index, so it is
        restricted to the mRID predicates the vocabulary declares; with no
        namespace known it has to consider every triple, the slowest lookup the
        library can issue.
        """
        value = sparql_literal(mrid)
        for predicates, match in (
            ("", f'?s ?p {value} . FILTER(STRENDS(STR(?p), ".mRID"))'),
            (self._mrid_predicates(), f"?s ?p ?value . FILTER(STR(?value) = {value})"),
        ):
            rows = self._query(
                f"SELECT ?s WHERE {{ {predicates} {match} }} LIMIT 1", kind="lookup"
            )
            if rows:
                return rows[0]["s"]
        return None

    def _mrid_predicates(self) -> str:
        """Return a `VALUES` block binding `?p` to the mRID predicates.

        Those of every namespace the data states, so an object whose mRID is in
        ``cu:`` is found as well as one whose is in ``cim:``. Empty, leaving
        `?p` free, when no namespace is known or the data states no mRID
        predicate: the behaviour of an ontology-less store, at the cost of a
        full scan.
        """
        if self._registry.is_legacy():
            return ""
        predicates = self._predicates.named_any("mRID")
        return values_block("?p", predicates) if predicates else ""

    # ======================================================
    # Instance Loading
    # ======================================================

    def _fetch_instance_rows(
        self, uris: Sequence[str], *, kind: str = "instance"
    ) -> tuple[dict[str, list[dict[str, Any]]], dict[str, list[dict[str, str]]]]:
        """Fetch the forward and reverse triples of every URI, in chunks.

        Two queries per chunk regardless of how many resources it holds, which
        is what makes loading N objects cost a bounded number of round trips
        instead of 3N. `kind` is ``"refresh"`` when every URI is already
        cached and only being reloaded.
        """
        forward: dict[str, list[dict[str, Any]]] = {uri: [] for uri in uris}
        reverse: dict[str, list[dict[str, str]]] = {uri: [] for uri in uris}

        # With named graphs, each value says which graph holds it: that is the
        # graph an edit replaces it in. The store may hold other graphs, such
        # as the history's snapshots, each repeating the subject's values:
        # VALUES keeps the query to the data graphs, without a dataset clause,
        # which makes Oxigraph two to three times slower. Values of other
        # graphs are still dropped here.
        layout = self.graphs
        in_graphs = layout is not None
        data_graphs = frozenset(layout.data_graphs) if layout else frozenset()
        triple = (
            f"{values_block('?g', layout.data_graphs)} GRAPH ?g {{ ?s ?p ?o . }}"
            if layout is not None
            else "?s ?p ?o ."
        )

        for start in range(0, len(uris), self.batch_size):
            chunk = uris[start : start + self.batch_size]

            # rdf:type is selected rather than filtered out, so the type no
            # longer needs a query of its own.
            for row in self._query(
                f"""
                SELECT ?s ?p ?o{" ?g" if in_graphs else ""}
                WHERE {{
                    {values_block("?s", chunk)}
                    {triple}
                }}
                """,
                kind=kind,
                # The subject and predicate are always IRIs; only the object
                # keeps the term it was stored as.
                terms=("o",),
                scope="named" if in_graphs else None,
            ):
                subject = row.get("s")
                if subject in forward:
                    term = row["o"]
                    if in_graphs:
                        if row.get("g") not in data_graphs:
                            continue
                        term = replace(term, graph=row.get("g"))
                    forward[subject].append({"s": subject, "p": row["p"], "o": term})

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
                    kind=kind,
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
        forward_rows: list[dict[str, Any]],
        reverse_rows: list[dict[str, str]],
        *,
        field_predicates: dict[str, set[str]] | None = None,
        reverse_fields: set[str] | None = None,
    ) -> tuple[dict[str, Any], list[str], dict[str, tuple[Term, ...]], dict[str, Any]]:
        """Turn one resource's rows into field values, rdf:type candidates and terms.

        The decisions are made by the pure functions in `lazycim._rows`; this
        only wraps the references they find in lazy proxies, and settles a
        short name that two namespaces both state on the resource. The last
        result is what each predicate holds, by predicate IRI.

        When given, `field_predicates` is filled with the predicates each field
        was read from -- for a reverse collection, the forward predicate -- and
        `reverse_fields` with the names of the reverse collections. Cache
        expiry resolves TTLs from them.
        """
        forward = forward_fields(forward_rows)
        values: dict[str, Any] = dict(forward.literals)
        for name, targets in forward.references.items():
            values[name] = (
                LazyObject(self, targets[0])
                if len(targets) == 1
                else LazyList(self, targets)
            )
        by_predicate: dict[str, Any] = dict(forward.literals_by_predicate)
        for predicate, targets in forward.references_by_predicate.items():
            by_predicate[predicate] = (
                LazyObject(self, targets[0])
                if len(targets) == 1
                else LazyList(self, targets)
            )
        self._settle_shared_names(values, by_predicate, forward.rdf_types)
        if field_predicates is not None:
            for name, predicates in forward.predicates.items():
                field_predicates.setdefault(name, set()).update(predicates)
        reverse_predicates = reverse_collection_predicates(reverse_rows)
        for name, subjects in reverse_collections(reverse_rows).items():
            if name not in values:
                values[name] = LazyList(self, subjects, owner_uri=uri, field_name=name)
                if field_predicates is not None:
                    field_predicates[name] = reverse_predicates[name]
                if reverse_fields is not None:
                    reverse_fields.add(name)
        return values, forward.rdf_types, forward.terms, by_predicate
