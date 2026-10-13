"""Lazy proxy evaluation containers for linked CIM resources."""

from __future__ import annotations

from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lazycim.models import DynamicCIMObject
    from lazycim.repository import CIMRepository


@dataclass(frozen=True)
class CIMClass:
    """A queryable CIM class token used as a repository query entrypoint.

    Reading an attribute off it names one of the class's fields, e.g.
    ``L.ACLineSegment.r``, which is how a cache rule targets a single field.

    `namespace` names the namespace the class lives in, as a registered prefix
    or an IRI; None leaves it to the repository. ``L.eu.BoundaryPoints`` is the
    token of ``BoundaryPoints`` in ``eu:``: a lowercase name followed by another
    is read as a prefix, and the repository says whether it is a registered one.
    """

    requested_name: str
    class_name: str
    namespace: str | None = None

    def __getattr__(self, name: str) -> CIMClass | CIMField:
        # Only called for names the dataclass does not define. Private and
        # dunder names still raise, or copy/pickle probes would get fields.
        if name.startswith("_"):
            raise AttributeError(name)
        if self.namespace is None and self.requested_name[:1].islower():
            return CIMClass(
                requested_name=name,
                class_name=LazyGraphClasses._singular(name),
                namespace=self.requested_name,
            )
        return CIMField(class_name=self.class_name, field_name=name)


@dataclass(frozen=True)
class CIMField:
    """One field of a CIM class, such as ``L.ACLineSegment.r``.

    Parameters
    ----------
    class_name : str
        The singular class name, e.g. ``"ACLineSegment"``.
    field_name : str
        The field as objects expose it: a local property name such as ``"r"``,
        or a reverse collection such as ``"Terminals"``.
    """

    class_name: str
    field_name: str


class LazyGraphClasses:
    """Dynamic namespace for CIM graph classes, for example ``L.ACLineSegments``."""

    def __getattr__(self, name: str) -> CIMClass:
        if name.startswith("_"):
            raise AttributeError(name)
        return CIMClass(requested_name=name, class_name=self._singular(name))

    @staticmethod
    def _singular(name: str) -> str:
        if name.endswith("ies"):
            return f"{name[:-3]}y"
        # The inverse of pluralize(): a stem ending in s, x, ch or sh took "es".
        if name.endswith(("ses", "xes", "ches", "shes")):
            return name[:-2]
        if name.endswith("s") and not name.endswith("ss"):
            return name[:-1]
        return name


class LazyObject:
    """A lazy proxy that loads the linked CIM object from repository on attribute access.

    This avoids upfront traversal of graph links and circular query recursion.
    The linked object is retrieved via SPARQL only when an attribute is accessed or
    when the proxy is explicitly loaded via :meth:`load` or `()`.

    Parameters
    ----------
    repo : CIMRepository
        The repository used to fetch the target object when requested.
    target_uri : str
        The full RDF URI of the target CIM entity.
    """

    def __init__(self, repo: CIMRepository, target_uri: str) -> None:
        self._repo = repo
        self._target_uri = target_uri
        self._cached: DynamicCIMObject | None = None

    def load(self) -> DynamicCIMObject:
        """Resolve and return the underlying CIM object from the repository.

        Returns
        -------
        DynamicCIMObject
            The loaded CIM object instance.
        """
        if self._cached is None:
            self._cached = self._repo.from_uri(self._target_uri)
        return self._cached

    def __getattr__(self, item: str) -> Any:
        if item.startswith("_"):
            raise AttributeError(item)
        return getattr(self.load(), item)

    def __setattr__(self, key: str, value: Any) -> None:
        if key.startswith("_"):
            super().__setattr__(key, value)
        else:
            setattr(self.load(), key, value)

    def __getitem__(self, key: str) -> Any:
        return self.load()[key]

    def __setitem__(self, key: str, value: Any) -> None:
        self.load()[key] = value

    def __call__(self) -> DynamicCIMObject:
        return self.load()

    def __repr__(self) -> str:
        if self._cached is not None:
            return repr(self._cached)
        return f"<LazyObject uri={self._target_uri}>"

    def __str__(self) -> str:
        if self._cached is not None:
            return str(self._cached)
        return f"<LazyObject uri={self._target_uri}>"

    def __dir__(self) -> list[str]:
        return dir(self.load())

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LazyObject):
            return self._target_uri == other._target_uri
        if self._cached is not None:
            return self._cached == other
        if hasattr(other, "uri"):
            return self._target_uri == other.uri
        return False


class LazyList:
    """A lazy collection of CIM objects that resolves elements on demand.

    Elements are indexed and fetched individually on request, preventing bulk
    SPARQL loading of linked lists (such as terminals or position points) until needed.

    Parameters
    ----------
    repo : CIMRepository
        The repository used to fetch entities when elements are accessed.
    uris : list[str]
        Ordered list of target RDF URIs.
    """

    def __init__(
        self,
        repo: CIMRepository,
        uris: list[str],
        owner_uri: str | None = None,
        field_name: str | None = None,
        owner_class: str | None = None,
    ) -> None:
        self._repo = repo
        self._uris = list(uris)
        self._cached: list[DynamicCIMObject | None] = [None] * len(self._uris)
        self._owner_uri = owner_uri
        self._field_name = field_name
        self._owner_class = owner_class

    def __getitem__(self, item: int | slice) -> Any:
        if isinstance(item, slice):
            indices = range(*item.indices(len(self._uris)))
            self._prefetch(indices)
            return [self[i] for i in indices]
        if self._cached[item] is None:
            self._cached[item] = self._repo.from_uri(self._uris[item])
        return self._cached[item]

    def __iter__(self):
        # Prefetched a chunk at a time rather than all at once, so a caller who
        # breaks out early pays for at most one chunk instead of the whole
        # collection, while a full pass is still fully batched.
        batch = self._repo.batch_size
        for i in range(len(self._uris)):
            if i % batch == 0:
                end = min(i + batch, len(self._uris))
                # Starting at i is only economy: prefetch skips loaded items.
                self._prefetch(range(i, end))  # pragma: no mutate
            yield self[i]

    def _prefetch(self, indices) -> None:
        """Load every unresolved or expired element at `indices` in one batch.

        Expired members are refreshed in place by the repository, so the
        objects already held here stay the ones returned.
        """
        tracker = getattr(self._repo, "_expiry", None)
        now = tracker.clock() if tracker is not None else 0.0
        pending = [
            self._uris[i]
            for i in indices
            if self._cached[i] is None
            or (tracker is not None and tracker.is_stale(self._cached[i], now))
        ]
        if pending:
            self._repo.prefetch(pending)

    def __len__(self) -> int:
        return len(self._uris)

    def __getattr__(self, name: str) -> Any:
        # Only reached for names the class does not define: the methods users
        # attached with `repo.extend`, resolved for this collection's class.
        repo = self.__dict__.get("_repo")
        if name.startswith("_") or repo is None or name not in repo._extensions.names:
            raise AttributeError(f"'LazyList' object has no attribute {name!r}")

        from lazycim.extensions import bind_lazy_list

        return bind_lazy_list(self, name)

    def where(self, expression):
        """Create a lazy query over this collection without loading its elements."""
        from lazycim.query import CIMQuery, _CollectionOrigin

        origin = None
        if self._owner_uri is not None and self._field_name is not None:
            # Remembered so user methods (`repo.extend`) still resolve on the
            # filtered query; the query itself runs over `_uris` as before.
            origin = _CollectionOrigin(
                self._owner_uri, self._field_name, self._owner_class
            )
        return CIMQuery(self._repo, tuple(self._uris), _origin=origin).where(expression)

    def __call__(self) -> list[DynamicCIMObject]:
        """Convert the entire lazy sequence into a fully resolved Python list."""
        return list(self)

    def __repr__(self) -> str:
        return f"<LazyList count={len(self._uris)}>"

    def __str__(self) -> str:
        return f"<LazyList count={len(self._uris)}>"

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LazyList):
            return self._uris == other._uris
        if isinstance(other, list):
            return list(self) == other
        return False

    @property
    def is_loaded(self) -> bool:
        """Return True once every element has been resolved from the repository."""
        return len(self._uris) > 0 and all(item is not None for item in self._cached)

    @property
    def loaded_count(self) -> int:
        """Return the number of elements already resolved."""
        return sum(1 for item in self._cached if item is not None)

    def load(self) -> list[DynamicCIMObject]:
        """Force loading of all elements in the lazy list, in one batch."""
        self._prefetch(range(len(self._uris)))
        for i in range(len(self._uris)):
            if self._cached[i] is None:
                self._cached[i] = self._repo.from_uri(self._uris[i])
        return self._cached

    def add(self, obj: DynamicCIMObject) -> DynamicCIMObject:
        """Attach an existing object to this reverse-relationship collection."""
        if self._owner_uri is None or self._field_name is None:
            raise ValueError("This collection cannot accept new relationships.")
        owner = self._repo.from_uri(self._owner_uri)
        predicate_field = self._repo._resolve_child_predicate(
            obj._type_iri() or type(obj).__name__,
            self._field_name,
            owner,
            self._owner_class,
        )
        setattr(obj, predicate_field, owner)
        uri = obj.uri
        if uri not in self._uris:
            self._uris.append(uri)
            self._cached.append(obj)
        return obj

    def create(
        self, bound_cim_class: _BoundCIMClass, **fields: Any
    ) -> DynamicCIMObject:
        """Create a new related object via `bound_cim_class(**fields)` and attach it."""
        obj = bound_cim_class(**fields)
        return self.add(obj)


class _BoundCIMClass:
    """A repository-bound CIM class factory, e.g. ``repo.L.Analog(name=...)``.

    ``repo.L.eu.BoundaryPoint(...)`` makes one in the namespace ``eu``: a
    lowercase name followed by another is read as a prefix.
    """

    def __init__(
        self, repo: CIMRepository, class_name: str, namespace: str | None = None
    ) -> None:
        self._repo = repo
        self.class_name = class_name
        self._prefix = namespace

    def __getattr__(self, name: str) -> _BoundCIMClass:
        if name.startswith("_") or self._prefix is not None:
            raise AttributeError(name)
        if not self.class_name[:1].islower():
            raise AttributeError(
                f"{self.class_name!r} is a class, not a namespace prefix"
            )
        return _BoundCIMClass(
            self._repo, LazyGraphClasses._singular(name), self.class_name
        )

    def __call__(self, namespace: str | None = None, **fields: Any) -> DynamicCIMObject:
        return self._repo._create_object(
            self.class_name,
            self._repo._chained_namespace(self._prefix, namespace),
            fields,
        )

    def __repr__(self) -> str:
        qualified = f"{self._prefix}." if self._prefix else ""
        return f"<BoundCIMClass {qualified}{self.class_name}>"


class _RepoBoundClasses:
    """Repository-scoped CIM class catalog, e.g. ``repo.L.Analog``."""

    def __init__(self, repo: CIMRepository) -> None:
        self._repo = repo

    def __getattr__(self, name: str) -> _BoundCIMClass:
        if name.startswith("_"):
            raise AttributeError(name)
        return _BoundCIMClass(self._repo, LazyGraphClasses._singular(name))


__all__ = [
    "CIMClass",
    "CIMField",
    "LazyGraphClasses",
    "LazyList",
    "LazyObject",
]
