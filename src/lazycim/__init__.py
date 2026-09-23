"""CIM dynamic loader and lazy object graph mapper."""

from typing import TYPE_CHECKING, Any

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

if TYPE_CHECKING:
    from .backends.graphdb import GraphDBBackend
    from .backends.rdflib import RdflibGraphBackend

L = LazyGraphClasses()

# Backends are resolved on first attribute access rather than at import time, so
# that `import lazycim` needs neither `requests` nor `kgraphpy`. Each entry maps
# the public name to its module and the extra that provides its dependencies.
_LAZY_BACKENDS: dict[str, tuple[str, str]] = {
    "GraphDBBackend": ("lazycim.backends.graphdb", "graphdb"),
    "RdflibGraphBackend": ("lazycim.backends.rdflib", "kgraphpy"),
}


def __getattr__(name: str) -> Any:
    """Resolve backend classes on demand (PEP 562)."""
    try:
        module_name, extra = _LAZY_BACKENDS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None

    from importlib import import_module

    try:
        module = import_module(module_name)
    except ImportError as error:
        raise ImportError(
            f"{name} requires the optional '{extra}' dependencies. "
            f"Install them with: pip install 'LazyCIM[{extra}]'"
        ) from error

    value = getattr(module, name)
    globals()[name] = value  # Cache so __getattr__ runs at most once per backend.
    return value


def __dir__() -> list[str]:
    return sorted(__all__)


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
