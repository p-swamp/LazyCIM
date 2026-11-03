"""The finished drawing: what was drawn, where, and what was added on top.

A :class:`Figure` comes from :func:`lazycim.viz.draw`. Its methods add to it,
like a matplotlib axes': each changes the figure in place and returns it, so
calls can be made one by one or chained. The drawing itself is built when it
is needed, by :meth:`Figure.draw`, which saving and showing call for you.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections.abc import Callable, Iterable, Mapping
from dataclasses import replace
from pathlib import Path
from typing import TYPE_CHECKING, Any

from lazycim.viz import overlay as overlays
from lazycim.viz.graph import GridGraph
from lazycim.viz.layout import Layout
from lazycim.viz.scene import Scene
from lazycim.viz.select import Selection, _identifiers

if TYPE_CHECKING:
    from matplotlib.figure import Figure as MplFigure
    from plotly.graph_objects import Figure as PlotlyFigure

    from lazycim.repository import CIMRepository

__all__ = ["Figure"]

#: Every file extension :meth:`Figure.save` writes.
FORMATS: tuple[str, ...] = (".html", ".pdf", ".png", ".svg", ".tex", ".tikz")

#: Builds the scene from the overlays added so far and where things are.
SceneBuilder = Callable[[tuple[overlays.Overlay, ...], Layout], Scene]


class Figure:
    """A drawing, ready to add to, save or show.

    Attributes
    ----------
    graph : GridGraph
        What was drawn, after selection.
    layout : Layout
        Where it was drawn. Edit it with :meth:`Layout.update` (or in place,
        or put another layout here) and the figure is drawn again where it now
        says; save it with :meth:`Layout.save`, and pass it back as
        ``layout=`` to keep a hand-tuned arrangement.

    Examples
    --------
    >>> from lazycim.demo import load_toy
    >>> from lazycim.viz import draw
    >>> figure = draw(load_toy()).highlight("LINE-2").callout("Busy", "LINE-2")
    >>> [p.id for p in figure.scene.of_kind("highlight")]
    ['LINE-2']
    """

    def __init__(
        self,
        graph: GridGraph,
        layout: Layout,
        build: SceneBuilder,
        *,
        repository: CIMRepository | None = None,
    ) -> None:
        self.graph = graph
        self.layout = layout
        self._build = build
        self._repository = repository
        self._overlays: list[overlays.Overlay] = []
        self._scene: Scene | None = None
        self._matplotlib: MplFigure | None = None
        # What the scene was drawn from, to tell when the layout was edited.
        self._drawn_layout: Layout | None = None

    # ------------------------------------------------------
    # Building
    # ------------------------------------------------------

    def draw(self) -> Figure:
        """Build the drawing now: the page, the labels, the legend.

        Saving, showing and :attr:`scene` call it when something changed, so it
        is never needed; call it to settle the drawing at a given moment, for
        example to read ``scene.meta["dropped_labels"]`` before saving. Calling
        it again with nothing added and the layout as it was does nothing.
        """
        if self._scene is None or self.layout != self._drawn_layout:
            self._scene = self._build(tuple(self._overlays), self.layout)
            self._drawn_layout = self.layout.copy()
            self._matplotlib = None
        return self

    @property
    def scene(self) -> Scene:
        """Every primitive on the page, in page coordinates; drawn when needed."""
        self.draw()
        assert self._scene is not None
        return self._scene

    def _add(self, *items: overlays.Overlay) -> Figure:
        self._overlays.extend(items)
        self._scene = None
        self._matplotlib = None
        return self

    def _ids(self, targets: Iterable[Any]) -> list[str]:
        """The ids some targets stand for.

        A target is an mRID, a CIM object, a query or a list of them, or a
        :class:`~lazycim.viz.select.Selection`, which stands for its nodes and
        the branches that run between them.
        """
        found: list[str] = []
        for target in targets:
            if isinstance(target, Selection):
                nodes = target.nodes(self.graph)
                found += sorted(nodes)
                found += sorted(
                    b.id for b in self.graph.branches.values() if set(b.nodes) <= nodes
                )
            else:
                found += _identifiers([target])
        return found

    def _one(self, target: Any) -> str:
        ids = self._ids([target])
        if len(ids) != 1:
            raise ValueError(f"Expected one element, got {len(ids)} from {target!r}.")
        return ids[0]

    def _drawn(self, identifier: str) -> bool:
        """Whether an id stands for something in the drawing: a node, a branch,
        an attachment or a container with nodes in it."""
        return identifier in self.graph.branches or bool(self.graph.resolve(identifier))

    def _warn_missing(
        self,
        method: str,
        ids: Iterable[str],
        drawn: Callable[[str], bool] | None = None,
        what: str = "in the drawing",
    ) -> None:
        """Warn once, from the caller's line, about ids that name nothing drawn.

        They are left out rather than refused: a list of equipment gathered from
        the whole model is fine to pass to a drawing of part of it. A typo would
        be left out the same way, which is why it is said.
        """
        unique = list(dict.fromkeys(ids))
        missing = [i for i in unique if not (drawn or self._drawn)(i)]
        if not missing:
            return
        import warnings

        if len(unique) == 1:
            message = f"{method}: {missing[0]!r} is not {what}; it is left out."
        else:
            shown = ", ".join(repr(i) for i in missing[:3])
            more = ", ..." if len(missing) > 3 else ""
            message = (
                f"{method}: {len(missing)} of {len(unique)} are not {what} "
                f"({shown}{more}); they are left out."
            )
        warnings.warn(message, UserWarning, stacklevel=3)

    # ------------------------------------------------------
    # What to add
    # ------------------------------------------------------

    def values(
        self,
        data: Any,
        *,
        label: str | None = None,
        cmap: str | None = None,
        vmin: float | None = None,
        vmax: float | None = None,
        target: str = "auto",
    ) -> Figure:
        """Colour elements by a number each, with a colour bar.

        Parameters
        ----------
        data : str | Mapping | pandas.Series | Iterable[tuple[object, float]]
            One of the results the model holds: ``"voltage"`` (kV) or
            ``"angle"`` (degrees) at each node, from ``SvVoltage``, or
            ``"loading"``, each branch's current over its lowest current limit.
            Or values of your own, keyed by mRID, or pairs of ``(object,
            value)``. Missing (``None``, NaN) and infinite values are skipped.
        label : str, optional
            Names the quantity on the colour bar.
        cmap : str, optional
            A matplotlib colormap; ``"cividis"`` by default, which reads with
            colour blindness. Grayscale styles use shades of gray.
        vmin, vmax : float, optional
            The ends of the colour scale; the range of the data when omitted.
        target : str
            ``"node"`` or ``"branch"`` to colour only those, or ``"auto"``.

        Raises
        ------
        ValueError
            For an unknown result name, a result read without a repository, an
            unknown colormap or target, or a colour scale whose ends are the
            wrong way round.
        TypeError
            For values that are not numbers.

        Warns
        -----
        UserWarning
            For values on elements the drawing does not have, or not of the
            ``target`` kind; they are left out.
        """
        if isinstance(data, str):
            from lazycim.viz.results import read_values

            found = read_values(self._repository, self.graph, data)
            changes: dict[str, Any] = {
                key: value
                for key, value in (
                    ("label", label),
                    ("cmap", cmap),
                    ("vmin", vmin),
                    ("vmax", vmax),
                    ("target", None if target == "auto" else target),
                )
                if value is not None
            }
            made = replace(found, **changes)
        else:
            made = overlays.values(
                data,
                label=label or "",
                cmap=cmap or "cividis",
                vmin=vmin,
                vmax=vmax,
                target=target,
            )

        def coloured(identifier: str) -> bool:
            return (
                made.target in ("auto", "node") and identifier in self.graph.nodes
            ) or (
                made.target in ("auto", "branch") and identifier in self.graph.branches
            )

        kind = (
            "a node"
            if made.target == "node"
            else "a branch"
            if made.target == "branch"
            else None
        )
        self._warn_missing(
            "values",
            made.data,
            coloured,
            f"{kind} in the drawing" if kind else "a node or branch in the drawing",
        )
        return self._add(made)

    def flows(self, data: Any = None) -> Figure:
        """An arrow along each branch, pointing the way power flows.

        Parameters
        ----------
        data : Mapping | Iterable[tuple[object, float]] | None
            A signed number per branch, positive from its first node towards its
            last. ``None`` reads the active power of the solved case in the
            model (``SvPowerFlow``).
        """
        if data is None:
            from lazycim.viz.results import read_flows

            return self._add(read_flows(self._repository, self.graph))
        made = overlays.flows(data)
        self._warn_missing(
            "flows",
            made.flows,
            self.graph.branches.__contains__,
            "a branch in the drawing",
        )
        return self._add(made)

    def highlight(self, *targets: Any, color: str | None = None) -> Figure:
        """Emphasise elements with a soft halo; yellow, or gray in grayscale."""
        ids = self._ids(targets)
        self._warn_missing("highlight", ids)
        return self._add(overlays.highlight(ids, color=color))

    def mark(self, *targets: Any, kind: str = "fault") -> Figure:
        """Flag elements as faulted (``"fault"``) or out of service (``"outage"``)."""
        ids = self._ids(targets)
        marks = [overlays.mark(i, kind) for i in ids]
        self._warn_missing("mark", ids)
        return self._add(*marks)

    def callout(
        self,
        text: str,
        near: Any,
        *,
        to: Any = None,
        side: str | None = None,
        arrow: bool = True,
        box: bool = True,
    ) -> Figure:
        """A note beside an element, boxed unless ``box=False``.

        Parameters
        ----------
        text : str
            What it says: "PSS off", "N-1", "TCSC".
        near : str | object
            The element it sits beside.
        to : str | object, optional
            Another element a dotted line runs to from the note, ending in an
            arrowhead unless ``arrow=False``.
        side : str, optional
            ``"above"``, ``"below"``, ``"left"`` or ``"right"`` to keep it on
            that side; anywhere with room by default.
        box : bool
            Draw it in a box, or as plain text.
        """
        made = overlays.callout(
            text,
            self._one(near),
            to=None if to is None else self._one(to),
            arrow=arrow,
            side=side,
            box=box,
        )
        self._warn_missing("callout", [made.near])
        if made.to is not None:
            self._warn_missing("callout to=", [made.to])
        return self._add(made)

    def region(
        self, *targets: Any, label: str | None = None, margin: float | None = None
    ) -> Figure:
        """Outline a group of elements and name it; with no targets, the whole drawing.

        ``margin`` is how far the outline stands off the elements, in points.
        """
        if not targets:
            return self._add(overlays.outline(label, margin))
        ids = self._ids(targets)
        made = overlays.region(ids, label=label, margin=margin)
        self._warn_missing("region", ids)
        return self._add(made)

    def brace(
        self, *targets: Any, label: str | None = None, side: str = "below"
    ) -> Figure:
        """A curly brace below (or ``side="above"``) a group, with a name: "Area 1"."""
        ids = self._ids(targets)
        made = overlays.brace(ids, label=label, side=side)
        self._warn_missing("brace", ids)
        return self._add(made)

    def land(
        self,
        source: Any = None,
        *,
        by: str = "NAME",
        fill: Any = None,
        edge: Any = None,
        sea: Any = None,
        colors: Mapping[str, Any] | None = None,
    ) -> Figure:
        """Draw land, and optionally sea, under a map.

        The outlines go through the projection the geographic layout was drawn
        with, so they always match the grid, and are cut to the map.

        Parameters
        ----------
        source : str | Path | dict, optional
            GeoJSON: a file, or the parsed object. Natural Earth's country
            outlines (public domain), downloaded once, by default; see
            :func:`lazycim.demo.natural_earth_countries`.
        by : str
            The property that names each feature, as ``colors`` keys them:
            ``"NAME"`` in Natural Earth.
        fill, edge : colour, optional
            The land, and its coasts and borders; light grays by default.
        sea : colour, optional
            Fill the map behind the land; left blank by default.
        colors : Mapping[str, colour], optional
            A fill per country, by name: ``{"Norway": "#cfe3d4"}``.

        Raises
        ------
        ValueError
            When the figure is not on a map, or on a plane whose coordinate
            system is not known; for a colour that cannot be drawn.
        """
        projection = self.layout.projection
        if projection is None:
            raise ValueError(
                "Land is drawn under a map: draw with layout='geographic' (or "
                "layout.geographic(...))."
            )
        if projection.name == "native":
            raise ValueError(
                "The map is on a plane in a coordinate system that cannot be "
                "named, so land in longitude and latitude cannot be placed on it. "
                "State the model's CoordinateSystem, and install pyproj (pip "
                "install 'LazyCIM[geo]')."
            )
        if source is None:
            from lazycim.demo import natural_earth_countries

            source = natural_earth_countries()
        return self._add(
            overlays.land(source, by=by, fill=fill, edge=edge, sea=sea, colors=colors)
        )

    # ------------------------------------------------------
    # Output
    # ------------------------------------------------------

    def save(
        self,
        path: str | Path,
        *,
        dpi: int | None = None,
        transparent: bool = False,
    ) -> Path:
        """Write the figure; the extension picks the format.

        Parameters
        ----------
        path : str | Path
            Where to write: ``.pdf``, ``.svg`` or ``.png`` (matplotlib),
            ``.tex`` (a standalone LaTeX document), ``.tikz`` (the bare TikZ
            picture) or ``.html`` (interactive Plotly).
        dpi : int | None
            Resolution of a PNG; the style's ``dpi`` when ``None``. PDF and SVG
            are vector and ignore it.
        transparent : bool
            Leave the background transparent; PDF, SVG and PNG only.

        Returns
        -------
        Path
            The file written.
        """
        target = Path(path)
        extension = target.suffix.lower()
        if not extension:
            raise ValueError(
                f"{target} has no file extension; use one of {', '.join(FORMATS)}."
            )
        if extension not in FORMATS:
            raise ValueError(
                f"Cannot write {extension} files; use one of {', '.join(FORMATS)}."
            )
        if transparent and extension in (".html", ".tex", ".tikz"):
            raise ValueError(
                f"A {extension} file cannot be transparent; that is for PDF, SVG "
                "and PNG."
            )
        if extension == ".html":
            self.to_plotly().write_html(target, include_plotlyjs="cdn")
            return target
        if extension in (".tex", ".tikz"):
            text = self.to_tikz(standalone=extension == ".tex")
            target.write_bytes(text.encode("utf-8"))
            return target

        from lazycim.viz.render.mpl import write_scene

        write_scene(self.scene, target, extension[1:], dpi=dpi, transparent=transparent)
        return target

    def show(self) -> Figure:
        """Show the figure: inline in a notebook, else in a matplotlib window."""
        try:
            from IPython import get_ipython

            shell = get_ipython()
        except ImportError:  # IPython comes with notebooks, not with LazyCIM
            shell = None
        if shell is not None and getattr(shell, "kernel", None) is not None:
            from IPython.display import display

            display(self)
            return self

        import matplotlib.pyplot as plt

        from lazycim.viz.render.mpl import render_scene

        scene = self.scene
        window = plt.figure(figsize=(scene.width / 72.0, scene.height / 72.0))
        render_scene(scene, into=window)
        plt.show()
        return self

    def to_plotly(self) -> PlotlyFigure:
        """The drawing as an interactive Plotly figure.

        Pan and zoom, and hover for the mRID, name, voltage and any values
        drawn on a node or branch. For exploring, not editing.
        """
        from lazycim.viz.render.plotly import scene_to_plotly

        return scene_to_plotly(self.scene, self.graph)

    def to_tikz(self, *, standalone: bool = False) -> str:
        r"""The drawing as TikZ, for a LaTeX document.

        Parameters
        ----------
        standalone : bool
            A complete document that compiles on its own. Otherwise the bare
            ``tikzpicture``, which needs ``\usepackage{tikz}`` and
            ``\usetikzlibrary{shapes.geometric}``.
        """
        from lazycim.viz.render.tikz import scene_to_tikz

        return scene_to_tikz(self.scene, standalone=standalone)

    def to_matplotlib(self) -> MplFigure:
        """The drawing as a matplotlib figure, kept until something changes."""
        self.draw()
        if self._matplotlib is None:
            from lazycim.viz.render.mpl import render_scene

            self._matplotlib = render_scene(self.scene)
        return self._matplotlib

    def to_svg(self) -> str:
        """The drawing as an ``<svg>`` element, ready to embed in a web page.

        Examples
        --------
        >>> from lazycim.demo import load_toy
        >>> from lazycim.viz import draw
        >>> draw(load_toy()).to_svg().startswith("<svg")
        True
        """
        text = self._rendered("svg").decode("utf-8")
        return text[text.index("<svg") :]

    def _repr_png_(self) -> bytes:
        """What a Jupyter notebook shows."""
        return self._rendered("png")

    def _rendered(self, file_format: str, dpi: int | None = None) -> bytes:
        from io import BytesIO

        from lazycim.viz.render.mpl import write_scene

        buffer = BytesIO()
        write_scene(self.scene, buffer, file_format, dpi=dpi)
        return buffer.getvalue()
