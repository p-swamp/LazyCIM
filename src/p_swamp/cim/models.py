"""Dynamic Pydantic models and model factory for CIM graph objects."""

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from loguru import logger
from pydantic import BaseModel, ConfigDict, create_model

from p_swamp.cim.lazy import LazyObject

if TYPE_CHECKING:
    from p_swamp.cim.repository import CIMRepository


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

    mRID: str | None = None

    def __init__(self, **data: Any) -> None:
        super().__init__(**data)
        object.__setattr__(self, "_repo", None)
        object.__setattr__(self, "_uri", None)

    def __setattr__(self, name: str, value: Any) -> None:
        if name in ("_repo", "_uri"):
            object.__setattr__(self, name, value)
        else:
            super().__setattr__(name, value)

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
        if item in ("_repo", "_uri"):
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

    def get_or_create(
        self,
        class_name: str,
        fields: dict[str, type],
    ) -> type[DynamicCIMObject]:
        """Get an existing Pydantic model for `class_name` or create/augment one.

        Parameters
        ----------
        class_name : str
            The name of the CIM class (e.g. `ACLineSegment`, `Terminal`).
        fields : dict[str, type]
            Dictionary mapping property field names to Python types.

        Returns
        -------
        type[DynamicCIMObject]
            The generated Pydantic model class.
        """
        known = self.known_fields.setdefault(class_name, {})
        new_fields = {k: v for k, v in fields.items() if k not in known}

        if class_name in self.cache and not new_fields:
            logger.trace(
                "Dynamic model cache hit for {class_name} with {field_count} known fields",
                class_name=class_name,
                field_count=len(known),
            )
            return self.cache[class_name]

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

        known.update(fields)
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
