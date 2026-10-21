"""The Layout container and its JSON sidecar."""

from __future__ import annotations

import json

import pytest

from lazycim.viz.layout import Layout

# ======================================================
# The container
# ======================================================


def test_a_layout_maps_ids_to_positions():
    layout = Layout({"a": (0.0, 1.0), "b": (2.0, 3.0)})

    assert layout["a"] == (0.0, 1.0)
    assert "b" in layout
    assert "c" not in layout
    assert len(layout) == 2


def test_an_unknown_id_is_a_key_error():
    with pytest.raises(KeyError):
        Layout()["nope"]


def test_update_moves_and_adds_nodes_in_place():
    layout = Layout({"a": (0, 0)})

    returned = layout.update({"a": (5, 5), "b": (1, 1)})

    assert returned is layout
    assert layout["a"] == (5.0, 5.0)
    assert layout["b"] == (1.0, 1.0)


def test_positions_are_stored_as_float_pairs():
    layout = Layout({"a": [1, 2]})

    assert layout["a"] == (1.0, 2.0)
    assert isinstance(layout["a"], tuple)


def test_a_malformed_position_is_refused():
    with pytest.raises(ValueError, match="position"):
        Layout({"a": (1, 2, 3)})


def test_bounds_cover_positions_and_waypoints():
    layout = Layout({"a": (0, 0), "b": (4, 2)}, waypoints={"e": [(-1, 5)]})

    assert layout.bounds() == (-1.0, 0.0, 4.0, 5.0)


def test_the_bounds_of_an_empty_layout_are_refused():
    with pytest.raises(ValueError, match="empty"):
        Layout().bounds()


def test_restricting_keeps_only_the_requested_ids():
    layout = Layout(
        {"a": (0, 0), "b": (1, 1)},
        waypoints={"e1": [(0, 1)], "e2": [(1, 0)]},
    )

    kept = layout.restricted(["a"], waypoints=["e1"])

    assert set(kept.positions) == {"a"}
    assert set(kept.waypoints) == {"e1"}
    assert len(layout) == 2


def test_missing_lists_the_ids_without_a_position():
    layout = Layout({"a": (0, 0)})

    assert layout.missing(["a", "b", "c"]) == ["b", "c"]


def test_copying_does_not_share_the_dictionaries():
    layout = Layout({"a": (0, 0)})
    clone = layout.copy()

    clone.update({"a": (9, 9)})

    assert layout["a"] == (0.0, 0.0)


# ======================================================
# The sidecar file
# ======================================================


def test_a_layout_survives_a_round_trip(tmp_path):
    layout = Layout(
        {"a": (0.5, -1.25), "b": (3, 4)},
        waypoints={"e": [(1, 1), (2, 3)]},
    )

    layout.save(tmp_path / "grid.layout.json")
    loaded = Layout.load(tmp_path / "grid.layout.json")

    assert loaded.positions == layout.positions
    assert loaded.waypoints == layout.waypoints


def test_saving_returns_the_path_written(tmp_path):
    path = Layout({"a": (0, 0)}).save(tmp_path / "x.json")

    assert path == tmp_path / "x.json"
    assert path.exists()


def test_a_layout_no_longer_records_a_coordinate_system():
    with pytest.raises(TypeError):
        Layout({"a": (0, 0)}, coordinate_system="geographic")


def test_the_sidecar_is_readable_json_keyed_by_id(tmp_path):
    Layout({"a": (1, 2)}).save(tmp_path / "x.json")

    document = json.loads((tmp_path / "x.json").read_text(encoding="utf-8"))

    assert document["format"] == "lazycim-layout"
    assert document["version"] == 2
    assert "coordinate_system" not in document
    assert document["positions"] == {"a": [1.0, 2.0]}


def test_the_sidecar_is_stable_so_it_diffs_cleanly(tmp_path):
    first = tmp_path / "a.json"
    second = tmp_path / "b.json"
    Layout({"b": (1, 1), "a": (0, 0)}).save(first)
    Layout({"a": (0, 0), "b": (1, 1)}).save(second)

    assert first.read_bytes() == second.read_bytes()
    assert first.read_bytes().endswith(b"\n")
    assert b"\r" not in first.read_bytes()


def test_loading_something_that_is_not_a_layout_is_refused(tmp_path):
    path = tmp_path / "other.json"
    path.write_text('{"hello": 1}', encoding="utf-8")

    with pytest.raises(ValueError, match="not a LazyCIM layout"):
        Layout.load(path)


def test_a_newer_sidecar_version_is_refused(tmp_path):
    path = tmp_path / "future.json"
    path.write_text(
        '{"format": "lazycim-layout", "version": 99, "positions": {}}',
        encoding="utf-8",
    )

    with pytest.raises(ValueError, match="version 99"):
        Layout.load(path)


def test_a_sidecar_with_no_waypoints_loads_with_none(tmp_path):
    path = tmp_path / "min.json"
    path.write_text(
        '{"format": "lazycim-layout", "version": 2, "positions": {"a": [1, 2]}}',
        encoding="utf-8",
    )

    assert Layout.load(path).waypoints == {}


def test_a_version_1_sidecar_still_loads_with_its_short_orientations(tmp_path):
    path = tmp_path / "old.json"
    path.write_text(
        '{"format": "lazycim-layout", "version": 1, "coordinate_system": "abstract",'
        ' "positions": {"a": [1, 2], "b": [3, 4]},'
        ' "bars": {"a": ["h", 2.0], "b": ["v", 3.0]}}',
        encoding="utf-8",
    )

    loaded = Layout.load(path)

    assert loaded.bars == {"a": ("horizontal", 2.0), "b": ("vertical", 3.0)}


# ======================================================
# Bars
# ======================================================


def test_a_bar_has_an_orientation_and_a_length():
    layout = Layout({"a": (0, 0)}, bars={"a": ("horizontal", 40)})

    assert layout.bars == {"a": ("horizontal", 40.0)}


@pytest.mark.parametrize("orientation", ["x", "h", ""])
def test_an_unknown_orientation_is_refused(orientation):
    with pytest.raises(ValueError, match="orientation"):
        Layout({"a": (0, 0)}, bars={"a": (orientation, 10)})


@pytest.mark.parametrize("length", [0, -5])
def test_a_bar_must_have_a_positive_length(length):
    with pytest.raises(ValueError, match="length"):
        Layout({"a": (0, 0)}, bars={"a": ("vertical", length)})


def test_bars_survive_the_sidecar(tmp_path):
    layout = Layout({"a": (1, 2)}, bars={"a": ("vertical", 30.5)})

    layout.save(tmp_path / "x.json")

    assert Layout.load(tmp_path / "x.json").bars == {"a": ("vertical", 30.5)}


def test_a_sidecar_without_bars_loads_with_none(tmp_path):
    Layout({"a": (1, 2)}).save(tmp_path / "x.json")

    assert Layout.load(tmp_path / "x.json").bars == {}


def test_restricting_keeps_the_bars_of_the_nodes_kept():
    layout = Layout(
        {"a": (0, 0), "b": (1, 1)}, bars={"a": ("horizontal", 4), "b": ("vertical", 6)}
    )

    assert layout.restricted(["b"]).bars == {"b": ("vertical", 6.0)}


def test_copying_does_not_share_bars():
    layout = Layout({"a": (0, 0)}, bars={"a": ("horizontal", 4)})
    clone = layout.copy()
    clone.bars["a"] = ("vertical", 9.0)

    assert layout.bars["a"] == ("horizontal", 4.0)


def test_bounds_reach_the_ends_of_the_bars():
    layout = Layout(
        {"a": (0, 0), "b": (10, 0)}, bars={"a": ("horizontal", 8), "b": ("vertical", 6)}
    )

    assert layout.bounds() == (-4.0, -3.0, 10.0, 3.0)


# ======================================================
# The sidecar text
# ======================================================


def test_the_sidecar_text_is_sorted_two_space_indented_and_ends_in_a_newline(tmp_path):
    layout = Layout({"b": (1, 2), "a": (0, 0)}, waypoints={"e": [(3, 4)]})

    text = layout.save(tmp_path / "x.json").read_text(encoding="utf-8")

    assert text.startswith('{\n  "bars": {},')
    assert '\n  "format": "lazycim-layout",' in text
    assert text.index('"a"') < text.index('"b"')
    assert text.endswith("}\n")


def test_a_copy_does_not_share_waypoints():
    layout = Layout({"a": (0, 0)}, waypoints={"e": [(1, 1)]})

    clone = layout.copy()
    clone.waypoints["e"].append((9.0, 9.0))

    assert layout.waypoints["e"] == [(1.0, 1.0)]
