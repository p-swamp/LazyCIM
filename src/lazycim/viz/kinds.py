"""Kinds of drawing, by name: what ``viz.draw(kind=...)`` can draw.

A kind is a function that turns a graph and its layout into a
:class:`~lazycim.viz.scene.Scene`, registered under a name with the defaults
that suit it. ``"topology"`` and ``"sld"`` come built in; register another with
:func:`register_kind` and it is drawn like them, by :func:`lazycim.viz.draw`,
:meth:`CIMQuery.draw <lazycim.query.CIMQuery.draw>` and every
:class:`~lazycim.viz.figure.Figure` method.

Examples
--------
>>> from lazycim.viz.kinds import kinds
>>> kinds()
['sld', 'topology']
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections.abc import Callable
from dataclasses import dataclass
from typing import Any

from lazycim.viz.scene import Scene

__all__ = ["DrawingKind", "get_kind", "kinds", "register_kind", "unregister_kind"]

#: The kinds LazyCIM registers itself; they cannot be unregistered.
_BUILT_IN = frozenset({"topology", "sld"})

#: Builds a scene: ``build(graph, layout, *, style, overlays, labels, overlap,
#: title, legend, attachments)``.
Builder = Callable[..., Scene]


@dataclass(frozen=True)
class DrawingKind:
    """A kind of drawing and the defaults it brings.

    Attributes
    ----------
    name : str
        What ``kind=`` calls it.
    build : Callable[..., Scene]
        Turns a graph and a layout into a scene.
    labels : str
        What gets a label when ``labels=`` is not given: ``"stations"``,
        ``"nodes"`` or ``"none"``.
    method : str
        The automatic layout ``layout="auto"`` means for this kind.
    snap_to_grid : bool
        Whether an automatic stress layout is snapped to whole grid cells, so
        the nodes line up in rows and columns.
    switches : bool | None
        Whether switches are drawn when ``switches=`` is not given; ``None``
        draws them only at connectivity-node level. ``False`` means the kind
        never draws them.
    check : Callable | None
        Takes what ``build`` takes and raises if it cannot be drawn, without
        drawing it. :func:`~lazycim.viz.draw` calls it at once, so a mistake is
        reported where it was made, not when the figure is first shown.
    levels : tuple[str, ...] | None
        The levels it can draw, finest first; ``level="auto"`` takes the finest
        of them the model has. ``None`` means any.
    """

    name: str
    build: Builder
    labels: str = "stations"
    method: str = "auto"
    snap_to_grid: bool = False
    switches: bool | None = None
    check: Callable[..., None] | None = None
    levels: tuple[str, ...] | None = None


_KINDS: dict[str, DrawingKind] = {}


def _same_function(a: Builder, b: Builder) -> bool:
    """Whether two builders are one definition, run again (as a notebook cell is)."""
    return (getattr(a, "__module__", None), getattr(a, "__qualname__", None)) == (
        getattr(b, "__module__", None),
        getattr(b, "__qualname__", None),
    )


def register_kind(
    name: str, *, replace: bool = False, **defaults: Any
) -> Callable[[Builder], Builder]:
    """Register a function that builds a scene as a kind of drawing.

    Registering the same function again, as running a notebook cell twice
    does, replaces the earlier registration.

    Parameters
    ----------
    name : str
        What ``kind=`` will call it.
    replace : bool
        Put this function in place of a different one already registered under
        the name.
    **defaults
        Any of the :class:`DrawingKind` attributes other than ``name`` and
        ``build``.

    Raises
    ------
    ValueError
        When another function is registered under the name and ``replace`` is
        not set, or the name is a built-in kind.

    Examples
    --------
    >>> from lazycim.viz import register_kind, unregister_kind
    >>> from lazycim.viz.topology import build_topology_scene
    >>> @register_kind("bare", labels="none")
    ... def build_bare(graph, layout, **options):
    ...     return build_topology_scene(graph, layout, **{**options, "legend": False})
    >>> unregister_kind("bare")
    """

    def register(build: Builder) -> Builder:
        current = _KINDS.get(name)
        if current is not None and not _same_function(current.build, build):
            if name in _BUILT_IN:
                raise ValueError(
                    f"{name!r} is a kind built in to LazyCIM; pick another name."
                )
            if not replace:
                raise ValueError(
                    f"A kind of drawing named {name!r} is already registered; pass "
                    "replace=True to put this one in its place."
                )
        _KINDS[name] = DrawingKind(name, build, **defaults)
        return build

    return register


def unregister_kind(name: str) -> None:
    """Remove a kind of drawing registered with :func:`register_kind`.

    Raises
    ------
    ValueError
        For a built-in kind, or a name nothing is registered under; the message
        lists the kinds.
    """
    _load_builtins()
    if name in _BUILT_IN:
        raise ValueError(f"{name!r} is built in to LazyCIM and cannot be removed.")
    if name not in _KINDS:
        raise ValueError(f"No kind of drawing is named {name!r}; there are {kinds()}.")
    del _KINDS[name]


def get_kind(name: str) -> DrawingKind:
    """The kind of drawing registered under a name.

    Raises
    ------
    ValueError
        For a name nothing is registered under; the message lists the kinds.
    """
    _load_builtins()
    try:
        return _KINDS[name]
    except KeyError:
        raise ValueError(
            f"Unknown kind of drawing {name!r}; use one of {kinds()}."
        ) from None


def kinds() -> list[str]:
    """The names of the kinds of drawing, in order."""
    _load_builtins()
    return sorted(_KINDS)


def _load_builtins() -> None:
    """Import the modules that register the built-in kinds."""
    import lazycim.viz.sld.builder
    import lazycim.viz.topology  # noqa: F401
