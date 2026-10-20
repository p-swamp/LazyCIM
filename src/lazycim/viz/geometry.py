"""Plane geometry the scene builders and renderers share.

Points are ``(x, y)`` tuples; boxes are ``(x0, y0, x1, y1)`` with ``x0 <= x1``
and ``y0 <= y1``.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections.abc import Iterable, Sequence
from itertools import pairwise

Point = tuple[float, float]
Box = tuple[float, float, float, float]


def unit(a: Point, b: Point) -> Point:
    """The direction from ``a`` to ``b``, of length one; ``(0, 0)`` for equal points."""
    length = math.dist(a, b) or 1.0
    return ((b[0] - a[0]) / length, (b[1] - a[1]) / length)


def along(points: Sequence[Point], fraction: float = 0.5) -> tuple[Point, float, int]:
    """The point a fraction of the way along a polyline, its heading, and segment.

    The heading is in degrees, counter-clockwise from the x axis; the segment is
    the index of the first point of the piece the point lies on.
    """
    lengths = [math.dist(a, b) for a, b in pairwise(points)]
    remaining = sum(lengths) * fraction
    for index, length in enumerate(lengths):
        if remaining <= length or index == len(lengths) - 1:
            share = remaining / length if length else 0.0
            a, b = points[index], points[index + 1]
            point = (a[0] + (b[0] - a[0]) * share, a[1] + (b[1] - a[1]) * share)
            angle = math.degrees(math.atan2(b[1] - a[1], b[0] - a[0]))
            return point, angle, index
        remaining -= length
    raise ValueError("A polyline needs at least two points.")


def centroid(points: Sequence[Point]) -> Point:
    """The mean of some points."""
    if not points:
        raise ValueError("The centroid of no points is undefined.")
    return (
        sum(x for x, _ in points) / len(points),
        sum(y for _, y in points) / len(points),
    )


def hull(points: Iterable[Point]) -> list[Point]:
    """Convex hull by Andrew's monotone chain, counter-clockwise."""
    ordered = sorted(set(points))
    if len(ordered) <= 2:
        return ordered

    def cross(o: Point, a: Point, b: Point) -> float:
        return (a[0] - o[0]) * (b[1] - o[1]) - (a[1] - o[1]) * (b[0] - o[0])

    lower: list[Point] = []
    for point in ordered:
        while len(lower) >= 2 and cross(lower[-2], lower[-1], point) <= 0:
            lower.pop()
        lower.append(point)
    upper: list[Point] = []
    for point in reversed(ordered):
        while len(upper) >= 2 and cross(upper[-2], upper[-1], point) <= 0:
            upper.pop()
        upper.append(point)
    return lower[:-1] + upper[:-1]


def hull_around(centres: Iterable[Point], radius: float, steps: int) -> list[Point]:
    """The hull of a ring of ``steps`` points around each centre: a padded outline."""
    return hull(
        (
            x + radius * math.cos(a * 2 * math.pi / steps),
            y + radius * math.sin(a * 2 * math.pi / steps),
        )
        for x, y in centres
        for a in range(steps)
    )


def box(points: Iterable[Point], pad: float = 0.0) -> Box:
    """The smallest box holding some points, grown by ``pad`` on every side."""
    xs, ys = zip(*points, strict=True)
    return (min(xs) - pad, min(ys) - pad, max(xs) + pad, max(ys) + pad)


def square(centre: Point, side: float) -> Box:
    """The box of a square of the given side, centred on a point."""
    half = side / 2
    return (centre[0] - half, centre[1] - half, centre[0] + half, centre[1] + half)


def overlaps(a: Box, b: Box) -> bool:
    """Whether two boxes share some area; touching edges do not count."""
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def place(point: Point, scale: float, degrees: float, origin: Point) -> Point:
    """A point of a unit box scaled, turned counter-clockwise and moved to ``origin``."""
    angle = math.radians(degrees)
    cos, sin = math.cos(angle), math.sin(angle)
    x, y = point[0] * scale, point[1] * scale
    return (origin[0] + x * cos - y * sin, origin[1] + x * sin + y * cos)
