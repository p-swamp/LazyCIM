"""The finished drawing: a scene plus the graph and layout it came from."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from pathlib import Path
from typing import TYPE_CHECKING

from lazycim.viz.graph import GridGraph
from lazycim.viz.layout import Layout
from lazycim.viz.scene import Scene

if TYPE_CHECKING:
    from matplotlib.figure import Figure as MplFigure
    from plotly.graph_objects import Figure as PlotlyFigure

__all__ = ["Figure"]

#: Every file extension :meth:`Figure.save` writes.
FORMATS: tuple[str, ...] = (".html", ".pdf", ".png", ".svg", ".tex", ".tikz")


class Figure:
    """A drawing, ready to save or show.

    Attributes
    ----------
    scene : Scene
        Every primitive on the page, in page coordinates.
    graph : GridGraph
        What was drawn, after selection.
    layout : Layout
        Where it was drawn. Edit it with :meth:`Layout.update`, save it with
        :meth:`Layout.save`, and pass it back as ``layout=`` to keep a
        hand-tuned arrangement.

    Examples
    --------
    >>> from lazycim.viz import draw_topology  # doctest: +SKIP
    >>> figure = draw_topology(repo, style="ieee_1col")  # doctest: +SKIP
    >>> figure.save("grid.pdf")  # doctest: +SKIP
    """

    def __init__(self, scene: Scene, graph: GridGraph, layout: Layout) -> None:
        self.scene = scene
        self.graph = graph
        self.layout = layout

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
            Leave the background transparent.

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
        """The drawing as a matplotlib figure, for further adjustment."""
        from lazycim.viz.render.mpl import render_scene

        return render_scene(self.scene)

    def to_svg(self) -> str:
        """The drawing as an ``<svg>`` element, ready to embed in a web page.

        Examples
        --------
        >>> from lazycim.demo import load_toy
        >>> from lazycim.viz import draw_topology
        >>> draw_topology(load_toy()).to_svg().startswith("<svg")
        True
        """
        text = self._rendered("svg").decode("utf-8")
        return text[text.index("<svg") :]

    def _repr_png_(self) -> bytes:
        """What a Jupyter notebook shows."""
        return self._rendered("png", dpi=150)

    def _rendered(self, file_format: str, dpi: int | None = None) -> bytes:
        from io import BytesIO

        from lazycim.viz.render.mpl import write_scene

        buffer = BytesIO()
        write_scene(self.scene, buffer, file_format, dpi=dpi)
        return buffer.getvalue()
