"""CIM dynamic loader and lazy object graph mapper."""

import os
from typing import TYPE_CHECKING, Any

from lazycim.cache import CachePolicy, ObjectDeletedError
from lazycim.changes import ChangeStatus
from lazycim.constants import (
    RDF_TYPE,
    RDFS_DOMAIN,
    RDFS_RANGE,
    RDFS_SUBCLASS_OF,
    XSD_TYPE_MAP,
)
from lazycim.debug import debug_object
from lazycim.export import ProfileIndex
from lazycim.expressions import F
from lazycim.extensions import CollectionContext
from lazycim.graphs import GraphLayout, NamedGraphWarning, UnownedPredicateError
from lazycim.lazy import CIMClass, CIMField, LazyGraphClasses, LazyList, LazyObject
from lazycim.models import DynamicCIMObject, DynamicModelFactory
from lazycim.namespaces import (
    AmbiguousNameError,
    NamespaceAlias,
    NamespaceAliasWarning,
    NamespaceInfo,
    NamespaceView,
    NamespaceWarning,
)
from lazycim.probe import ChangeToken
from lazycim.query import CIMQuery
from lazycim.repository import CIMRepository

from .backend import GraphBackendModel, SparqlJsonResult

if TYPE_CHECKING:
    from .backends.fuseki import FusekiBackend
    from .backends.graphdb import GraphDBBackend
    from .backends.kgraphpy import KGraphPyBackend
    from .backends.memory import InMemoryGraphBackend
    from .backends.oxigraph import OxigraphBackend
    from .backends.oxigraph_server import OxigraphServerBackend

L = LazyGraphClasses()

# Backends are resolved on first attribute access rather than at import time, so
# that `import lazycim` needs neither `requests` nor `kgraphpy`. Each entry maps
# the public name to its module and the extra that provides its dependencies;
# `None` marks a backend that needs no extra and so is always available.
_LAZY_BACKENDS: dict[str, tuple[str, str | None]] = {
    "FusekiBackend": ("lazycim.backends.fuseki", "fuseki"),
    "GraphDBBackend": ("lazycim.backends.graphdb", "graphdb"),
    "InMemoryGraphBackend": ("lazycim.backends.memory", None),
    "KGraphPyBackend": ("lazycim.backends.kgraphpy", "kgraphpy"),
    "OxigraphBackend": ("lazycim.backends.oxigraph", "oxigraph"),
    "OxigraphServerBackend": ("lazycim.backends.oxigraph_server", "oxigraph"),
}

# Renamed backends: old name -> new name. Kept working but not cached, so every
# access re-emits the DeprecationWarning instead of only warning once.
_DEPRECATED_BACKEND_ALIASES: dict[str, str] = {
    "RdflibGraphBackend": "KGraphPyBackend",
}


def __getattr__(name: str) -> Any:
    """Resolve backend classes on demand (PEP 562)."""
    if name in _DEPRECATED_BACKEND_ALIASES:
        real_name = _DEPRECATED_BACKEND_ALIASES[name]
        import warnings

        warnings.warn(
            f"{name} is deprecated, use {real_name} instead.",
            DeprecationWarning,
            skip_file_prefixes=(os.path.dirname(__file__),),
        )
        return __getattr__(real_name)

    try:
        module_name, extra = _LAZY_BACKENDS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None

    from importlib import import_module

    try:
        module = import_module(module_name)
    except ImportError as error:
        if extra is None:
            # Nothing optional to install: this backend runs on the core
            # dependencies, so the real error is the useful one.
            raise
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
    "AmbiguousNameError",
    "CIMClass",
    "CIMField",
    "CIMQuery",
    "CIMRepository",
    "CachePolicy",
    "ChangeStatus",
    "ChangeToken",
    "CollectionContext",
    "DynamicCIMObject",
    "DynamicModelFactory",
    "F",
    "FusekiBackend",
    "GraphBackendModel",
    "GraphDBBackend",
    "GraphLayout",
    "InMemoryGraphBackend",
    "KGraphPyBackend",
    "L",
    "LazyGraphClasses",
    "LazyList",
    "LazyObject",
    "NamedGraphWarning",
    "NamespaceAlias",
    "NamespaceAliasWarning",
    "NamespaceInfo",
    "NamespaceView",
    "NamespaceWarning",
    "ObjectDeletedError",
    "OxigraphBackend",
    "OxigraphServerBackend",
    "ProfileIndex",
    "SparqlJsonResult",
    "UnownedPredicateError",
    "debug_object",
]
