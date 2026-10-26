# Styles for papers

`style=` takes a preset sized to a publisher's column, its grayscale twin, or a
`Style` of your own. Text, lines and markers are sized in points at the
*printed* size: a 7 pt label is 7 pt on the page. The height follows the shape
of the drawing, within limits.

| Preset | Width | Grayscale twin |
| --- | --- | --- |
| `ieee_1col` (default) | 88.9 mm | `ieee_1col_gray` |
| `ieee_2col` | 181.9 mm | `ieee_2col_gray` |
| `elsevier_1col` | 90 mm | `elsevier_1col_gray` |
| `elsevier_1_5col` | 140 mm | `elsevier_1_5col_gray` |
| `elsevier_2col` | 190 mm | `elsevier_2col_gray` |
| `screen` | 203 mm | `screen_gray` |

```python exec="on" source="above" html="1" session="style"
from lazycim.demo import load_toy
from lazycim.viz import Style, draw

repo = load_toy()

figure = draw(repo, style="ieee_2col")
assert round(figure.scene.width / 72 * 25.4, 1) == 181.9
```

Voltages get fixed Okabe-Ito colours, chosen to stay apart under colour
blindness, by voltage band rather than by rank: a 420 kV line has the same colour
in every figure. A `_gray` preset separates the bands by dash pattern and node
marker as well as by shade, so the figure survives a black-and-white printer.

```python exec="on" source="above" html="1" session="style"
gray = draw(repo, style="ieee_1col_gray")

lines = gray.scene.of_kind("branch")
assert all(line.color[1:3] == line.color[3:5] == line.color[5:7] for line in lines)
print(gray.to_svg())
```

Adjust a preset with `with_`, which returns a copy:

```python exec="on" source="above" html="1" session="style"
from lazycim.viz.style import PRESETS

mine = PRESETS["ieee_1col"].with_(width_in=5.0, font_size=8.0, grayscale=True)
assert draw(repo, style=mine).scene.width == 360.0
```

## Labels

| `labels=` | Labels |
| --- | --- |
| `"stations"` (topology default) | one per substation, at its highest-voltage node |
| `"nodes"` (single-line diagram default) | every node, or every bar |
| `"none"` | nothing |

Labels never overlap each other or the markers, and keep off the lines where
they can. A label with no room nearby is left out with `overlap="drop"`, the
default, and listed in `figure.scene.meta["dropped_labels"]`; with
`overlap="keep"` it is pushed further out on a leader line instead.

```python exec="on" source="above" html="1" session="style"
crowded = draw(repo, labels="nodes", overlap="keep", legend=False)
assert crowded.scene.meta["dropped_labels"] == []
```

`legend=False` leaves out the legend of voltages and equipment, and `title=`
puts a title above the drawing.
