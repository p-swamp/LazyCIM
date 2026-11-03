"""The legend, colour bars and title around a drawing."""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections import defaultdict
from dataclasses import dataclass

from lazycim.viz.builder.ink import BAR_HEIGHT, EDGE, SWATCH, Z_LINE, Z_NODE
from lazycim.viz.builder.state import SceneState
from lazycim.viz.scene import Colorbar, Marker, Polyline, Text, text_extent
from lazycim.viz.style import VoltageStyle


@dataclass(frozen=True)
class LegendItem:
    label: str
    kind: str  # "line" or "symbol"
    color: str = "#000000"
    dashes: tuple[float, ...] | None = None
    marker: str = "o"
    symbol: str = ""
    width: float = 1.0
    #: An attachment's symbol, turned upright as it hangs below a node.
    upright: bool = False


class LegendLayer(SceneState):
    """The part of a scene builder that draws the legend and title; mixed into it."""

    def _legend_row_height(self) -> float:
        return self.style.legend_size * 1.7

    def _colorbar_block(self) -> float:
        size = self.style.legend_size
        return BAR_HEIGHT + size * 2.9 + 5.0

    def _legend_items(self) -> list[LegendItem]:
        style = self.style
        items: list[LegendItem] = []

        bands: dict[tuple, list[float]] = defaultdict(list)
        looks: dict[tuple, VoltageStyle] = {}
        voltages = {
            kv
            for kv in (
                *(n.nominal_kv for n in self.graph.nodes.values()),
                *(b.nominal_kv for b in self.graph.branches.values()),
            )
            if kv is not None
        }
        colour_only = bool(self.node_values) and bool(self.branch_values)
        if not colour_only:
            for kv in sorted(voltages, reverse=True):
                look = style.voltage_style(kv)
                key = (look.color, look.dashes, look.marker)
                bands[key].append(kv)
                looks[key] = look
            for key, members in bands.items():
                look = looks[key]
                label = (
                    "/".join(f"{kv:g}" for kv in sorted(members, reverse=True)) + " kV"
                )
                items.append(
                    LegendItem(
                        label,
                        "line",
                        look.color,
                        look.dashes,
                        look.marker,
                        width=style.line_width * look.width_scale,
                    )
                )

        kinds = {b.kind for b in self.graph.branches.values()}
        if "transformer" in kinds:
            items.append(LegendItem("Transformer", "symbol", symbol="transformer"))
        if "series_compensator" in kinds:
            items.append(
                LegendItem("Series compensator", "symbol", symbol="series_compensator")
            )
        switches = [b for b in self.graph.branches.values() if b.kind == "switch"]
        if any(b.closed is not False for b in switches):
            items.append(LegendItem("Closed switch", "symbol", symbol="switch_closed"))
        if any(b.closed is False for b in switches):
            items.append(LegendItem("Open switch", "symbol", symbol="switch_open"))
        if self.flows:
            items.append(LegendItem("Power flow", "symbol", symbol="arrow"))
        present = (
            {a.kind for a in self.graph.attachments.values()}
            if self.show_attachments
            else set()
        )
        for kind, label in (
            ("load", "Load"),
            ("generator", "Generator"),
            ("shunt", "Shunt"),
        ):
            if kind in present:
                items.append(
                    LegendItem(
                        label,
                        "symbol",
                        symbol=self._attachment_symbol(kind),
                        upright=True,
                    )
                )
        return items

    def _legend_rows(
        self, items: list[LegendItem], available: float
    ) -> list[list[LegendItem]]:
        rows: list[list[LegendItem]] = []
        used = 0.0
        for item in items:
            width = self._item_width(item)
            if not rows or used + width > available:
                rows.append([])
                used = 0.0
            rows[-1].append(item)
            used += width
        return rows

    def _item_width(self, item: LegendItem) -> float:
        return SWATCH + 3.0 + text_extent(item.label, self.style.legend_size)[0] + 9.0

    def _legend(self, items: list[LegendItem]) -> None:
        style = self.style
        rows = self._legend_rows(items, self.width - 2 * style.margin_pt)
        row_height = self._legend_row_height()
        for row_index, row in enumerate(reversed(rows)):
            y = style.margin_pt + row_height * (row_index + 0.5)
            x = style.margin_pt
            for item in row:
                self._legend_item(item, x, y)
                x += self._item_width(item)

    def _legend_item(self, item: LegendItem, x: float, y: float) -> None:
        style = self.style
        centre = x + SWATCH / 2
        if item.kind == "line":
            self.primitives.append(
                Polyline(
                    ((x, y), (x + SWATCH, y)),
                    item.color,
                    item.width,
                    item.dashes,
                    z=Z_LINE,
                    kind="legend",
                )
            )
            self.primitives.append(
                Marker(
                    (centre, y),
                    style.node_size * 0.8,
                    item.marker,
                    item.color,
                    EDGE,
                    z=Z_NODE,
                    kind="legend",
                )
            )
        else:
            size = style.legend_size * 1.5
            self._symbol(
                item.symbol,
                (centre, y),
                size,
                rotation=90.0 if item.upright else 0.0,
                kind="legend",
                reserve=False,
            )
        self.primitives.append(
            Text(
                (x + SWATCH + 3.0, y),
                item.label,
                style.legend_size,
                ha="left",
                halo=False,
                kind="legend",
            )
        )

    def _colorbars(self) -> None:
        style = self.style
        width = min(0.6 * (self.width - 2 * style.margin_pt), 170.0)
        x = (self.width - width) / 2
        block = self._colorbar_block()
        for index, values in enumerate(self.used_values):
            low, high = values.limits()
            base = style.margin_pt + self.legend_height + block * index
            self.primitives.append(
                Colorbar(
                    (x, base + style.legend_size * 1.5 + 1.0),
                    width,
                    BAR_HEIGHT,
                    values.cmap,
                    low,
                    high,
                    values.label,
                    style.grayscale,
                    style.legend_size,
                    id=values.label or None,
                )
            )

    def _title(self) -> None:
        if not self.title:
            return
        self.primitives.append(
            Text(
                (
                    self.width / 2,
                    self.height - self.style.margin_pt - self.style.title_size * 0.7,
                ),
                self.title,
                self.style.title_size,
                bold=True,
                halo=False,
                kind="title",
            )
        )
