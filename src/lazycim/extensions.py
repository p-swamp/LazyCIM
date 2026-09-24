"""User-defined terminal methods on lazy collections.

LazyCIM holds no code for data kept outside the graph, such as a historian's
readings or a Kafka topic. It lets a user attach functions to the collections
that hold a given CIM class instead, so that::

    repo.extend(L.AnalogValues, historic=historic)
    for value in repo.query(L.Analogs).AnalogValues.historic(t0, t1): ...

reads like ``.all()``. What the function returns is up to it.
"""

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import TYPE_CHECKING, Any

if TYPE_CHECKING:
    from lazycim.lazy import CIMClass
    from lazycim.repository import CIMRepository


@dataclass(frozen=True)
class _Extension:
    """One registered method: `fn(ctx, *args, **kwargs)` on `class_name` collections."""

    name: str
    fn: Callable[..., Any]
    class_name: str
    accepts_filters: bool


class ExtensionRegistry:
    """The methods a repository's users attached to its collections, by element class."""

    def __init__(self, repo: CIMRepository) -> None:
        self._repo = repo
        self._by_class: dict[str, dict[str, _Extension]] = {}
        #: Every registered name, whatever the class: the cheap first check that
        #: keeps attribute lookup free when nothing is registered.
        self.names: set[str] = set()

    def register(
        self,
        cim_class: CIMClass,
        methods: dict[str, Callable[..., Any]],
        *,
        accepts_filters: bool = False,
    ) -> None:
        """Attach `methods` to every collection of `cim_class` (or a subclass)."""
        reserved = _reserved_names()
        for name, fn in methods.items():
            if name.startswith("_"):
                raise ValueError(f"Extension names cannot be private: {name!r}.")
            if name in reserved:
                raise ValueError(
                    f"{name!r} is a built-in collection method and cannot be replaced."
                )
            if not callable(fn):
                raise TypeError(f"Extension {name!r} must be callable, got {fn!r}.")

        registered = self._by_class.setdefault(cim_class.class_name, {})
        for name, fn in methods.items():
            registered[name] = _Extension(
                name, fn, cim_class.class_name, accepts_filters
            )
            self.names.add(name)


def _reserved_names() -> frozenset[str]:
    """Public attributes of the collection types, read off the classes themselves."""
    from lazycim.lazy import LazyList
    from lazycim.query import CIMQuery

    return frozenset(
        name
        for cls in (LazyList, CIMQuery)
        for name in dir(cls)
        if not name.startswith("_")
    )


__all__ = ["ExtensionRegistry"]
