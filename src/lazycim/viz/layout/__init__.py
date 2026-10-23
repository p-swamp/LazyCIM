"""Where things go: positions for nodes, optional waypoints for branches.

:class:`Layout` holds positions; :func:`geographic`, :func:`diagram` and
:func:`radial` are the specs ``layout=`` takes when a name is not enough. Both
need nothing beyond the core dependencies; the automatic layouts in
:mod:`lazycim.viz.layout.auto` need networkx, so they are imported when used.

Examples
--------
>>> from lazycim.viz import layout
>>> layout.geographic(projection="mercator")
_Geographic(projection='mercator')
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from lazycim.viz.layout.core import Layout
from lazycim.viz.layout.specs import (
    LAYOUT_NAMES,
    LayoutSpec,
    diagram,
    diagrams,
    geographic,
    radial,
)

__all__ = [
    "LAYOUT_NAMES",
    "Layout",
    "LayoutSpec",
    "diagram",
    "diagrams",
    "geographic",
    "radial",
]
