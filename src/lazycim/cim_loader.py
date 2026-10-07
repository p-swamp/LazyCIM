"""Backward compatibility module re-exporting CIM loader components."""

from lazycim.constants import (
    RDF_TYPE,
    RDFS_DOMAIN,
    RDFS_RANGE,
    RDFS_SUBCLASS_OF,
    XSD_TYPE_MAP,
)
from lazycim.debug import debug_object
from lazycim.lazy import LazyList, LazyObject
from lazycim.models import DynamicCIMObject, DynamicModelFactory
from lazycim.repository import CIMRepository

__all__ = [  # noqa: RUF022
    "CIMRepository",
    "DynamicCIMObject",
    "DynamicModelFactory",
    "LazyList",
    "LazyObject",
    "RDF_TYPE",
    "RDFS_DOMAIN",
    "RDFS_RANGE",
    "RDFS_SUBCLASS_OF",
    "XSD_TYPE_MAP",
    "debug_object",
]
