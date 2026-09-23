"""CIM dynamic loader and lazy object graph mapper."""

from lazycim.changes import ChangeStatus
from lazycim.constants import (
    RDF_TYPE,
    RDFS_DOMAIN,
    RDFS_RANGE,
    RDFS_SUBCLASS_OF,
    XSD_TYPE_MAP,
)
from lazycim.expressions import F
from lazycim.lazy import CIMClass, LazyGraphClasses, LazyList, LazyObject
from lazycim.models import DynamicCIMObject, DynamicModelFactory
from lazycim.query import CIMQuery
from lazycim.repository import CIMRepository, debug_object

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
