"""Where things go: positions for nodes, optional waypoints for branches.

:class:`Layout` holds positions. It needs nothing beyond the core
dependencies; the automatic layouts in :mod:`lazycim.viz.layout.auto` need
networkx, so they are imported when used.

Examples
--------
>>> from lazycim.viz.layout import Layout
>>> Layout({"CN-1": (0, 0)})["CN-1"]
(0.0, 0.0)
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from lazycim.viz.layout.core import Layout

__all__ = ["Layout"]
