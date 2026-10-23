"""Where links and attachments leave a busbar.

Pure geometry over plain tuples, in page coordinates (points, ``y`` up): no
style, no scene, no renderer. A bar has two sides. Links leave from the side
their far end lies on, ordered along the bar by where that far end is, so two
links that go off in opposite directions never cross at the bar. Attachments
(a generator, a load) take the side with fewer links.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections.abc import Sequence
from dataclasses import dataclass

__all__ = ["SIDE_VECTORS", "BarPlan", "Port", "plan_bar"]

Point = tuple[float, float]

#: The direction a port points away from its bar, by side.
#: How far off the line of a bar another may be and still count as in line.
_IN_LINE = 0.5

SIDE_VECTORS: dict[str, Point] = {
    "top": (0.0, 1.0),
    "bottom": (0.0, -1.0),
    "left": (-1.0, 0.0),
    "right": (1.0, 0.0),
}


@dataclass(frozen=True)
class Port:
    """A place on a bar where a link or an attachment leaves."""

    key: str
    point: Point
    side: str


@dataclass(frozen=True)
class BarPlan:
    """A bar and its ports."""

    node: str
    centre: Point
    orientation: str
    length: float
    ports: dict[str, Port]

    @property
    def extent(self) -> tuple[Point, Point]:
        """The two ends of the bar."""
        half = self.length / 2
        x, y = self.centre
        if self.orientation == "h":
            return ((x - half, y), (x + half, y))
        return ((x, y - half), (x, y + half))


def plan_bar(
    node: str,
    centre: Point,
    orientation: str,
    *,
    links: Sequence[tuple[str, Point]],
    attachments: Sequence[str],
    pitch: float,
    min_length: float,
    length: float | None = None,
) -> BarPlan:
    """Choose a side and a place on the bar for every link and attachment.

    Parameters
    ----------
    node : str
        The node the bar stands for.
    centre : tuple[float, float]
        Middle of the bar.
    orientation : str
        ``"h"`` or ``"v"``.
    links : Sequence[tuple[str, tuple[float, float]]]
        A key for each link, and the point it heads for: the other bar's centre,
        or the first waypoint. That decides the side and the order.
    attachments : Sequence[str]
        Keys of the things hanging off the bar.
    pitch : float
        Least distance between ports on one side.
    min_length : float
        Shortest bar there is.
    length : float | None
        The bar's length when the layout gives it; otherwise it is sized to the
        busier side, ``(ports + 1) * pitch``, but at least ``min_length``.

    Returns
    -------
    BarPlan
        Every port lies on the bar, evenly spaced along its side.
    """
    along, across = (0, 1) if orientation == "h" else (1, 0)
    positive, negative = ("top", "bottom") if orientation == "h" else ("right", "left")

    # A bar in line with this one, beyond an end, is joined from that end: the
    # nearest one each way. Anything else leaves from the side it lies on.
    low_end, high_end = ("left", "right") if orientation == "h" else ("bottom", "top")
    in_line: dict[str, list[tuple[float, str]]] = {low_end: [], high_end: []}
    for key, far in links:
        offset = far[along] - centre[along]
        if abs(far[across] - centre[across]) <= _IN_LINE and offset != 0:
            in_line[high_end if offset > 0 else low_end].append((abs(offset), key))
    ends = {end: min(found)[1] for end, found in in_line.items() if found}
    remaining = [(key, far) for key, far in links if key not in ends.values()]

    on_side: dict[str, list[tuple[float, str]]] = {positive: [], negative: []}
    for key, far in remaining:
        side = positive if far[across] >= centre[across] else negative
        on_side[side].append((far[along], key))
    for members in on_side.values():
        members.sort()

    # Attachments take the quieter side; a tie hangs them below (or left).
    quiet = positive if len(on_side[positive]) < len(on_side[negative]) else negative
    ordered: dict[str, list[str]] = {
        side: [key for _, key in on_side[side]] for side in on_side
    }
    hanging = sorted(attachments)
    if orientation == "h":
        ordered[quiet].extend(hanging)
    else:
        # On a vertical bar they take the lower ports, so equipment hangs below
        # the line on its side rather than between the line and the bar end.
        ordered[quiet][:0] = hanging

    busiest = max(len(keys) for keys in ordered.values())
    size = length if length is not None else max(min_length, (busiest + 1) * pitch)

    start = centre[along] - size / 2
    ports: dict[str, Port] = {}
    for end, key in ends.items():
        offset = size / 2 if end == high_end else -size / 2
        at = centre[along] + offset
        ports[key] = Port(
            key, (at, centre[1]) if orientation == "h" else (centre[0], at), end
        )
    for side, keys in ordered.items():
        for index, key in enumerate(keys):
            position = start + (index + 1) * size / (len(keys) + 1)
            point = (
                (position, centre[1]) if orientation == "h" else (centre[0], position)
            )
            ports[key] = Port(key, point, side)
    return BarPlan(node, centre, orientation, size, ports)
