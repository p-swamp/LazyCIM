"""Where things go: positions for nodes, optional waypoints for branches.

:class:`Layout` is plain data and needs nothing beyond the core dependencies.
The automatic layouts in :mod:`lazycim.viz.layout.auto` need networkx, so they
are imported on their own.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from lazycim.viz.layout.core import Layout

__all__ = ["Layout"]
