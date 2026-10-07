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

__all__ = ["Figure"]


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
            ``.tex`` (a standalone LaTeX document) or ``.tikz`` (the bare
            TikZ picture).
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
        if extension in (".tex", ".tikz"):
            text = self.to_tikz(standalone=extension == ".tex")
            target.write_bytes(text.encode("utf-8"))
            return target

        from lazycim.viz.render.mpl import save_scene

        return save_scene(self.scene, path, dpi=dpi, transparent=transparent)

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
        from lazycim.viz.render.mpl import svg_markup

        return svg_markup(self.scene)

    def _repr_png_(self) -> bytes:
        """What a Jupyter notebook shows."""
        from lazycim.viz.render.mpl import png_bytes

        return png_bytes(self.scene, dpi=150)
