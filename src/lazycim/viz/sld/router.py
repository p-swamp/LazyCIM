"""Orthogonal routing of links between busbar ports.

Pure geometry over plain tuples, in page coordinates. Every route is made of
horizontal and vertical segments only, leaves its port at right angles to the
bar, and is decided by closed-form rules, not by search, so a route can be
checked exactly and does not change when an unrelated link is added.

* Ports that face each other get a **Z**: out, one jog across the channel
  between the two bars, in. Links sharing a channel are given separate tracks
  (left-edge interval colouring), ordered so they do not cross each other.
* Ports on the same side get a **U** round the outside, nested so that a short U
  sits inside a long one.
* Ports that face away get a five-segment loop; ports on perpendicular sides an
  **L**.
* A link with waypoints from the layout keeps them, and gets a corner wherever
  two consecutive points are not aligned.

Given the boxes of the bars, a route that would cross or run along a bar it
does not join is then moved off it: a jog is shifted past the bar, and a leg
from a port steps round the bar's nearer end. Only bars are considered, so a
route still never depends on the other links.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections import defaultdict
from collections.abc import Mapping, Sequence
from dataclasses import dataclass
from itertools import pairwise

from lazycim.viz.sld.ports import Port

__all__ = ["LinkRequest", "route_links", "route_to_point"]

Point = tuple[float, float]
#: ``(xmin, ymin, xmax, ymax)`` of a bar, thickness included.
Box = tuple[float, float, float, float]

#: After swapping x and y, "up" is "right".
_TRANSPOSED_SIDE = {"top": "right", "bottom": "left", "right": "top", "left": "bottom"}
_EPSILON = 1e-9


@dataclass(frozen=True)
class LinkRequest:
    """A link to route: from one port to another, via any waypoints."""

    key: str
    start: Port
    end: Port
    waypoints: tuple[Point, ...] = ()


def _vertical(side: str) -> bool:
    return side in ("top", "bottom")


def _swap(point: Point) -> Point:
    return (point[1], point[0])


def _tidy(points: Sequence[Point]) -> list[Point]:
    """Drop repeated points and corners that do not turn."""
    unique: list[Point] = []
    for point in points:
        if not unique or point != unique[-1]:
            unique.append(point)

    kept: list[Point] = []
    for point in unique:
        while len(kept) >= 2 and (
            kept[-2][0] == kept[-1][0] == point[0]
            or kept[-2][1] == kept[-1][1] == point[1]
        ):
            kept.pop()
        kept.append(point)
    return kept


# ======================================================
# Waypoints
# ======================================================


def _through(request: LinkRequest) -> list[Point]:
    """Port, waypoints, port, with a corner wherever two points are not aligned."""
    points = [request.start.point, *request.waypoints, request.end.point]
    path: list[Point] = [points[0]]
    last = len(points) - 2
    for index, (a, b) in enumerate(pairwise(points)):
        if a[0] != b[0] and a[1] != b[1]:
            # Leave a port at right angles to its bar and arrive at the other
            # the same way; in between, go across first.
            if index == 0 and _vertical(request.start.side):
                corner = (a[0], b[1])
            elif index == 0:
                corner = (b[0], a[1])
            elif index == last and not _vertical(request.end.side):
                corner = (a[0], b[1])
            else:
                corner = (b[0], a[1])
            path.append(corner)
        path.append(b)
    return _tidy(path)


# ======================================================
# One link
# ======================================================


def _ell(request: LinkRequest) -> list[Point]:
    """A port on a horizontal bar to one on a vertical bar, or the reverse."""
    a, b = request.start.point, request.end.point
    corner = (a[0], b[1]) if _vertical(request.start.side) else (b[0], a[1])
    return _tidy([a, corner, b])


def route_to_point(port: Port, target: Point) -> list[Point]:
    """From a port to a bare point, leaving at right angles and turning once.

    For the legs of a three-winding transformer, which meet at a junction that
    is not on any bar.
    """
    a = port.point
    corner = (a[0], target[1]) if _vertical(port.side) else (target[0], a[1])
    return _tidy([a, corner, target])


def _canonical(request: LinkRequest) -> tuple[bool, Point, int, Point, int]:
    """The ports in a frame where both sides are vertical, as ``(flipped, p0, d0, p1, d1)``."""
    flipped = not _vertical(request.start.side)
    start, end = request.start, request.end
    if flipped:
        start = Port(start.key, _swap(start.point), _TRANSPOSED_SIDE[start.side])
        end = Port(end.key, _swap(end.point), _TRANSPOSED_SIDE[end.side])
    direction = {"top": 1, "right": 1, "bottom": -1, "left": -1}
    return (
        flipped,
        start.point,
        direction[start.side] if _vertical(start.side) else 1,
        end.point,
        direction[end.side] if _vertical(end.side) else 1,
    )


def _facing(p0: Point, d0: int, p1: Point, d1: int) -> bool:
    return (d0 == 1 and d1 == -1 and p1[1] > p0[1]) or (
        d0 == -1 and d1 == 1 and p1[1] < p0[1]
    )


# ======================================================
# All the links
# ======================================================


@dataclass
class _Job:
    key: str
    flipped: bool
    p0: Point
    d0: int
    p1: Point
    d1: int
    track: int = 0
    tracks: int = 1

    @property
    def span(self) -> tuple[float, float]:
        return (min(self.p0[0], self.p1[0]), max(self.p0[0], self.p1[0]))

    @property
    def rightward(self) -> bool:
        return self.p1[0] >= self.p0[0]


def _overlaps(a: tuple[float, float], b: tuple[float, float]) -> bool:
    return a[0] < b[1] + _EPSILON and b[0] < a[1] + _EPSILON


def _assign_z(jobs: list[_Job]) -> None:
    """Separate tracks for Z links in one channel, ordered so they do not cross.

    A link going right takes a lower jog the further right it starts; one going
    left the further left. Each takes the lowest track free where its span lies.
    """
    ordered = sorted(
        jobs,
        key=lambda j: (-j.p0[0] if j.rightward else j.p0[0], j.key),
    )
    placed: list[_Job] = []
    for job in ordered:
        taken = {p.track for p in placed if _overlaps(p.span, job.span)}
        job.track = next(t for t in range(len(ordered) + 1) if t not in taken)
        placed.append(job)
    count = max(j.track for j in jobs) + 1
    for job in jobs:
        job.tracks = count


def _assign_u(jobs: list[_Job]) -> None:
    """Levels for U links on one side: a short U inside a long one."""
    ordered = sorted(jobs, key=lambda j: (j.span[1] - j.span[0], j.span[0], j.key))
    placed: list[_Job] = []
    for job in ordered:
        taken = {p.track for p in placed if _overlaps(p.span, job.span)}
        job.track = next(t for t in range(len(ordered) + 1) if t not in taken)
        placed.append(job)


def route_links(
    requests: Sequence[LinkRequest],
    *,
    stub: float,
    gap: float,
    bars: Mapping[str, Box] | None = None,
) -> dict[str, list[Point]]:
    """Route every link.

    Parameters
    ----------
    requests : Sequence[LinkRequest]
        The links, each between two ports.
    stub : float
        How far a route leaves a port before it may turn, and how far a U or a
        loop stands off the bars it goes round.
    gap : float
        Distance between neighbouring tracks in a channel. A channel too narrow
        for its tracks squeezes them to fit. Also how far a route keeps clear of
        a bar it goes round.
    bars : Mapping[str, Box] | None
        The box of every bar. A route is kept off the bars it does not join:
        those that hold neither of its ports.

    Returns
    -------
    dict[str, list[tuple[float, float]]]
        Each link's route, port to port, with horizontal and vertical segments
        only. The result does not depend on the order of ``requests``.
    """
    routes = _route(requests, stub=stub, gap=gap)
    if bars:
        boxes = [bars[key] for key in sorted(bars)]
        for request in requests:
            others = [
                b
                for b in boxes
                if not _holds(b, request.start.point)
                and not _holds(b, request.end.point)
            ]
            routes[request.key] = _avoid(routes[request.key], others, gap)
    return routes


def _route(
    requests: Sequence[LinkRequest], *, stub: float, gap: float
) -> dict[str, list[Point]]:
    """The routes by the closed-form rules alone, bars aside."""
    routes: dict[str, list[Point]] = {}
    z_channels: dict[tuple, list[_Job]] = defaultdict(list)
    u_channels: dict[tuple, list[_Job]] = defaultdict(list)
    loops: list[_Job] = []

    for request in sorted(requests, key=lambda r: r.key):
        if request.waypoints:
            routes[request.key] = _through(request)
        elif _vertical(request.start.side) != _vertical(request.end.side):
            routes[request.key] = _ell(request)
        else:
            flipped, p0, d0, p1, d1 = _canonical(request)
            job = _Job(request.key, flipped, p0, d0, p1, d1)
            if _facing(p0, d0, p1, d1):
                if p0[0] == p1[0]:
                    routes[request.key] = _finish(job, [p0, p1])
                    continue
                low, high = sorted((p0[1], p1[1]))
                z_channels[(flipped, round(low, 1), round(high, 1))].append(job)
            elif d0 == d1:
                base = max(p0[1], p1[1]) if d0 == 1 else min(p0[1], p1[1])
                u_channels[(flipped, d0, round(base, 1))].append(job)
            else:
                loops.append(job)

    for key, jobs in z_channels.items():
        _assign_z(jobs)
        low, high = key[1], key[2]
        room = high - low
        usable = room - 2 * min(stub, room / 4)
        step = min(gap, usable / (jobs[0].tracks - 1)) if jobs[0].tracks > 1 else 0.0
        for job in jobs:
            jog = (low + high) / 2 + (job.track - (job.tracks - 1) / 2) * step
            routes[job.key] = _finish(
                job, [job.p0, (job.p0[0], jog), (job.p1[0], jog), job.p1]
            )

    for key, jobs in u_channels.items():
        _assign_u(jobs)
        direction, base = key[1], key[2]
        for job in jobs:
            level = base + direction * (stub + job.track * gap)
            routes[job.key] = _finish(
                job, [job.p0, (job.p0[0], level), (job.p1[0], level), job.p1]
            )

    for job in loops:
        outgoing = job.p0[1] + job.d0 * stub
        incoming = job.p1[1] + job.d1 * stub
        middle = (job.p0[0] + job.p1[0]) / 2
        if job.p0[0] == job.p1[0]:
            middle = job.p0[0] + 2 * stub
        routes[job.key] = _finish(
            job,
            [
                job.p0,
                (job.p0[0], outgoing),
                (middle, outgoing),
                (middle, incoming),
                (job.p1[0], incoming),
                job.p1,
            ],
        )
    return routes


def _finish(job: _Job, points: list[Point]) -> list[Point]:
    """Back out of the vertical frame if the route was drawn in a flipped one."""
    return _tidy([_swap(p) for p in points] if job.flipped else points)


# ======================================================
# Round the other bars
# ======================================================

#: Enough moves for a route past a handful of bars; a route still in a bar
#: after that many is drawn as it is rather than searched for.
_MOVES = 16


def _holds(bar: Box, point: Point) -> bool:
    return (
        bar[0] - _EPSILON <= point[0] <= bar[2] + _EPSILON
        and bar[1] - _EPSILON <= point[1] <= bar[3] + _EPSILON
    )


def _enters(a: Point, b: Point, bar: Box) -> bool:
    """Whether the segment a-b passes inside a bar; running along its edge does not."""
    x0, y0, x1, y1 = bar
    if a[0] == b[0]:
        return x0 < a[0] < x1 and min(a[1], b[1]) < y1 and y0 < max(a[1], b[1])
    return y0 < a[1] < y1 and min(a[0], b[0]) < x1 and x0 < max(a[0], b[0])


def _nearer(value: float, low: float, high: float, toward: float) -> float:
    """``low`` or ``high``, whichever is nearer ``value``, ties going ``toward``."""
    if abs(value - low) != abs(value - high):
        return low if abs(value - low) < abs(value - high) else high
    return low if abs(toward - low) <= abs(toward - high) else high


def _avoid(points: list[Point], bars: Sequence[Box], clear: float) -> list[Point]:
    """Move a route off the bars it passes through, keeping ``clear`` from them.

    A segment between two others (a jog) is shifted past the bar, so the route
    keeps its shape. A segment from a port, or a straight link, cannot move
    without leaving its port askew, so it steps round the bar's nearer end and
    comes back in line beyond it.
    """
    points = list(points)
    for _ in range(_MOVES):
        hit = next(
            (
                (i, bar)
                for i, (a, b) in enumerate(pairwise(points))
                for bar in bars
                if _enters(a, b, bar)
            ),
            None,
        )
        if hit is None:
            break
        i, (x0, y0, x1, y1) = hit
        a, b = points[i], points[i + 1]
        vertical = a[0] == b[0]
        end = points[-1]
        if 0 < i < len(points) - 2:
            if vertical:
                x = _nearer(a[0], x0 - clear, x1 + clear, end[0])
                points[i], points[i + 1] = (x, a[1]), (x, b[1])
            else:
                y = _nearer(a[1], y0 - clear, y1 + clear, end[1])
                points[i], points[i + 1] = (a[0], y), (b[0], y)
        elif vertical:
            up = b[1] > a[1]
            before = max(a[1], y0 - clear) if up else min(a[1], y1 + clear)
            after = min(b[1], y1 + clear) if up else max(b[1], y0 - clear)
            x = _nearer(a[0], x0 - clear, x1 + clear, end[0])
            points[i + 1 : i + 1] = [
                (a[0], before),
                (x, before),
                (x, after),
                (a[0], after),
            ]
        else:
            right = b[0] > a[0]
            before = max(a[0], x0 - clear) if right else min(a[0], x1 + clear)
            after = min(b[0], x1 + clear) if right else max(b[0], x0 - clear)
            y = _nearer(a[1], y0 - clear, y1 + clear, end[1])
            points[i + 1 : i + 1] = [
                (before, a[1]),
                (before, y),
                (after, y),
                (after, a[1]),
            ]
        points = _tidy(points)
    return points
