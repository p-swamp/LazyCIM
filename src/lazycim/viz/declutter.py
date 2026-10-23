"""Place text labels so that they neither collide nor hide the drawing.

Labels are placed one at a time, most important first. Each tries eight
directions around its node at a few distances; the first distance with a spot
that hits nothing wins, and the best spot in it is taken. A label pushed beyond
the closest ring is tied to its node by a thin leader line. When no spot is
free, ``mode="auto"`` drops the label, which keeps a paper figure clean, and
``mode="all"`` keeps looking further out until it finds room.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections.abc import Sequence
from dataclasses import dataclass, field

from lazycim.viz.scene import Point, Polyline, Text, text_extent

__all__ = ["LabelRequest", "Placement", "place_labels"]

Rect = tuple[float, float, float, float]

#: Directions around a node, most natural first: east reads best.
_DIRECTIONS: tuple[tuple[int, int], ...] = (
    (1, 0),
    (1, 1),
    (1, -1),
    (0, 1),
    (0, -1),
    (-1, 0),
    (-1, 1),
    (-1, -1),
)

#: Distances tried in "auto" mode, and how many "all" may try.
_AUTO_RINGS = 3
_ALL_RINGS = 14
_GAP = 1.5
_RING_STEP = 2.2
_PADDING = 0.8
_LEADER_COLOR = "#666666"


@dataclass(frozen=True)
class LabelRequest:
    """A label to place.

    Attributes
    ----------
    anchor : tuple[float, float]
        The point the label belongs to, in page coordinates.
    clearance : float
        Radius around the anchor that the label must keep clear.
    priority : float
        Higher is placed first and so gets the better spot.
    kind : str
        ``"annotation"`` labels, such as callouts, are placed before the others
        and searched for further out; one that still finds no free spot on the
        page is dropped and reported like any other.
    directions : tuple[tuple[int, int], ...] | None
        Confine the label to these directions from the anchor, for example
        ``((0, 1),)`` for straight above; ``None`` to try all eight.
    """

    id: str
    text: str
    anchor: Point
    clearance: float
    size: float
    priority: float = 0.0
    kind: str = "label"
    color: str = "#000000"
    bold: bool = False
    boxed: bool = False
    directions: tuple[tuple[int, int], ...] | None = None


@dataclass
class Placement:
    """What :func:`place_labels` decided."""

    texts: list[Text] = field(default_factory=list)
    leaders: list[Polyline] = field(default_factory=list)
    dropped: list[str] = field(default_factory=list)


def _overlap(a: Rect, b: Rect) -> float:
    width = min(a[2], b[2]) - max(a[0], b[0])
    height = min(a[3], b[3]) - max(a[1], b[1])
    return width * height if width > 0 and height > 0 else 0.0


def _outside(box: Rect, bounds: Rect) -> float:
    area = (box[2] - box[0]) * (box[3] - box[1])
    return area - _overlap(box, bounds)


def _crosses(box: Rect, segment: tuple[Point, Point]) -> bool:
    """Whether a segment passes through a box (Liang-Barsky clipping)."""
    (x0, y0), (x1, y1) = segment
    dx, dy = x1 - x0, y1 - y0
    low, high = 0.0, 1.0
    for p, q in (
        (-dx, x0 - box[0]),
        (dx, box[2] - x0),
        (-dy, y0 - box[1]),
        (dy, box[3] - y0),
    ):
        if p == 0:
            if q < 0:
                return False
            continue
        t = q / p
        if p < 0:
            low = max(low, t)
        else:
            high = min(high, t)
        if low > high:
            return False
    return True


def _padded(box: Rect) -> Rect:
    return (
        box[0] - _PADDING,
        box[1] - _PADDING,
        box[2] + _PADDING,
        box[3] + _PADDING,
    )


def _candidate(request: LabelRequest, ring: int, direction: tuple[int, int]) -> Text:
    width, height = text_extent(request.text, request.size, bold=request.bold)
    distance = request.clearance + _GAP * (1 + _RING_STEP * ring)
    ux, uy = direction
    norm = math.hypot(ux, uy)
    cx = request.anchor[0] + ux / norm * distance + ux * width / 2
    cy = request.anchor[1] + uy / norm * distance + uy * height / 2
    return Text(
        (cx, cy),
        request.text,
        request.size,
        request.color,
        bold=request.bold,
        boxed=request.boxed,
        id=request.id,
        kind=request.kind,
    )


def _leader(request: LabelRequest, text: Text) -> Polyline:
    x0, y0, x1, y1 = text.bbox()
    ax, ay = request.anchor
    end = (min(max(ax, x0), x1), min(max(ay, y0), y1))
    angle = math.atan2(end[1] - ay, end[0] - ax)
    start = (
        ax + request.clearance * math.cos(angle),
        ay + request.clearance * math.sin(angle),
    )
    return Polyline(
        (start, end), _LEADER_COLOR, 0.4, z=2.0, id=request.id, kind="leader"
    )


def place_labels(
    requests: Sequence[LabelRequest],
    obstacles: Sequence[Rect],
    segments: Sequence[tuple[Point, Point]],
    bounds: Rect,
    *,
    mode: str = "auto",
) -> Placement:
    """Choose a position for each label.

    Parameters
    ----------
    requests : Sequence[LabelRequest]
        The labels wanted.
    obstacles : Sequence[tuple[float, float, float, float]]
        Boxes a label must not cover: markers and symbols.
    segments : Sequence[tuple[Point, Point]]
        Branch line segments a label should avoid when it can.
    bounds : tuple[float, float, float, float]
        The area labels must stay inside.
    mode : str
        ``"auto"`` drops a label that finds no free spot nearby; ``"all"`` never
        drops one and searches further out.

    Returns
    -------
    Placement
        The placed texts, the leader lines for those pushed out, and the ids
        of any dropped.
    """
    if mode not in ("auto", "all"):
        raise ValueError(f"mode must be 'auto' or 'all', got {mode!r}.")

    ordered = sorted(
        requests, key=lambda r: (r.kind != "annotation", -r.priority, r.id)
    )
    rings = _ALL_RINGS if mode == "all" else _AUTO_RINGS
    result = Placement()
    taken: list[Rect] = []

    for request in ordered:
        chosen = _best_spot(request, rings, taken, obstacles, segments, bounds)
        if chosen is None and request.kind == "annotation":
            chosen = _best_spot(request, _ALL_RINGS, taken, obstacles, segments, bounds)
        if chosen is None:
            result.dropped.append(request.id)
            continue

        text, ring = chosen
        taken.append(_padded(text.bbox()))
        result.texts.append(text)
        if ring > 0:
            result.leaders.append(_leader(request, text))

    return result


#: What a crossing of a line costs against moving one ring further out. A
#: label that crosses one line is worse than one a ring away on a leader.
_CROSSING_COST = 6.0
_RING_COST = 3.0
_LOOKAHEAD = 2


def _best_spot(
    request: LabelRequest,
    rings: int,
    taken: list[Rect],
    obstacles: Sequence[Rect],
    segments: Sequence[tuple[Point, Point]],
    bounds: Rect,
) -> tuple[Text, int] | None:
    """The cheapest free spot, or ``None`` when every one hits something.

    Spots that overlap another label, a marker or the page edge are never
    taken. Among the rest, a crossing of a line costs more than a ring of
    distance, so a label moves out before it sits on a line. The search stops a
    couple of rings past the first free spot, where distance outweighs anything
    a further ring could save.
    """
    best: tuple[float, Text, int] | None = None
    first_free: int | None = None
    for ring in range(rings):
        if first_free is not None and ring > first_free + _LOOKAHEAD:
            break
        for order, direction in enumerate(request.directions or _DIRECTIONS):
            text = _candidate(request, ring, direction)
            box = _padded(text.bbox())
            if (
                _outside(box, bounds) > 0
                or any(_overlap(box, other) > 0 for other in taken)
                or any(_overlap(box, other) > 0 for other in obstacles)
            ):
                continue
            if first_free is None:
                first_free = ring
            crossings = sum(_crosses(box, segment) for segment in segments)
            cost = crossings * _CROSSING_COST + ring * _RING_COST + order * 0.2
            if best is None or cost < best[0]:
                best = (cost, text, ring)
    return None if best is None else (best[1], best[2])
