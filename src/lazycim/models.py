"""Dynamic Pydantic models and model factory for CIM graph objects."""

from __future__ import annotations

from collections.abc import Iterable
from typing import TYPE_CHECKING, Any, ClassVar

from loguru import logger
from pydantic import BaseModel, ConfigDict, create_model

from lazycim.lazy import LazyObject

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository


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

    mRID: str | None = None

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        object.__setattr__(self, "_repo", None)
        object.__setattr__(self, "_uri", None)
        object.__setattr__(self, "_rdf_type", None)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in ("_repo", "_uri", "_rdf_type"):
            object.__setattr__(self, name, value)
            return

        repo: CIMRepository | None = getattr(self, "_repo", None)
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
        repo: CIMRepository | None = getattr(self, "_repo", None)
        if repo is None:
            raise ValueError("Object is not attached to a repository.")
        repo.delete(self)

    def __getattribute__(self, name: str) -> Any:
        value = object.__getattribute__(self, name)
        if value is not None or name.startswith("_") or not name[:1].isupper():
            return value

        try:
            repo: CIMRepository | None = object.__getattribute__(self, "_repo")
            uri: str | None = object.__getattribute__(self, "_uri")
        except AttributeError:
            return value
        if repo is None or uri is None:
            return value

        collection = repo._resolve_empty_collection(
            type(self).__name__, uri, name, owner_class=type(self).__name__
        )
        return value if collection is None else collection

    @property
    def uri(self) -> str | None:
        """Return the RDF URI of this CIM entity."""
        return getattr(self, "_uri", None)

    @property
    def repo(self) -> CIMRepository | None:
        """Return the repository associated with this entity."""
        return getattr(self, "_repo", None)

    def refresh(self) -> DynamicCIMObject:
        """Re-query and refresh this object from the repository database.

        Returns
        -------
        DynamicCIMObject
            The refreshed object.
        """
        repo: CIMRepository | None = getattr(self, "_repo", None)
        if repo is None:
            return self
        if self.mRID:
            return repo.from_mRID(self.mRID)
        uri: str | None = getattr(self, "_uri", None)
        if uri:
            return repo.from_uri(uri)
        return self

    def __eq__(self, other: object) -> bool:
        if isinstance(other, LazyObject):
            return other == self
        if isinstance(other, DynamicCIMObject):
            s_uri = getattr(self, "_uri", None)
            o_uri = getattr(other, "_uri", None)
            if s_uri and o_uri:
                return s_uri == o_uri
            if self.mRID and other.mRID:
                return self.mRID == other.mRID
        return super().__eq__(other)

    def __getattr__(self, item: str) -> Any:
        if item in ("_repo", "_uri", "_rdf_type"):
            try:
                return object.__getattribute__(self, item)
            except AttributeError:
                return None

        if item.startswith("_"):
            raise AttributeError(item)

        item_lower = item.lower()

        # 1. Check case-insensitive match in __dict__ or extra fields
        all_fields: dict[str, Any] = {}
        if hasattr(self, "__dict__"):
            all_fields.update(self.__dict__)
        if hasattr(self, "__pydantic_extra__") and self.__pydantic_extra__:
            all_fields.update(self.__pydantic_extra__)

        for k, v in all_fields.items():
            if k.lower() == item_lower:
                return v

        # 2. Check plural / singular variations (e.g. Terminal <-> Terminals)
        for k, v in all_fields.items():
            k_lower = k.lower()
            if (
                k_lower == f"{item_lower}s"
                or k_lower == f"{item_lower}es"
                or item_lower == f"{k_lower}s"
                or item_lower == f"{k_lower}es"
            ):
                return v

        # 3. Check common CIM aliases (PositionPoints <-> Points <-> Position, x <-> xPosition, etc.)
        aliases = {
            "x": ["xPosition", "xposition"],
            "y": ["yPosition", "yposition"],
            "z": ["zPosition", "zposition"],
            "seq": ["sequenceNumber", "sequencenumber"],
            "sequence_number": ["sequenceNumber", "sequencenumber"],
            "points": [
                "PositionPoints",
                "positionPoints",
                "PositionPoint",
                "positionPoint",
            ],
            "position": [
                "PositionPoints",
                "positionPoints",
                "PositionPoint",
                "positionPoint",
            ],
            "positions": [
                "PositionPoints",
                "positionPoints",
                "PositionPoint",
                "positionPoint",
            ],
        }
        for alias_target in aliases.get(item_lower, []):
            for k, v in all_fields.items():
                if k.lower() == alias_target.lower():
                    return v

        # 4. Fall back to an empty, attachable reverse-relationship collection if the
        # ontology defines one (e.g. `cn.measurements` before any measurement exists).
        repo: CIMRepository | None = getattr(self, "_repo", None)
        uri: str | None = getattr(self, "_uri", None)
        if repo is not None and uri is not None:
            collection = repo._resolve_empty_collection(type(self).__name__, uri, item)
            if collection is not None:
                return collection

        raise AttributeError(
            f"'{self.__class__.__name__}' object has no attribute '{item}'"
        )

    def __repr__(self) -> str:
        identifier = (
            getattr(self, "mRID", None)
            or getattr(self, "name", None)
            or getattr(self, "_uri", None)
        )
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
        if ontology_field_names:
            ontology_only.update(ontology_field_names)

        new_fields: dict[str, type] = {}
        widened_fields: list[str] = []
        for field_name, field_type in fields.items():
            if field_name not in known:
                new_fields[field_name] = field_type
            elif (
                known[field_name] is not field_type
                and field_name not in ontology_only
                and known[field_name] is int
                and field_type is float
            ):
                new_fields[field_name] = field_type
                widened_fields.append(field_name)

        if class_name in self.cache and not new_fields:
            logger.trace(
                "Dynamic model cache hit for {class_name} with {field_count} known fields",
                class_name=class_name,
                field_count=len(known),
            )
            return self.cache[class_name]

        if widened_fields:
            logger.trace(
                "Widening discovered field(s) on {class_name} from int to float: {fields}",
                class_name=class_name,
                fields=widened_fields,
            )

        discovered_new_fields = sorted(
            name
            for name in set(new_fields) - set(widened_fields) - ontology_only
            if fields[name] is not Any
        )
        if discovered_new_fields:
            logger.warning(
                "Model '{class_name}' has field(s) discovered from graph data, "
                "not declared in the ontology: {fields}",
                class_name=class_name,
                fields=discovered_new_fields,
            )

        if new_fields:
            logger.trace(
                "Expanding dynamic model {class_name} with {new_field_count} new fields from {source}",
                class_name=class_name,
                new_field_count=len(new_fields),
                source="ontology + instance discovery",
            )
        else:
            logger.trace(
                "Creating dynamic model {class_name} from cached schema",
                class_name=class_name,
            )

        known.update(new_fields)
        model_fields = {}
        for field_name, field_type in known.items():
            model_fields[field_name] = (
                field_type | None,
                None,
            )

        model = create_model(
            class_name,
            __base__=DynamicCIMObject,
            **model_fields,
        )

        self.cache[class_name] = model
        logger.trace(
            "Dynamic model created for {class_name} with {field_count} fields",
            class_name=class_name,
            field_count=len(model_fields),
        )
        return model
