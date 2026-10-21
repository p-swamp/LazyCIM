"""Scene primitives and the placement of labels."""

from __future__ import annotations

import pytest

from lazycim.viz import draw_topology
from lazycim.viz.declutter import LabelRequest, place_labels
from lazycim.viz.layout import Layout
from lazycim.viz.scene import (
    Marker,
    Polyline,
    Scene,
    SymbolRef,
    Text,
    text_extent,
)
from lazycim.viz.style import Style
from lazycim.viz.topology import build_topology_scene

# ======================================================
# Text
# ======================================================


def test_text_grows_with_its_length_and_size():
    assert text_extent("ABCD", 7)[0] > text_extent("AB", 7)[0]
    assert text_extent("AB", 10)[0] > text_extent("AB", 7)[0]
    assert text_extent("AB", 10)[1] > text_extent("AB", 7)[1]


def test_bold_text_is_wider():
    assert text_extent("AB", 7, bold=True)[0] > text_extent("AB", 7)[0]


def test_a_centred_text_box_is_centred_on_its_position():
    box = Text((50.0, 20.0), "ABCD", 8.0).bbox()
    width, height = text_extent("ABCD", 8.0)

    assert box == pytest.approx(
        (50 - width / 2, 20 - height / 2, 50 + width / 2, 20 + height / 2)
    )


def test_a_left_aligned_text_starts_at_its_position():
    box = Text((50.0, 20.0), "ABCD", 8.0, ha="left").bbox()

    assert box[0] == 50.0


def test_a_text_aligned_to_its_top_hangs_below_its_position():
    box = Text((50.0, 20.0), "ABCD", 8.0, va="top").bbox()

    assert box[3] == 20.0


# ======================================================
# The scene
# ======================================================


def test_a_scene_selects_primitives_by_type_and_kind():
    scene = Scene(
        width=100,
        height=80,
        style=Style(),
        primitives=[
            Polyline(((0, 0), (1, 1)), "#000000", 1.0, kind="branch"),
            Marker((0, 0), 4.0, "o", "#ffffff", "#000000", kind="node"),
            SymbolRef("load", (5, 5), 6.0, kind="attachment"),
        ],
    )

    assert len(scene.of_type(Polyline)) == 1
    assert [p.kind for p in scene.of_kind("node", "attachment")] == [
        "node",
        "attachment",
    ]


def test_drawing_order_follows_z_then_insertion():
    low = Polyline(((0, 0), (1, 1)), "#000000", 1.0, z=1.0, id="first")
    high = Marker((0, 0), 4.0, "o", "#fff", "#000", z=3.0, id="second")
    tie = Polyline(((0, 0), (1, 1)), "#000000", 1.0, z=1.0, id="third")
    scene = Scene(100, 80, Style(), [high, low, tie])

    assert [p.id for p in scene.in_drawing_order()] == ["first", "third", "second"]


# ======================================================
# Placing labels
# ======================================================

BOUNDS = (0.0, 0.0, 200.0, 120.0)


def request(label_id: str, x: float, y: float, text: str = "STATION", **extra):
    return LabelRequest(label_id, text, (x, y), clearance=3.0, size=7.0, **extra)


def overlaps(a, b) -> bool:
    return a[0] < b[2] and b[0] < a[2] and a[1] < b[3] and b[1] < a[3]


def test_a_lone_label_sits_beside_its_node():
    result = place_labels([request("a", 100, 60)], [], [], BOUNDS)

    (text,) = result.texts
    box = text.bbox()
    assert not overlaps(box, (97, 57, 103, 63))
    assert result.leaders == []
    assert result.dropped == []


def test_labels_do_not_overlap_each_other():
    requests = [request(str(i), 100 + 6 * i, 60 + 2 * (i % 3)) for i in range(6)]

    result = place_labels(requests, [], [], BOUNDS, mode="all")

    boxes = [t.bbox() for t in result.texts]
    for i, first in enumerate(boxes):
        for second in boxes[i + 1 :]:
            assert not overlaps(first, second)


def test_labels_avoid_the_markers_they_are_not_for():
    markers = [(60, 57, 66, 63)]  # sits right where an eastern label would go

    result = place_labels([request("a", 50, 60)], markers, [], BOUNDS)

    assert not overlaps(result.texts[0].bbox(), markers[0])


def test_labels_stay_inside_the_figure():
    result = place_labels([request("a", 2, 2), request("b", 198, 118)], [], [], BOUNDS)

    for text in result.texts:
        x0, y0, x1, y1 = text.bbox()
        assert x0 >= BOUNDS[0] and y0 >= BOUNDS[1]
        assert x1 <= BOUNDS[2] and y1 <= BOUNDS[3]


def test_labels_avoid_lines_when_there_is_room():
    line = ((0.0, 60.0), (200.0, 60.0))

    result = place_labels([request("a", 100, 60)], [], [line], BOUNDS)

    box = result.texts[0].bbox()
    assert box[3] < 60.0 or box[1] > 60.0


def test_in_auto_mode_a_label_with_no_room_is_dropped():
    crowd = [request(str(i), 100 + i, 60, "LONG STATION NAME") for i in range(12)]

    result = place_labels(crowd, [], [], (80.0, 40.0, 130.0, 80.0), mode="auto")

    assert result.dropped
    assert len(result.texts) + len(result.dropped) == 12


def test_in_all_mode_nothing_is_dropped():
    crowd = [request(str(i), 100 + i, 60, "LONG STATION NAME") for i in range(12)]

    result = place_labels(crowd, [], [], (0.0, 0.0, 400.0, 300.0), mode="all")

    assert result.dropped == []
    assert len(result.texts) == 12


def test_the_more_important_label_gets_the_better_spot():
    low = request("low", 100, 60, priority=1.0)
    high = request("high", 100, 60, priority=9.0)

    result = place_labels([low, high], [], [], BOUNDS, mode="all")

    placed = {t.id: t for t in result.texts}

    def distance(text):
        return abs(text.bbox()[0] - 100) + abs(text.bbox()[1] - 60)

    assert distance(placed["high"]) <= distance(placed["low"])


def test_a_label_pushed_away_is_tied_to_its_node_by_a_leader():
    crowd = [request(str(i), 100, 60, "LONG STATION NAME") for i in range(4)]

    result = place_labels(crowd, [], [], (0.0, 0.0, 400.0, 300.0), mode="all")

    assert result.leaders
    assert all(leader.kind == "leader" for leader in result.leaders)


def test_an_annotation_is_never_dropped():
    crowd = [request(str(i), 100 + i, 60, "LONG STATION NAME") for i in range(12)]
    crowd.append(request("note", 100, 60, "N-1", kind="annotation", priority=99.0))

    result = place_labels(crowd, [], [], (80.0, 40.0, 130.0, 80.0), mode="auto")

    assert "note" in {t.id for t in result.texts}


def test_placement_is_deterministic():
    requests = [request(str(i), 90 + 5 * i, 60) for i in range(6)]

    first = place_labels(requests, [], [], BOUNDS, mode="all")
    second = place_labels(requests, [], [], BOUNDS, mode="all")

    assert [t.position for t in first.texts] == [t.position for t in second.texts]


def test_the_requested_text_and_style_carry_through():
    result = place_labels(
        [request("a", 100, 60, "NARVIK", color="#112233", bold=True)], [], [], BOUNDS
    )

    text = result.texts[0]
    assert (text.text, text.color, text.bold, text.size) == (
        "NARVIK",
        "#112233",
        True,
        7.0,
    )
    assert text.id == "a"


def test_a_clear_spot_a_little_further_out_beats_a_near_one_on_a_line():
    """Three close lines cross every spot beside the node; one ring out is clear."""
    lines = [((0.0, y), (200.0, y)) for y in (54.0, 60.0, 66.0)]

    result = place_labels([request("a", 100, 60, "AB")], [], lines, BOUNDS)

    (text,) = result.texts
    _, y0, _, y1 = text.bbox()
    assert not any(y0 < y < y1 for _, (_, y) in lines)
    assert result.leaders


def test_an_unknown_mode_is_refused():
    with pytest.raises(ValueError, match="mode"):
        place_labels([], [], [], BOUNDS, mode="sometimes")


def test_an_annotation_looks_further_out_than_a_plain_label_would():
    """Boxed in close by obstacles, a note still finds room beyond them."""
    wall = [(75.0, 35.0, 125.0, 85.0)]
    note = request("note", 100, 60, "N-1", kind="annotation")

    result = place_labels([note], wall, [], BOUNDS, mode="auto")

    assert [t.id for t in result.texts] == ["note"]
    assert result.leaders


def test_a_colour_bar_gives_the_colour_at_a_fraction_of_its_length():
    from lazycim.viz.scene import Colorbar

    bar = Colorbar((0, 0), 10.0, 5.0, "cividis", 0.0, 1.0)

    assert bar.color_at(0.0) != bar.color_at(1.0)
    assert bar.color_at(0.5).startswith("#") and len(bar.color_at(0.5)) == 7


def test_a_grayscale_colour_bar_runs_from_light_to_dark():
    from lazycim.viz.scene import Colorbar

    bar = Colorbar((0, 0), 10.0, 5.0, "cividis", 0.0, 1.0, grayscale=True)

    assert bar.color_at(0.0) == "#d9d9d9"
    assert bar.color_at(1.0) == "#0d0d0d"


def test_a_label_can_be_confined_to_one_direction():
    above = LabelRequest("a", "NOTE", (100, 60), 3.0, 7.0, directions=((0, 1),))

    result = place_labels([above], [], [], BOUNDS)

    (text,) = result.texts
    assert text.bbox()[1] >= 60.0  # entirely above the anchor


def test_a_label_confined_to_a_direction_moves_further_out_rather_than_elsewhere():
    wall = [(80.0, 62.0, 120.0, 75.0)]  # sits just above the anchor
    above = LabelRequest(
        "a", "NOTE", (100, 60), 3.0, 7.0, kind="annotation", directions=((0, 1),)
    )

    result = place_labels([above], wall, [], BOUNDS)

    (text,) = result.texts
    assert text.bbox()[1] >= 75.0


# ======================================================
# Figure and text details
# ======================================================


def test_a_saved_png_is_opaque_unless_asked_otherwise(small_grid, tmp_path):
    import matplotlib.image as mpimg

    figure = draw_topology(small_grid)

    opaque = mpimg.imread(figure.save(tmp_path / "opaque.png"))
    clear = mpimg.imread(figure.save(tmp_path / "clear.png", transparent=True))

    assert opaque[0, 0, 3] == 1.0
    assert clear[0, 0, 3] == 0.0


def test_bold_text_is_wider_in_its_box():
    plain = Text((50.0, 20.0), "ABCD", 8.0)
    bold = Text((50.0, 20.0), "ABCD", 8.0, bold=True)

    assert bold.bbox()[2] - bold.bbox()[0] > plain.bbox()[2] - plain.bbox()[0]


def test_a_right_aligned_text_ends_at_its_position():
    box = Text((50.0, 20.0), "ABCD", 8.0, ha="right").bbox()

    assert box[2] == 50.0
    assert box[0] < 50.0


def test_a_scene_builds_for_the_same_arguments_the_same_way(small_grid):
    positions = Layout({n: (float(i), 0.0) for i, n in enumerate("ABCDEF")})

    assert (
        build_topology_scene(small_grid, positions).primitives
        == build_topology_scene(small_grid, positions).primitives
    )
