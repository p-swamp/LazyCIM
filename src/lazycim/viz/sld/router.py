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
from collections.abc import Callable, Mapping, Sequence
from dataclasses import dataclass
from itertools import combinations, pairwise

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


def _allocate_tracks(jobs: list[_Job], order: Callable[[_Job], tuple]) -> None:
    """Left-edge colouring: in ``order``, each job takes the lowest track free
    where its span lies. Every job learns how many tracks the group needed."""
    placed: list[_Job] = []
    for job in sorted(jobs, key=order):
        taken = {p.track for p in placed if _overlaps(p.span, job.span)}
        job.track = next(t for t in range(len(jobs) + 1) if t not in taken)
        placed.append(job)
    count = max(j.track for j in jobs) + 1
    for job in jobs:
        job.tracks = count


def _z_order(job: _Job) -> tuple:
    """Z links do not cross: one going right takes a lower jog the further right
    it starts, one going left the further left."""
    return (-job.p0[0] if job.rightward else job.p0[0], job.key)


def _u_order(job: _Job) -> tuple:
    """A short U sits inside a long one."""
    return (job.span[1] - job.span[0], job.span[0], job.key)


def _bands(
    channels: list[tuple[_Job, float, float]],
) -> list[list[tuple[_Job, float, float]]]:
    """Group Z links whose jogs could meet: their channels overlap in height and
    their spans in width, directly or through another link."""
    groups = [[c] for c in sorted(channels, key=lambda c: c[0].key)]
    merged = True
    while merged:
        merged = False
        for i, j in combinations(range(len(groups)), 2):
            if any(
                a[1] < b[2] and b[1] < a[2] and _overlaps(a[0].span, b[0].span)
                for a in groups[i]
                for b in groups[j]
            ):
                groups[i] += groups.pop(j)
                merged = True
                break
    return groups


def _clusters(
    bases: list[tuple[_Job, float]], near: float
) -> list[list[tuple[_Job, float]]]:
    """Group U links whose bases lie within ``near`` of the next one's."""
    groups: list[list[tuple[_Job, float]]] = []
    for item in sorted(bases, key=lambda b: (b[1], b[0].key)):
        if groups and item[1] - groups[-1][-1][1] <= near:
            groups[-1].append(item)
        else:
            groups.append([item])
    return groups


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
    z_channels: dict[bool, list[tuple[_Job, float, float]]] = defaultdict(list)
    u_channels: dict[tuple[bool, int], list[tuple[_Job, float]]] = defaultdict(list)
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
                z_channels[flipped].append((job, low, high))
            elif d0 == d1:
                base = max(p0[1], p1[1]) if d0 == 1 else min(p0[1], p1[1])
                u_channels[(flipped, d0)].append((job, base))
            else:
                loops.append(job)

    for _, channels in sorted(z_channels.items()):
        for band in _bands(channels):
            _place_jogs(band, stub, gap, routes)

    for (_, direction), bases in sorted(u_channels.items()):
        for cluster in _clusters(bases, gap / 2):
            jobs = [job for job, _ in cluster]
            _allocate_tracks(jobs, _u_order)
            outer = (max if direction == 1 else min)(base for _, base in cluster)
            for job in jobs:
                level = outer + direction * (stub + job.track * gap)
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


def _place_jogs(
    band: list[tuple[_Job, float, float]],
    stub: float,
    gap: float,
    routes: dict[str, list[Point]],
) -> None:
    """Give each Z in a band its own jog, within the height all their channels share.

    A channel keeps ``stub`` (at most a quarter of its height) clear of its bars.
    When the channels share no height, each jog takes its own channel's middle
    and is kept inside the channel.
    """
    jobs = [job for job, _, _ in band]
    _allocate_tracks(jobs, _z_order)

    def usable(low: float, high: float) -> tuple[float, float]:
        margin = min(stub, (high - low) / 4)
        return (low + margin, high - margin)

    ranges = {job.key: usable(low, high) for job, low, high in band}
    shared_low = max(low for low, _ in ranges.values())
    shared_high = min(high for _, high in ranges.values())
    tracks = jobs[0].tracks
    for job in jobs:
        low, high = ranges[job.key]
        if shared_low <= shared_high:
            centre, room = (shared_low + shared_high) / 2, shared_high - shared_low
        else:
            centre, room = (low + high) / 2, high - low
        step = min(gap, room / (tracks - 1)) if tracks > 1 else 0.0
        jog = centre + (job.track - (tracks - 1) / 2) * step
        jog = max(low, min(high, jog))
        routes[job.key] = _finish(
            job, [job.p0, (job.p0[0], jog), (job.p1[0], jog), job.p1]
        )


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
