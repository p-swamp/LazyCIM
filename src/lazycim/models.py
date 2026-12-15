"""Dynamic Pydantic models and model factory for CIM graph objects."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, ClassVar

from loguru import logger
from pydantic import BaseModel, ConfigDict, PrivateAttr, create_model

from lazycim._names import local_name
from lazycim._rdf import Term
from lazycim.cache import NO_EXPIRY, TOMBSTONE, FieldTTLs, ObjectDeletedError
from lazycim.lazy import LazyObject

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository


#: Short names for fields CIM spells out in full, as lower-case field names.
_POSITION_POINTS = ("positionpoints", "positionpoint")
_ALIASES: dict[str, tuple[str, ...]] = {
    "x": ("xposition",),
    "y": ("yposition",),
    "z": ("zposition",),
    "seq": ("sequencenumber",),
    "sequence_number": ("sequencenumber",),
    "points": _POSITION_POINTS,
    "position": _POSITION_POINTS,
    "positions": _POSITION_POINTS,
}

#: Returned by `_find_field` when nothing matches, since None is a valid value.
_MISSING = object()


def _find_field(fields: dict[str, Any], name: str) -> Any:
    """Find `name` among `fields`, forgiving case, number and CIM abbreviations.

    Returns the matching ``(field name, value)``, or `_MISSING`.

    An exact case-insensitive match wins, then a singular or plural form
    (``Terminal`` for ``Terminals`` and back), then an alias such as ``x``
    for ``xPosition``.
    """
    wanted = name.lower()
    candidates = [(key.lower(), key, value) for key, value in fields.items()]

    for lowered, key, value in candidates:
        if lowered == wanted:
            return key, value
    for lowered, key, value in candidates:
        if wanted in (f"{lowered}s", f"{lowered}es") or lowered in (
            f"{wanted}s",
            f"{wanted}es",
        ):
            return key, value
    for target in _ALIASES.get(wanted, ()):
        for lowered, key, value in candidates:
            if lowered == target:
                return key, value
    return _MISSING


def _ttl_table(obj: BaseModel) -> FieldTTLs:
    """The fields of `obj` that can expire; empty until the repository stamps it.

    Reads the private store directly: this runs on every attribute read, and
    going through ``obj._ttl_fields`` would recurse into `__getattribute__`.
    """
    try:
        private = object.__getattribute__(obj, "__pydantic_private__")
    except AttributeError:  # not initialised yet
        return NO_EXPIRY
    return NO_EXPIRY if private is None else private["_ttl_fields"]


class DynamicCIMObject(BaseModel):
    """Base Pydantic model for dynamically discovered CIM entities.

    Attributes can be accessed using standard attribute lookup. Property lookup is
    resilient to case differences (e.g. `mrid` vs `mRID`), singular/plural forms
    (e.g. `line.Terminal` vs `line.Terminals`), and common CIM abbreviations
    (e.g. `points`, `x`, `y`, `seq`).
    """

    model_config = ConfigDict(
        extra="allow",
        arbitrary_types_allowed=True,
    )

    # Fields strictly derived from the ontology (RDFS domain/range); empty when unknown,
    # in which case creation/modification is not restricted (backwards compatible).
    _ontology_fields: ClassVar[frozenset[str]] = frozenset()

    # Field -> every predicate that short name can mean on this class, as the
    # ontology declares them (leaf first; the last is what the name meant before
    # namespaces were told apart). Empty when the ontology is unknown.
    _field_predicates: ClassVar[dict[str, tuple[str, ...]]] = {}

    # The class this model stands for, as an IRI. Models are told apart by it,
    # since ``cim:Equipment`` and ``cu:Equipment`` share a local name (and so
    # the model's ``__name__``) but not their fields. None for a model built
    # from a bare name.
    _class_iri: ClassVar[str | None] = None

    # Which resource this object is, and the repository tracking its changes.
    # Private attributes are set up by both __init__ and model_validate. A
    # mutable default is given as a value, which pydantic copies per object:
    # a default_factory would have its signature inspected for every object.
    _repo: CIMRepository | None = PrivateAttr(default=None)
    _uri: str | None = PrivateAttr(default=None)
    _rdf_type: str | None = PrivateAttr(default=None)
    # The RDF terms the store holds for this object, by predicate IRI, as they
    # were read or last written. A field value is the coerced Python one; an edit
    # has to remove the term that was actually stored.
    _terms: dict[str, tuple[Term, ...]] = PrivateAttr(default={})
    # What each predicate holds, by predicate IRI, as the field value would
    # read: the one place a value can be reached when two namespaces share a
    # short name and the field shows only one of them.
    _values_by_predicate: dict[str, Any] = PrivateAttr(default={})

    # Cache expiry state, stamped by the repository when the object is fetched
    # (see lazycim.cache). An unstamped object has nothing that expires.
    _fetched_at: float = PrivateAttr(default=0.0)
    _ttl_fields: FieldTTLs = PrivateAttr(default=NO_EXPIRY)
    _fetch_group: tuple[str, ...] | None = PrivateAttr(default=None)

    mRID: str | None = None

    def __setattr__(self, name: str, value: Any) -> None:
        if name.startswith("_"):
            # Private names are never fields: not validated, not tracked.
            super().__setattr__(name, value)
            return

        repo: CIMRepository | None = self._repo
        ontology_fields = type(self)._ontology_fields
        if repo is not None and ontology_fields and name not in ontology_fields:
            raise AttributeError(
                f"'{type(self).__name__}' has no ontology field '{name}'; only "
                "ontology-defined fields may be created or modified."
            )

        if repo is not None:
            # Before the value changes: a read-only repository keeps it.
            repo._check_writable(f"setting {name}")
        old_value = getattr(self, name, None) if repo is not None else None
        super().__setattr__(name, value)
        if repo is not None:
            repo._record_modification(self, name, old_value, value)

    def __getitem__(self, key: str) -> Any:
        """The value a name that states its namespace refers to.

        ``obj["eu:IdentifiedObject.shortName"]``, a full IRI, or
        ``obj["IdentifiedObject.shortName"]``. Short names keep reading as
        attributes; this settles a name two namespaces share.
        """
        if not isinstance(key, str):
            raise TypeError("A CIM object is indexed by a field name or predicate.")
        if self._repo is None:
            return self._values_by_predicate[key]
        return self._repo._read_by_key(self, key)

    def __setitem__(self, key: str, value: Any) -> None:
        """Set the value a qualified name refers to; the edit is tracked by its IRI."""
        if not isinstance(key, str):
            raise TypeError("A CIM object is indexed by a field name or predicate.")
        if self._repo is None:
            raise ValueError("Object is not attached to a repository.")
        self._repo._write_by_key(self, key, value)

    def delete(self) -> None:
        """Mark this object for deletion; takes effect on the next `repo.commit()`."""
        if self._repo is None:
            raise ValueError("Object is not attached to a repository.")
        self._repo.delete(self)

    def __getattribute__(self, name: str) -> Any:
        # Fast path: the table holds only fields that can expire, so any other
        # read -- methods, dunders, pydantic internals -- costs one dict miss.
        if name in _ttl_table(self):
            object.__getattribute__(self, "_check_fresh")(name)

        value = object.__getattribute__(self, name)
        if value is not None or name.startswith("_") or not name[:1].isupper():
            return value

        repo: CIMRepository | None = self._repo
        uri = self._uri
        if repo is None or uri is None:
            return value

        collection = repo._resolve_empty_collection(
            self._type_iri() or type(self).__name__, uri, name
        )
        return value if collection is None else collection

    def _check_fresh(self, name: str) -> None:
        """Refetch this object if `name` has expired (see lazycim.cache)."""
        if self._repo is not None:
            self._repo._expiry.on_read(self, name)

    def _fresh(self, name: str, value: Any) -> Any:
        """`value` of field `name`, re-read if reading it had to refetch."""
        if name not in _ttl_table(self):
            return value
        self._check_fresh(name)
        return self._field_values().get(name)

    @property
    def uri(self) -> str | None:
        """Return the RDF URI of this CIM entity."""
        return self._uri

    def _type_iri(self) -> str | None:
        """The IRI of this object's class: the type it was read or created with."""
        return self._rdf_type or type(self)._class_iri

    @property
    def repo(self) -> CIMRepository | None:
        """Return the repository associated with this entity."""
        return self._repo

    def refresh(self) -> DynamicCIMObject:
        """Re-query this object from the store and update it in place.

        The object keeps its identity, so every reference to it sees the new
        values. Fields with pending, uncommitted edits keep the edit. An
        object with no repository, or one still pending creation, is returned
        unchanged. A detached copy reloads the repository's own object instead
        and returns that.

        Returns
        -------
        DynamicCIMObject
            This object.

        Raises
        ------
        ObjectDeletedError
            If the store no longer holds the object.
        """
        repo = self._repo
        key = self._uri or self.mRID
        if repo is None or key is None:
            return self
        canonical = repo.object_cache.get(key)
        if canonical is not None and canonical is not self:
            # A detached copy: the repository's own object is the one to reload.
            return canonical.refresh()
        if self._uri is None:
            return repo.from_mRID(key)
        repo.refresh(self)
        if self._ttl_fields is TOMBSTONE:
            raise ObjectDeletedError(self._uri)
        return self

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LazyObject):
            return other == self
        if isinstance(other, DynamicCIMObject):
            if self._uri and other._uri:
                return self._uri == other._uri
            # With one mRID missing, field equality below is False anyway.
            if self.mRID and other.mRID:  # pragma: no mutate
                return self.mRID == other.mRID
        return super().__eq__(other)

    def _field_values(self) -> dict[str, Any]:
        """Every field value, declared or extra, by field name."""
        return {**self.__dict__, **(self.__pydantic_extra__ or {})}

    def __getattr__(self, item: str) -> Any:
        if item.startswith("_"):
            # Pydantic resolves the private attributes, and refuses the rest.
            return super().__getattr__(item)

        found = _find_field(self._field_values(), item)
        if found is not _MISSING:
            # Returned through `_fresh`: the name read here is not the field's
            # own, so `__getattribute__` could not check its expiry.
            return self._fresh(*found)

        # Fall back to an empty, attachable reverse-relationship collection if the
        # ontology defines one (e.g. `cn.measurements` before any measurement exists).
        if self._repo is not None and self._uri is not None:
            collection = self._repo._resolve_empty_collection(
                self._type_iri() or type(self).__name__, self._uri, item
            )
            if collection is not None:
                return collection

        raise AttributeError(
            f"'{self.__class__.__name__}' object has no attribute '{item}'"
        )

    def __repr__(self) -> str:
        # Read the stored values directly: a repr must never refetch, and must
        # still work on an object the store has deleted. Field lookup ignores
        # case, so the spelling of `name` is invisible.
        found = _find_field(self._field_values(), "name")
        name = None if found is _MISSING else found[1]  # pragma: no mutate
        identifier = self._field_values().get("mRID") or name or self._uri
        return f"{self.__class__.__name__}(mRID={identifier!r})"


class _ByClass(dict):
    """A cache keyed by class IRI that also answers to a unique local name.

    ``cache["ACLineSegment"]`` finds the model of the one ``ACLineSegment``
    there is, so code that names a class by its local name keeps working. When
    two classes share the name, the name alone is not an answer: it is a
    KeyError, not a guess.
    """

    def __missing__(self, key: str) -> Any:
        matches = [known for known in self if local_name(known) == key]
        if len(matches) == 1:
            return self[matches[0]]
        if matches:
            raise KeyError(
                f"{key!r} names more than one class: {', '.join(sorted(matches))}"
            )
        raise KeyError(key)


class DynamicModelFactory:
    """Factory creating and caching dynamic Pydantic models for CIM classes.

    As instances are loaded, discovered fields expand the model dynamically so that
    instances conform to type schemas while handling incomplete ontology definitions.

    Everything is keyed by class IRI where one is known, and by the bare class
    name otherwise. A model's ``__name__`` is always the local name.
    """

    def __init__(self) -> None:
        self.cache: dict[str, type[DynamicCIMObject]] = _ByClass()
        self.known_fields: dict[str, dict[str, type]] = _ByClass()
        self.ontology_fields: dict[str, frozenset[str]] = _ByClass()
        self.field_predicates: dict[str, dict[str, tuple[str, ...]]] = _ByClass()
        self.ontology_only_field_names: dict[str, set[str]] = _ByClass()

    def get_or_create_ontology_only(
        self,
        class_name: str,
        ontology_fields: dict[str, type],
        class_iri: str | None = None,
        field_predicates: dict[str, tuple[str, ...]] | None = None,
    ) -> type[DynamicCIMObject]:
        """Get/create the model for `class_name`, stamping its strict ontology fields.

        Unlike `get_or_create`, the resulting model's `_ontology_fields` marker is
        derived only from `ontology_fields`, never from graph-discovered fields, so
        creation/modification can be validated strictly against the ontology.
        """
        model = self.get_or_create(
            class_name,
            ontology_fields,
            ontology_field_names=frozenset(ontology_fields),
            class_iri=class_iri,
        )
        self.stamp_ontology_fields(
            class_name, ontology_fields, class_iri, field_predicates
        )
        return model

    def stamp_ontology_fields(
        self,
        class_name: str,
        field_names: Iterable[str],
        class_iri: str | None = None,
        field_predicates: dict[str, tuple[str, ...]] | None = None,
    ) -> None:
        """Record the fields the ontology declares for `class_name`, plus mRID.

        Creation and modification are validated against exactly these, so they
        must never include a field that was only discovered in the data.
        `field_predicates` says which predicates each field can mean.
        """
        key = class_iri or class_name
        fields = frozenset(field_names) | {"mRID"}
        self.ontology_fields[key] = fields
        self.cache[key]._ontology_fields = fields
        if field_predicates is not None:
            self.field_predicates[key] = field_predicates
            self.cache[key]._field_predicates = field_predicates

    def get_or_create(
        self,
        class_name: str,
        fields: dict[str, type],
        ontology_field_names: frozenset[str] | None = None,
        class_iri: str | None = None,
    ) -> type[DynamicCIMObject]:
        """Get an existing Pydantic model for `class_name` or create/augment one.

        Parameters
        ----------
        class_name : str
            The name of the CIM class (e.g. `ACLineSegment`, `Terminal`).
        fields : dict[str, type]
            Dictionary mapping property field names to Python types.
        ontology_field_names : frozenset[str] | None
            Field names among `fields` whose type is sourced from the ontology
            (RDFS domain/range), as opposed to raw graph-value discovery. These
            fields are never retyped once known, unlike discovered fields which
            may be safely widened from `int` to `float`.
        class_iri : str | None
            The class's IRI. Two classes with one local name in different
            namespaces get a model each when it is given.

        Returns
        -------
        type[DynamicCIMObject]
            The generated Pydantic model class.
        """
        key = class_iri or class_name
        known = self.known_fields.setdefault(key, {})
        ontology_only = self.ontology_only_field_names.setdefault(key, set())
        ontology_only.update(ontology_field_names or ())

        added = {name: kind for name, kind in fields.items() if name not in known}
        # A discovered int field seen holding a float widens; an ontology one
        # never changes type.
        widened = {
            name: float
            for name, kind in fields.items()
            if known.get(name) is int and kind is float and name not in ontology_only
        }
        if key in self.cache and not added and not widened:
            return self.cache[key]

        discovered = sorted(
            name
            for name, kind in added.items()
            if name not in ontology_only and kind is not Any
        )
        if discovered:
            logger.warning(
                "Model '{class_name}' has field(s) discovered from graph data, "
                "not declared in the ontology: {fields}",
                class_name=class_name,
                fields=discovered,
            )

        known.update(added)
        known.update(widened)
        model = create_model(
            class_name,
            __base__=DynamicCIMObject,
            **{name: (kind | None, None) for name, kind in known.items()},
        )
        model._class_iri = class_iri
        self.cache[key] = model
        logger.trace("Built model {} with fields {}", class_name, sorted(known))
        return model
