"""Backward compatibility module re-exporting CIM loader components."""

from p_swamp.cim.constants import (
    RDF_TYPE,
    RDFS_DOMAIN,
    RDFS_RANGE,
    RDFS_SUBCLASS_OF,
    XSD_TYPE_MAP,
)
from p_swamp.cim.lazy import LazyList, LazyObject
from p_swamp.cim.models import DynamicCIMObject, DynamicModelFactory
from p_swamp.cim.repository import CIMRepository, debug_object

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


















