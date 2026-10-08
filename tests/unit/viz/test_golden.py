"""Golden scenes: whole drawings pinned as rounded, readable text.

A golden catches the change nobody meant: a port that moved, a symbol that
turned, a colour that shifted. Structural tests carry most of the weight; these
are the safety net.

To accept an intended change, regenerate with ``LAZYCIM_UPDATE_GOLDEN=1`` and
read the diff before committing it.
"""

from __future__ import annotations

import dataclasses
import json
import os
from pathlib import Path

import pytest

from lazycim.viz import overlay
from lazycim.viz.layout import Layout
from lazycim.viz.overlay import FlowArrows
from lazycim.viz.scene import Scene
from lazycim.viz.sld.builder import build_sld_scene
from lazycim.viz.topology import build_topology_scene

from .kundur import kundur_graph, kundur_layout

GOLDEN = Path(__file__).parent / "golden"


def _round(value):
    if isinstance(value, float):
        return round(value, 2) + 0.0
    if isinstance(value, tuple | list):
        return [_round(v) for v in value]
    if isinstance(value, dict):
        return {k: _round(v) for k, v in value.items()}
    return value


def dump(scene: Scene) -> str:
    """The scene as text: its size, then one line of JSON per primitive, in order."""
    lines = [
        json.dumps({"width": round(scene.width, 2), "height": round(scene.height, 2)})
    ]
    for primitive in scene.primitives:
        record = {"type": type(primitive).__name__, **dataclasses.asdict(primitive)}
        lines.append(json.dumps(_round(record), sort_keys=True))
    return "\n".join(lines) + "\n"


def check(name: str, scene: Scene) -> None:
    path = GOLDEN / f"{name}.jsonl"
    text = dump(scene)
    if os.environ.get("LAZYCIM_UPDATE_GOLDEN"):
        GOLDEN.mkdir(exist_ok=True)
        path.write_bytes(text.encode("utf-8"))
        pytest.skip(f"regenerated {path.name}")
    assert path.exists(), f"{path.name} is missing; run with LAZYCIM_UPDATE_GOLDEN=1"
    assert text == path.read_text(encoding="utf-8")


def test_the_two_area_diagram_is_unchanged():
    scene = build_sld_scene(
        kundur_graph(),
        kundur_layout(),
        style="ieee_2col",
        title="Two-area system",
        overlays=[
            overlay.callout("TCSC", near="L8-9a"),
            overlay.callout("P-POD", near="9", to="L9-10"),
            overlay.brace("1", "2", "5", "6", label="Area 1"),
            overlay.brace("3", "4", "10", "11", label="Area 2"),
        ],
    )

    check("kundur_two_area", scene)


def test_the_two_area_diagram_in_grayscale_is_unchanged():
    scene = build_sld_scene(
        kundur_graph(), kundur_layout(), style="ieee_1col", grayscale=True
    )

    check("kundur_two_area_gray_1col", scene)


def test_a_dump_is_stable_text():
    scene = build_sld_scene(kundur_graph(), kundur_layout())

    assert dump(scene) == dump(scene)
    assert "\r" not in dump(scene)
    assert dump(scene).endswith("\n")


# ======================================================
# The topology drawing
# ======================================================

TOPOLOGY_POSITIONS = {
    "A": (0.0, 3.0),
    "B": (4.0, 3.0),
    "C": (2.0, 3.0),
    "D": (2.0, 1.5),
    "E": (2.0, 0.0),
}


def test_the_plain_topology_drawing_is_unchanged(small_grid):
    graph = small_grid.subgraph(set(TOPOLOGY_POSITIONS))

    scene = build_topology_scene(
        graph, Layout(TOPOLOGY_POSITIONS), style="ieee_1col", title="Plain"
    )

    check("topology_plain_1col", scene)


def test_the_topology_drawing_with_every_overlay_is_unchanged(small_grid):
    graph = small_grid.subgraph(set(TOPOLOGY_POSITIONS))

    scene = build_topology_scene(
        graph,
        Layout(TOPOLOGY_POSITIONS, waypoints={"DE": [(3.0, 0.75)]}),
        style="ieee_2col",
        overlays=[
            overlay.values({"A": 1.0, "B": 3.0}, label="Angle"),
            overlay.values({"AB": 0.4, "BC": 0.9}, label="Loading"),
            overlay.highlight("CA", "D"),
            overlay.annotate("D", "N-1"),
            overlay.region("D", "E", label="Feeder"),
            overlay.outline("Grid"),
            overlay.mark("AB", "fault"),
            overlay.mark("E", "outage"),
            overlay.callout("Check", near="C", to="T1", side="above"),
            overlay.brace("A", "B", label="Area", side="above"),
            FlowArrows({"AB": 5.0, "BC": -2.0, "T1": 1.0, "DE": 3.0}),
        ],
    )

    check("topology_overlays_2col", scene)


def test_the_topology_drawing_in_grayscale_without_attachments_is_unchanged(small_grid):
    graph = small_grid.subgraph(set(TOPOLOGY_POSITIONS))

    scene = build_topology_scene(
        graph,
        Layout(TOPOLOGY_POSITIONS),
        style="ieee_2col",
        grayscale=True,
        labels="nodes",
        attachments=False,
    )

    check("topology_gray_nodes_2col", scene)
