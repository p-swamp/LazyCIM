"""Map projections: how longitude and latitude become a flat drawing.

A :class:`Projection` is chosen once, for the geographic layout, and kept in the
:class:`~lazycim.viz.layout.Layout` it makes, so anything drawn on the map later
(land, say) goes through the very same formula. The built-ins are pure Python,
on a sphere, which is all a schematic map of a grid needs:

* ``"equirectangular"``: longitude shrunk by the cosine of the centre latitude.
  True to scale along that latitude, and the default.
* ``"mercator"``: conformal (shapes are kept everywhere); high latitudes are
  drawn larger.
* ``"lambert"``: Lambert conformal conic, on two standard parallels picked from
  the grid's span of latitude unless given. Conformal, and true to scale
  between the parallels: the usual choice for a country in mid latitudes.
* ``"transverse_mercator"``: conformal, true along a central meridian, for a grid
  that runs north to south. ``"utm"`` is the same, on the central meridian of
  the UTM zone the grid's centre falls in.
* ``"native"``: the positions as the model states them, unprojected.

With the optional ``geo`` extra (pyproj), any coordinate system pyproj knows is a
projection too: ``Projection.of("EPSG:3035")``.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import math
from collections.abc import Callable, Iterable
from dataclasses import dataclass, replace
from functools import cache
from typing import Any

__all__ = ["PROJECTIONS", "Projection"]

Point = tuple[float, float]

#: The projections by name. ``"auto"`` is equirectangular for longitude and
#: latitude, and ``"native"`` for positions already on a plane.
PROJECTIONS: tuple[str, ...] = (
    "auto",
    "equirectangular",
    "mercator",
    "lambert",
    "transverse_mercator",
    "utm",
    "native",
)

#: The earth's radius on the sphere the conformal projections use (metres).
_RADIUS = 6_371_000.0
#: The latitude a Mercator map stops at, as web maps do (degrees).
_MERCATOR_EDGE = 85.05
#: How far inside the span of latitude Lambert's standard parallels sit.
_PARALLEL_INSET = 1 / 6


#: What to install for coordinate systems beyond the built-ins.
_GEO_HINT = "pip install 'LazyCIM[geo]'"


@cache
def transformer(source: str, target: str) -> Callable[[float, float], Point]:
    """``(x, y)`` in one coordinate system to ``(x, y)`` in another, by pyproj.

    Coordinates are taken and given as ``(x, y)``: longitude first for
    geographic systems, whatever order their definition states.

    Raises
    ------
    ValueError
        When pyproj is not installed, or does not know a system.
    """
    try:
        from pyproj import Transformer
        from pyproj.exceptions import CRSError
    except ImportError:
        raise ValueError(
            f"Converting {source} to {target} needs pyproj ({_GEO_HINT})."
        ) from None
    try:
        convert = Transformer.from_crs(source, target, always_xy=True).transform
    except CRSError as error:
        raise ValueError(
            f"pyproj cannot convert {source} to {target}: {error}"
        ) from None
    return lambda x, y: tuple(convert(x, y))  # type: ignore[return-value]


def _isometric(lat: float) -> float:
    """``tan(π/4 + φ/2)`` for a latitude in degrees, kept off the poles."""
    clamped = max(-_MERCATOR_EDGE, min(_MERCATOR_EDGE, lat))
    return math.tan(math.pi / 4 + math.radians(clamped) / 2)


@dataclass(frozen=True)
class Projection:
    """A map projection, with the parameters it was fitted to.

    Attributes
    ----------
    name : str
        One of :data:`PROJECTIONS` other than ``"auto"``.
    center : tuple[float, float] | None
        ``(longitude, latitude)`` the map is centred on, in degrees. ``None``
        until :meth:`fitted` takes it from the data.
    parallels : tuple[float, float] | None
        Lambert's two standard parallels, in degrees.
    crs : str | None
        For ``name="crs"``: the coordinate system to draw in, as pyproj names it
        (``"EPSG:3035"``). Make one with :meth:`of`.

    Examples
    --------
    >>> Projection("lambert").fitted([(5.0, 58.0), (12.0, 64.0)]).parallels
    (59.0, 63.0)
    """

    name: str
    center: Point | None = None
    parallels: Point | None = None
    crs: str | None = None

    def __post_init__(self) -> None:
        if self.name == "crs":
            if not self.crs:
                raise ValueError("A 'crs' projection names its coordinate system.")
            return
        if self.name not in PROJECTIONS or self.name == "auto":
            choices = [p for p in PROJECTIONS if p != "auto"]
            raise ValueError(
                f"Unknown projection {self.name!r}; use one of {choices}, or a "
                f"coordinate system such as 'EPSG:3035' ({_GEO_HINT})."
            )

    @classmethod
    def of(cls, value: Any) -> Projection:
        """A projection from a built-in name, a coordinate system, or a projection.

        A coordinate system is anything pyproj reads: ``"EPSG:3035"``, a WKT or
        PROJ string, a ``pyproj.CRS``.

        Raises
        ------
        ValueError
            For a name that is neither, or a coordinate system without pyproj.
        """
        if isinstance(value, Projection):
            return value
        if isinstance(value, str) and value in PROJECTIONS:
            return cls(value)
        try:
            from pyproj import CRS
            from pyproj.exceptions import CRSError
        except ImportError:
            raise ValueError(
                f"Unknown projection {value!r}. Built in are "
                f"{[p for p in PROJECTIONS if p != 'auto']}; a coordinate system "
                f"needs pyproj ({_GEO_HINT})."
            ) from None
        try:
            crs = CRS.from_user_input(value)
        except CRSError:
            raise ValueError(
                f"Unknown projection {value!r}; use one of "
                f"{[p for p in PROJECTIONS if p != 'auto']}, or a coordinate system "
                "pyproj knows."
            ) from None
        return cls("crs", crs=crs.to_string())

    # ------------------------------------------------------
    # Fitting to the data
    # ------------------------------------------------------

    def fitted(self, points: Iterable[Point]) -> Projection:
        """The projection with the parameters it was not given taken from the data.

        The centre is the middle of the points' span; Lambert's parallels sit a
        sixth of the way in from each end of their span of latitude.
        """
        points = list(points)
        if not points or self.name in ("native", "crs"):
            return self
        lons = [lon for lon, _ in points]
        lats = [lat for _, lat in points]
        center = self.center or (
            (min(lons) + max(lons)) / 2,
            (min(lats) + max(lats)) / 2,
        )
        parallels = self.parallels
        if self.name == "lambert" and parallels is None:
            low, high = min(lats), max(lats)
            inset = (high - low) * _PARALLEL_INSET
            parallels = (round(low + inset, 6), round(high - inset, 6))
        return replace(self, center=center, parallels=parallels)

    # ------------------------------------------------------
    # Projecting
    # ------------------------------------------------------

    def forward(self, lon: float, lat: float) -> Point:
        """Where a longitude and latitude, in degrees, fall on the drawing.

        Units are the projection's own: degrees for equirectangular and
        Mercator, metres on the sphere for the others. Only their proportions
        matter, since a drawing is scaled to its page.
        """
        if self.name == "native":
            return (lon, lat)
        if self.name == "crs":
            return transformer("EPSG:4326", str(self.crs))(lon, lat)
        lon0, lat0 = self.center or (0.0, 0.0)
        if self.name == "equirectangular":
            return (lon * math.cos(math.radians(lat0)), lat)
        if self.name == "mercator":
            # Its y already stretches by sec(lat), so x must not shrink as well.
            return (lon, math.degrees(math.log(_isometric(lat))))
        if self.name == "lambert":
            return self._lambert(lon, lat, lon0, lat0)
        return self._transverse(lon, lat, self._meridian(lon0), lat0)

    def _meridian(self, lon0: float) -> float:
        if self.name != "utm":
            return lon0
        zone = math.floor((lon0 + 180.0) / 6.0) % 60 + 1
        return -183.0 + 6.0 * zone

    def _lambert(self, lon: float, lat: float, lon0: float, lat0: float) -> Point:
        first, second = self.parallels or (lat0, lat0)
        phi1, phi2 = math.radians(first), math.radians(second)
        if math.isclose(first, second):
            n = math.sin(phi1)
        else:
            n = math.log(math.cos(phi1) / math.cos(phi2)) / math.log(
                _isometric(second) / _isometric(first)
            )
        if abs(n) < 1e-9:  # parallels at the equator: the cone is a cylinder
            return Projection("mercator").forward(lon - lon0, lat)
        f = math.cos(phi1) * _isometric(first) ** n / n
        rho = _RADIUS * f / _isometric(lat) ** n
        rho0 = _RADIUS * f / _isometric(lat0) ** n
        theta = n * math.radians(lon - lon0)
        return (rho * math.sin(theta), rho0 - rho * math.cos(theta))

    @staticmethod
    def _transverse(lon: float, lat: float, lon0: float, lat0: float) -> Point:
        phi, dlam = math.radians(lat), math.radians(lon - lon0)
        b = max(-1 + 1e-12, min(1 - 1e-12, math.cos(phi) * math.sin(dlam)))
        x = _RADIUS * math.atanh(b)
        y = _RADIUS * (math.atan2(math.tan(phi), math.cos(dlam)) - math.radians(lat0))
        return (x, y)

    # ------------------------------------------------------
    # The sidecar
    # ------------------------------------------------------

    def to_dict(self) -> dict[str, Any]:
        """What the layout sidecar keeps of it."""
        found: dict[str, Any] = {"name": self.name}
        if self.center is not None:
            found["center"] = list(self.center)
        if self.parallels is not None:
            found["parallels"] = list(self.parallels)
        if self.crs is not None:
            found["crs"] = self.crs
        return found

    @classmethod
    def from_dict(cls, data: dict[str, Any]) -> Projection:
        """Read back what :meth:`to_dict` wrote."""
        center, parallels = data.get("center"), data.get("parallels")
        return cls(
            data["name"],
            None if center is None else (float(center[0]), float(center[1])),
            None if parallels is None else (float(parallels[0]), float(parallels[1])),
            data.get("crs"),
        )
