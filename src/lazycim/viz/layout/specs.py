"""What ``layout=`` accepts, and how each choice becomes positions.

A layout is chosen by name (``"stress"``, ``"geographic"``, ...), by a spec
that carries its options (``geographic(projection="mercator")``,
``diagram("Overview")``, ``radial(root=...)``), by a :class:`Layout`, or by the
path of a sidecar a :class:`Layout` was saved to. Whatever is given, nodes it
has no position for are placed among those it has.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from dataclasses import dataclass
from os import PathLike
from pathlib import Path
from typing import TYPE_CHECKING, Any, Protocol

from loguru import logger

from lazycim.viz.graph import GridGraph
from lazycim.viz.layout.core import Layout

if TYPE_CHECKING:
    from lazycim.repository import CIMRepository
    from lazycim.viz.kinds import DrawingKind
    from lazycim.viz.layout.dl import DiagramInfo

__all__ = [
    "LAYOUT_NAMES",
    "LayoutSpec",
    "diagram",
    "diagrams",
    "geographic",
    "radial",
    "resolve_layout",
]

#: The layouts that are named by a string. ``"auto"`` is the kind's own choice:
#: ``"radial"`` for a forest and ``"stress"`` otherwise for a topology,
#: ``"stress"`` snapped to a grid for a single-line diagram.
AUTOMATIC: tuple[str, ...] = ("auto", "stress", "radial", "layered")
LAYOUT_NAMES: tuple[str, ...] = (*AUTOMATIC, "geographic", "diagram")


class LayoutSpec(Protocol):
    """Anything that can place a graph: what ``layout=`` takes besides a name."""

    def place(
        self,
        graph: GridGraph,
        repository: CIMRepository | None,
        *,
        kind: DrawingKind,
        seed: int,
    ) -> Layout:
        """Positions for every node of the graph."""
        ...


def _method(kind: DrawingKind, method: str) -> str:
    """The automatic method to run: the kind's own for ``"auto"``, snapped if it wants."""
    chosen = kind.method if method == "auto" else method
    return "grid" if kind.snap_to_grid and chosen == "stress" else chosen


@dataclass(frozen=True)
class _Automatic:
    """An automatic layout; ``root`` is the centre of a radial one."""

    method: str = "auto"
    root: str | None = None

    def place(
        self,
        graph: GridGraph,
        repository: CIMRepository | None,
        *,
        kind: DrawingKind,
        seed: int,
    ) -> Layout:
        from lazycim.viz.layout.auto import auto_layout

        return auto_layout(graph, _method(kind, self.method), root=self.root, seed=seed)


@dataclass(frozen=True)
class _Given:
    """Positions given by hand or read from a sidecar; the rest are filled in."""

    layout: Layout

    def place(
        self,
        graph: GridGraph,
        repository: CIMRepository | None,
        *,
        kind: DrawingKind,
        seed: int,
    ) -> Layout:
        from lazycim.viz.layout.auto import complete_layout

        return complete_layout(
            graph, self.layout, method=_method(kind, "auto"), seed=seed
        )


class _FromModel:
    """A layout read from the model, with the nodes it misses placed among the rest."""

    #: How the layout is called in messages.
    label = ""

    def read(self, repository: CIMRepository, graph: GridGraph) -> Layout:
        raise NotImplementedError  # pragma: no cover

    def place(
        self,
        graph: GridGraph,
        repository: CIMRepository | None,
        *,
        kind: DrawingKind,
        seed: int,
    ) -> Layout:
        from lazycim.viz.layout.auto import complete_layout

        if repository is None:
            raise ValueError(
                f"A {self.label} layout reads the model, so it needs the "
                "repository, not a bare graph."
            )
        found = self.read(repository, graph)
        if len(found) == 0:
            logger.warning(
                "The model has no {} positions for these nodes; using an automatic layout",
                self.label,
            )
            return _Automatic().place(graph, repository, kind=kind, seed=seed)
        return complete_layout(graph, found, method="auto", seed=seed)


@dataclass(frozen=True)
class _Geographic(_FromModel):
    projection: Any = "auto"
    center: tuple[float, float] | None = None
    parallels: tuple[float, float] | None = None
    label = "geographic"

    def __post_init__(self) -> None:
        from lazycim.viz.layout.projection import Projection

        if self.projection != "auto":
            Projection.of(self.projection)  # refuses what cannot be drawn, at once

    def read(self, repository: CIMRepository, graph: GridGraph) -> Layout:
        from lazycim.viz.layout.geo import geo_layout

        return geo_layout(
            repository,
            graph,
            projection=self.projection,
            center=self.center,
            parallels=self.parallels,
        )


@dataclass(frozen=True)
class _Diagram(_FromModel):
    name: str | None = None
    label = "diagram"

    def read(self, repository: CIMRepository, graph: GridGraph) -> Layout:
        from lazycim.viz.layout.dl import dl_layout

        return dl_layout(repository, graph, self.name)


def geographic(
    projection: Any = "auto",
    *,
    center: tuple[float, float] | None = None,
    parallels: tuple[float, float] | None = None,
) -> LayoutSpec:
    """Place nodes on the coordinates in the model (the GL profile).

    Parameters
    ----------
    projection : str
        One of :data:`~lazycim.viz.layout.projection.PROJECTIONS`:
        ``"equirectangular"``, ``"mercator"``, ``"lambert"``,
        ``"transverse_mercator"``, ``"utm"`` or ``"native"``. ``"auto"``, the
        default, projects longitude and latitude equirectangular and draws
        positions already on a plane as they are. With the ``geo`` extra
        (pyproj), any coordinate system it knows: ``"EPSG:3035"``, a
        ``pyproj.CRS``.
    center : tuple[float, float], optional
        ``(longitude, latitude)`` to centre the projection on; the middle of the
        grid by default.
    parallels : tuple[float, float], optional
        Lambert's standard parallels; a sixth of the way into the grid's span of
        latitude by default.

    Raises
    ------
    ValueError
        For an unknown projection.
    """
    return _Geographic(projection, center, parallels)


def diagram(name: str | None = None) -> LayoutSpec:
    """Place nodes where a CIM diagram (the DL profile) draws them.

    Parameters
    ----------
    name : str | None
        The diagram's name or mRID; see :func:`diagrams`. ``None`` takes the
        one that shows most of the graph.
    """
    return _Diagram(name)


def radial(root: Any = None) -> LayoutSpec:
    """A tree grown outward from a root, one ring per hop.

    Parameters
    ----------
    root : str | object | None
        The node or container at the centre, by mRID or as an object. ``None``
        takes the busiest node at the highest voltage.
    """
    if root is not None and not isinstance(root, str):
        from lazycim.viz.select import _identifiers

        (root,) = _identifiers([root])
    return _Automatic("radial", root)


def diagrams(repository: CIMRepository) -> list[DiagramInfo]:
    """The CIM diagrams a model carries, to name one in :func:`diagram`."""
    from lazycim.viz.layout.dl import list_diagrams

    return list_diagrams(repository)


def resolve_layout(layout: Any) -> LayoutSpec:
    """The spec behind whatever ``layout=`` was given.

    Raises
    ------
    ValueError
        For a name that is not a layout and not a file.
    TypeError
        For something that is none of a name, a spec, a layout or a path.
    """
    if isinstance(layout, Layout):
        return _Given(layout)
    if isinstance(layout, str) and layout in AUTOMATIC:
        return _Automatic(layout)
    if layout == "geographic":
        return _Geographic()
    if layout == "diagram":
        return _Diagram()
    if isinstance(layout, str) and not Path(layout).suffix:
        raise ValueError(
            f"Unknown layout {layout!r}; use one of {LAYOUT_NAMES}, a Layout, or "
            "the path of a layout file."
        )
    if isinstance(layout, str | PathLike):
        return _Given(Layout.load(Path(layout)))
    if callable(getattr(layout, "place", None)):
        return layout
    raise TypeError(
        f"layout must be a name, a spec, a Layout or a file path, got {layout!r}."
    )
