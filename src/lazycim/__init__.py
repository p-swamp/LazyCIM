"""CIM dynamic loader and lazy object graph mapper."""

from p_swamp.cim.changes import ChangeStatus
from p_swamp.cim.constants import (
    RDF_TYPE,
    RDFS_DOMAIN,
    RDFS_RANGE,
    RDFS_SUBCLASS_OF,
    XSD_TYPE_MAP,
)
from p_swamp.cim.expressions import F
from p_swamp.cim.lazy import CIMClass, LazyGraphClasses, LazyList, LazyObject
from p_swamp.cim.models import DynamicCIMObject, DynamicModelFactory
from p_swamp.cim.query import CIMQuery
from p_swamp.cim.repository import CIMRepository, debug_object

from .backend import GraphBackendModel, SparqlJsonResult
from .backends.graphdb import GraphDBBackend
from .backends.rdflib import RdflibGraphBackend

L = LazyGraphClasses()

__all__ = [
    "RDFS_DOMAIN",
    "RDFS_RANGE",
    "RDFS_SUBCLASS_OF",
    "RDF_TYPE",
    "XSD_TYPE_MAP",
    "CIMClass",
    "CIMQuery",
    "CIMRepository",
    "ChangeStatus",
    "DynamicCIMObject",
    "DynamicModelFactory",
    "F",
    "GraphBackendModel",
    "GraphDBBackend",
    "L",
    "LazyGraphClasses",
    "LazyList",
    "LazyObject",
    "RdflibGraphBackend",
    "SparqlJsonResult",
    "debug_object",
]
