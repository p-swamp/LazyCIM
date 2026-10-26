"""Colours, sizes and drawing order shared by every kind of drawing."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from lazycim.viz.style import OKABE_ITO

#: The ink of node edges and branch symbols.
EDGE = "#1a1a1a"
#: The ink of loads, generators and shunts.
ATTACHMENT_COLOR = "#262626"
#: The fills regions take in turn.
REGION_COLORS = (
    OKABE_ITO["sky_blue"],
    OKABE_ITO["bluish_green"],
    OKABE_ITO["orange"],
    OKABE_ITO["reddish_purple"],
)
#: The opacity of out-of-service equipment.
FADED = 0.35
#: The directions a callout box may be confined to.
SIDE_DIRECTIONS = {
    "above": ((0, 1),),
    "below": ((0, -1),),
    "left": ((-1, 0),),
    "right": ((1, 0),),
}
#: The length of a legend swatch, and the height of a colour bar, in points.
SWATCH = 16.0
BAR_HEIGHT = 6.0

#: Land under a map, its coasts and borders, in colour and in grayscale.
LAND, LAND_GRAY = "#e9e8e3", "#e8e8e8"
COAST, COAST_GRAY = "#a19f96", "#a0a0a0"

# Drawing order: back to front.
Z_SEA, Z_LAND, Z_COAST = 0.0, 0.05, 0.1
Z_REGION, Z_HALO, Z_LINE, Z_STUB = 0.2, 0.8, 1.0, 1.2
Z_NODE_HALO, Z_NODE, Z_SYMBOL, Z_MARK = 2.5, 3.0, 3.5, 4.0
