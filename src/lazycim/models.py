"""Dynamic Pydantic models and model factory for CIM graph objects."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, ClassVar

from loguru import logger
from pydantic import BaseModel, ConfigDict, PrivateAttr, create_model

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

    An exact case-insensitive match wins, then a singular or plural form
    (``Terminal`` for ``Terminals`` and back), then an alias such as ``x``
    for ``xPosition``.
    """
    wanted = name.lower()
    candidates = [(key.lower(), value) for key, value in fields.items()]

    for key, value in candidates:
        if key == wanted:
            return value
    for key, value in candidates:
        if wanted in (f"{key}s", f"{key}es") or key in (f"{wanted}s", f"{wanted}es"):
            return value
    for target in _ALIASES.get(wanted, ()):
        for key, value in candidates:
            if key == target:
                return value
    return _MISSING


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

    # Which resource this object is, and the repository tracking its changes.
    # Private attributes are set up by both __init__ and model_validate.
    _repo: CIMRepository | None = PrivateAttr(default=None)
    _uri: str | None = PrivateAttr(default=None)
    _rdf_type: str | None = PrivateAttr(default=None)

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

        old_value = getattr(self, name, None) if repo is not None else None
        super().__setattr__(name, value)
        if repo is not None:
            repo._record_modification(self, name, old_value, value)

    def delete(self) -> None:
        """Mark this object for deletion; takes effect on the next `repo.commit()`."""
        if self._repo is None:
            raise ValueError("Object is not attached to a repository.")
        self._repo.delete(self)

    def __getattribute__(self, name: str) -> Any:
        value = object.__getattribute__(self, name)
        if value is not None or name.startswith("_") or not name[:1].isupper():
            return value

        repo: CIMRepository | None = self._repo
        uri = self._uri
        if repo is None or uri is None:
            return value

        collection = repo._resolve_empty_collection(type(self).__name__, uri, name)
        return value if collection is None else collection

    @property
    def uri(self) -> str | None:
        """Return the RDF URI of this CIM entity."""
        return self._uri

    @property
    def repo(self) -> CIMRepository | None:
        """Return the repository associated with this entity."""
        return self._repo

    def refresh(self) -> DynamicCIMObject:
        """Re-query and refresh this object from the repository database.

        Returns
        -------
        DynamicCIMObject
            The refreshed object.
        """
        if self._repo is None:
            return self
        if self.mRID:
            return self._repo.from_mRID(self.mRID)
        if self._uri:
            return self._repo.from_uri(self._uri)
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

        value = _find_field(self._field_values(), item)
        if value is not _MISSING:
            return value

        # Fall back to an empty, attachable reverse-relationship collection if the
        # ontology defines one (e.g. `cn.measurements` before any measurement exists).
        if self._repo is not None and self._uri is not None:
            collection = self._repo._resolve_empty_collection(
                type(self).__name__, self._uri, item
            )
            if collection is not None:
                return collection

        raise AttributeError(
            f"'{self.__class__.__name__}' object has no attribute '{item}'"
        )

    def __repr__(self) -> str:
        # Field lookup ignores case, so the spelling of `name` is invisible.
        identifier = (
            self.mRID or getattr(self, "name", None) or self._uri
        )  # pragma: no mutate
        return f"{self.__class__.__name__}(mRID={identifier!r})"


class DynamicModelFactory:
    """Factory creating and caching dynamic Pydantic models for CIM classes.

    As instances are loaded, discovered fields expand the model dynamically so that
    instances conform to type schemas while handling incomplete ontology definitions.
    """

    def __init__(self) -> None:
        self.cache: dict[str, type[DynamicCIMObject]] = {}
        self.known_fields: dict[str, dict[str, type]] = {}
        self.ontology_fields: dict[str, frozenset[str]] = {}
        self.ontology_only_field_names: dict[str, set[str]] = {}

    def get_or_create_ontology_only(
        self,
        class_name: str,
        ontology_fields: dict[str, type],
    ) -> type[DynamicCIMObject]:
        """Get/create the model for `class_name`, stamping its strict ontology fields.

        Unlike `get_or_create`, the resulting model's `_ontology_fields` marker is
        derived only from `ontology_fields`, never from graph-discovered fields, so
        creation/modification can be validated strictly against the ontology.
        """
        model = self.get_or_create(
            class_name, ontology_fields, ontology_field_names=frozenset(ontology_fields)
        )
        self.stamp_ontology_fields(class_name, ontology_fields)
        return model

    def stamp_ontology_fields(
        self, class_name: str, field_names: Iterable[str]
    ) -> None:
        """Record the fields the ontology declares for `class_name`, plus mRID.

        Creation and modification are validated against exactly these, so they
        must never include a field that was only discovered in the data.
        """
        fields = frozenset(field_names) | {"mRID"}
        self.ontology_fields[class_name] = fields
        self.cache[class_name]._ontology_fields = fields

    def get_or_create(
        self,
        class_name: str,
        fields: dict[str, type],
        ontology_field_names: frozenset[str] | None = None,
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

        Returns
        -------
        type[DynamicCIMObject]
            The generated Pydantic model class.
        """
        known = self.known_fields.setdefault(class_name, {})
        ontology_only = self.ontology_only_field_names.setdefault(class_name, set())
        ontology_only.update(ontology_field_names or ())

        added = {name: kind for name, kind in fields.items() if name not in known}
        # A discovered int field seen holding a float widens; an ontology one
        # never changes type.
        widened = {
            name: float
            for name, kind in fields.items()
            if known.get(name) is int and kind is float and name not in ontology_only
        }
        if class_name in self.cache and not added and not widened:
            return self.cache[class_name]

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
        self.cache[class_name] = model
        logger.trace("Built model {} with fields {}", class_name, sorted(known))
        return model
