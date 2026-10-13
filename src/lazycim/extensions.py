"""User-defined terminal methods on lazy collections.

LazyCIM holds no code for data kept outside the graph, such as a historian's
readings or a Kafka topic. It lets a user attach functions to the collections
that hold a given CIM class instead, so that::

    repo.extend(L.AnalogValues, historic=historic)
    for value in repo.query(L.Analogs).AnalogValues.historic(t0, t1): ...

reads like ``.all()``. What the function returns is up to it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass, replace
from functools import partial
from typing import TYPE_CHECKING, Any

from lazycim._names import local_name
from lazycim.constants import XSD_TYPE_MAP

if TYPE_CHECKING:
    from lazycim.expressions import Expression
    from lazycim.lazy import CIMClass, LazyList
    from lazycim.models import DynamicCIMObject
    from lazycim.query import CIMQuery
    from lazycim.repository import CIMRepository


@dataclass(frozen=True)
class _Extension:
    """One registered method: `fn(ctx, *args, **kwargs)` on `class_name` collections."""

    name: str
    fn: Callable[..., Any]
    class_name: str
    accepts_filters: bool


class ExtensionRegistry:
    """The methods a repository's users attached to its collections, by element class."""

    def __init__(self, repo: CIMRepository) -> None:
        self._repo = repo
        #: `(namespace | None, local name) -> {method name -> extension}`. A
        #: class named by a token from ``L`` has no namespace (None) and applies
        #: to a class of that name in any of them.
        self._by_class: dict[tuple[str | None, str], dict[str, _Extension]] = {}
        #: Every registered name, whatever the class: the cheap first check that
        #: keeps attribute lookup free when nothing is registered.
        self.names: set[str] = set()
        #: `(target class, name) -> extension`, misses included, since every
        #: call walks the inheritance chain otherwise. The target is a class
        #: IRI where one is known, else a local name.
        self._resolved: dict[tuple[str, str], _Extension | None] = {}

    def register(
        self,
        cim_class: CIMClass,
        methods: dict[str, Callable[..., Any]],
        *,
        accepts_filters: bool = False,
    ) -> None:
        """Attach `methods` to every collection of `cim_class` (or a subclass)."""
        reserved = _reserved_names()
        for name, fn in methods.items():
            if name.startswith("_"):
                raise ValueError(f"Extension names cannot be private: {name!r}.")
            if name in reserved:
                raise ValueError(
                    f"{name!r} is a built-in collection method and cannot be replaced."
                )
            if not callable(fn):
                raise TypeError(f"Extension {name!r} must be callable, got {fn!r}.")

        # ``L.eu.X`` applies to the ``eu:`` class only; ``L.X`` to any of that name.
        registry = self._repo._registry
        namespace = (
            registry.namespace_for(cim_class.namespace)
            or registry.prefix_namespace(cim_class.namespace)
            if cim_class.namespace
            else None
        )
        registered = self._by_class.setdefault((namespace, cim_class.class_name), {})
        for name, fn in methods.items():
            registered[name] = _Extension(
                name, fn, cim_class.class_name, accepts_filters
            )
            self.names.add(name)
        self.clear_cache()

    def clear_cache(self) -> None:
        """Forget resolved lookups, e.g. after the ontology was re-read."""
        self._resolved.clear()

    def lookup(
        self, target_class: str, name: str, class_iri: str | None = None
    ) -> _Extension | None:
        """The method `name` for `target_class`, or its nearest ancestor that has one.

        `class_iri` names the class exactly; without it the local name
        `target_class` is settled by the repository's namespaces.
        """
        key = (class_iri or target_class, name)
        if key not in self._resolved:
            self._resolved[key] = self._find(target_class, name, class_iri)
        return self._resolved[key]

    def _find(
        self, target_class: str, name: str, class_iri: str | None = None
    ) -> _Extension | None:
        found = self._by_class.get((None, target_class), {}).get(name)
        if found is not None:
            return found
        class_iri = class_iri or self._repo._class_iri_for(target_class)
        if class_iri is None:
            return None

        # Leaf first, so the most specific registration wins.
        for ancestor in self._repo._ontology.chain(class_iri):
            namespace, local = self._repo._registry.split(ancestor)
            for key in ((namespace, local), (None, local)):
                found = self._by_class.get(key, {}).get(name)
                if found is not None:
                    return found
        return None

    def missing(self, name: str, target_class: str) -> AttributeError:
        """The error for a registered name used on a collection it does not apply to."""
        owners = sorted(
            {
                local
                for (_namespace, local), methods in self._by_class.items()
                if name in methods
            }
        )
        return AttributeError(
            f"{name!r} is registered for {', '.join(owners)} collections, "
            f"not for a collection of {target_class}."
        )


class CollectionContext:
    """What a user method receives as its first argument.

    Attributes
    ----------
    repo : CIMRepository
        The repository the collection belongs to.
    target_class : str
        The class of the collection's elements, e.g. ``"AnalogValue"``.
    target_class_iri : str | None
        Its IRI when the repository knows it. Two classes in different
        namespaces can share `target_class`; this tells them apart.
    association : str | None
        The association the collection was reached through, e.g.
        ``"AnalogValues"``, or None for a query rooted in `target_class`.
    filters : tuple[Expression, ...]
        Filters placed on the collection itself, which the graph cannot
        evaluate for data kept outside it. Empty unless the method was
        registered with ``accepts_filters=True``.
    """

    def __init__(
        self,
        repo: CIMRepository,
        target_class: str,
        association: str | None,
        owners: Callable[[], list[DynamicCIMObject]] | None,
        filters: tuple[Expression, ...] = (),
        target_class_iri: str | None = None,
    ) -> None:
        self.repo = repo
        self.target_class = target_class
        self.target_class_iri = target_class_iri
        self.association = association
        self.filters = filters
        self._load_owners = owners
        self._owners: list[DynamicCIMObject] | None = None

    def owners(self) -> list[DynamicCIMObject] | None:
        """The objects the collection hangs off, loaded in one batch on first call.

        Returns
        -------
        list[DynamicCIMObject] | None
            The owners, e.g. the Analogs of ``repo.query(L.Analogs).AnalogValues``,
            or None when the collection has no owner, as in
            ``repo.query(L.AnalogValues)``.
        """
        if self._load_owners is None:
            return None
        if self._owners is None:
            self._owners = list(self._load_owners())
        return self._owners

    def new(
        self, owner: DynamicCIMObject | None = None, /, **fields: Any
    ) -> DynamicCIMObject:
        """Build a CIM object of `target_class` that is not part of the graph.

        Fields are checked against the ontology, as for ``repo.L.X(...)``, but
        the object is never cached, tracked or committed: it stands for a
        reading kept elsewhere.

        Parameters
        ----------
        owner : DynamicCIMObject | None
            The object it belongs to, e.g. the Analog of an AnalogValue. The
            ontology field pointing back to it (``AnalogValue.Analog``) is set.
        **fields : Any
            Ontology fields of `target_class`, e.g. ``timeStamp`` and ``value``.

        Returns
        -------
        DynamicCIMObject
            The new, detached object.

        Raises
        ------
        TypeError
            If a field is not declared on `target_class` by the ontology.
        """
        repo = self.repo
        class_iri = self.target_class_iri or repo._class_iri_for(self.target_class)
        if class_iri is None:
            raise ValueError("Repository has no default_namespace to build objects.")

        ontology = repo._ontology.ontology_schema_for(class_iri)
        unknown = set(fields) - set(ontology)
        if unknown:
            raise TypeError(
                f"{self.target_class} has no ontology field(s): "
                f"{', '.join(sorted(unknown))}"
            )

        if owner is not None:
            link = repo._resolve_child_predicate(
                self.target_class, self.association or "", owner
            )
            fields[link] = owner

        model = repo.models.get_or_create_ontology_only(
            local_name(class_iri),
            {name: field_type for name, (field_type, _predicate) in ontology.items()},
            class_iri=class_iri,
        )
        return model.model_validate(fields)


def _bind(
    repo: CIMRepository,
    name: str,
    target_class: str,
    association: str | None,
    owners: Callable[[], list[DynamicCIMObject]] | None,
    filters: tuple[Expression, ...] = (),
    target_class_iri: str | None = None,
) -> Callable[..., Any]:
    """Resolve `name` on a collection of `target_class` into a callable."""
    extension = repo._extensions.lookup(target_class, name, target_class_iri)
    if extension is None:
        raise repo._extensions.missing(name, target_class)
    if filters and not extension.accepts_filters:
        # The graph cannot evaluate them over data kept outside it, and
        # dropping them would return more than was asked for.
        raise ValueError(
            f"{name!r} was given filters on the {target_class} collection "
            "itself. Register it with accepts_filters=True to receive them in "
            "ctx.filters, or pass them as arguments."
        )
    ctx = CollectionContext(
        repo, target_class, association, owners, filters, target_class_iri
    )
    return partial(extension.fn, ctx)


def bind_lazy_list(collection: LazyList, name: str) -> Callable[..., Any]:
    """Resolve a registered method on a `LazyList`."""
    repo = collection._repo
    owner_uri = collection._owner_uri
    field_name = collection._field_name

    if owner_uri is not None and field_name is not None:
        return _bind_owned(repo, name, owner_uri, field_name, collection._owner_class)

    if len(collection) == 0:
        raise AttributeError(
            f"Cannot resolve {name!r}: the collection is empty and has no owner, "
            "so the class of its elements is unknown."
        )
    element = collection[0]
    return _bind(
        repo, name, type(element).__name__, None, None, (), element._type_iri()
    )


def _bind_owned(
    repo: CIMRepository,
    name: str,
    owner_uri: str,
    field_name: str,
    owner_class: str | None,
    filters: tuple[Expression, ...] = (),
) -> Callable[..., Any]:
    """Resolve a method on the collection `field_name` of the object at `owner_uri`."""
    owner = repo.object_cache.get(owner_uri) or repo.from_uri(owner_uri)
    # Reverse collections read from the graph do not record their owner's
    # class, only its URI.
    owner_class = owner_class or owner._type_iri() or type(owner).__name__
    target_class, target_iri = _traversal_target(repo, owner_class, (field_name,))
    return _bind(
        repo, name, target_class, field_name, lambda: [owner], filters, target_iri
    )


def bind_query(query: CIMQuery, name: str) -> Callable[..., Any]:
    """Resolve a registered method on a query, e.g. ``query(L.Analogs).AnalogValues``.

    The owners are the query minus its last association, with the filters
    placed before it, so they are selected in the graph. Filters placed on the
    collection itself are handed to the method instead.

    A query filtered from an owned collection, ``analog.AnalogValues.where(...)``,
    resolves as that collection does.
    """
    repo = query.repository
    traversal = query.traversal
    own = tuple(s for s in query.expressions if s.traversal == traversal)
    filters = tuple(scoped.expression for scoped in own)

    if query.root_class is None:
        origin = query._origin
        if origin is None or traversal:
            raise AttributeError(
                f"Cannot resolve {name!r}: this query runs over a collection's "
                "elements, and the collection has no owner or was navigated "
                "further after where(), so the class of its elements is unknown."
            )
        return _bind_owned(
            repo,
            name,
            origin.owner_uri,
            origin.field_name,
            origin.owner_class,
            filters,
        )

    root_iri = query._root_class_iri()
    if not traversal:
        return _bind(repo, name, query.root_class, None, None, filters, root_iri)

    target_class, target_iri = _traversal_target(
        repo, root_iri or query.root_class, traversal
    )
    parent = replace(
        query,
        traversal=traversal[:-1],
        expressions=tuple(s for s in query.expressions if s.traversal != traversal),
    )
    return _bind(
        repo, name, target_class, traversal[-1], parent.all, filters, target_iri
    )


def _traversal_class(
    repo: CIMRepository, root_class: str | None, segments: tuple[str, ...]
) -> str:
    """The class reached from `root_class` by following the associations `segments`.

    Read from the ontology's ranges where it declares them. Otherwise the
    association's singular name is taken as the class, which is how reverse
    collections are named (``AnalogValues`` holds ``AnalogValue``).
    """
    return _traversal_target(repo, root_class, segments)[0]


def _traversal_target(
    repo: CIMRepository, root_class: str | None, segments: tuple[str, ...]
) -> tuple[str, str | None]:
    """The class reached by `segments` from `root_class`, as local name and IRI.

    `root_class` is a local name or an IRI. The IRI is None where the ontology
    does not say which class an association leads to and no class of the
    singular name is known either.
    """
    from lazycim.lazy import LazyGraphClasses

    current = root_class
    current_iri = repo._class_iri_for(root_class)
    for segment in segments:
        range_iri = _range_iri(repo, current_iri, segment)
        if range_iri is not None:
            current, current_iri = range_iri, range_iri
        else:
            current = LazyGraphClasses._singular(segment)
            current_iri = repo._class_iri_for(current)
    return (local_name(current) if current else ""), current_iri


def _range_iri(repo: CIMRepository, class_iri: str | None, field: str) -> str | None:
    """The IRI of the class `class_iri.field` ranges over, if the ontology declares it."""
    if class_iri is None:
        return None
    entry = repo._ontology.ontology_schema_for(class_iri).get(field)
    if entry is None:
        return None

    range_uri = repo._ontology.range_of(entry[1])
    if range_uri is None or range_uri in XSD_TYPE_MAP:
        return None
    return range_uri


def _range_class(repo: CIMRepository, class_name: str | None, field: str) -> str | None:
    """The local name of the class `class_name.field` ranges over, if declared."""
    range_iri = _range_iri(repo, repo._class_iri_for(class_name), field)
    return local_name(range_iri) if range_iri else None


def _reserved_names() -> frozenset[str]:
    """Public attributes of the collection types, read off the classes themselves."""
    from lazycim.lazy import LazyList
    from lazycim.query import CIMQuery

    return frozenset(
        name
        for cls in (LazyList, CIMQuery)
        for name in dir(cls)
        if not name.startswith("_")
    )


__all__ = ["CollectionContext", "ExtensionRegistry"]
