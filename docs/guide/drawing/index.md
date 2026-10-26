# Drawing in five minutes

LazyCIM draws a model as a figure for a paper or a notebook: a topology graph,
a map, or a single-line diagram, in PDF, SVG, PNG, TikZ or interactive HTML.

```bash
pip install 'LazyCIM[viz]'
```

```python exec="on" session="quick"
import os
import tempfile

_home = os.getcwd()
os.chdir(tempfile.mkdtemp())  # the examples save files; keep them out of the docs
```

Draw a model, and save it:

```python exec="on" source="above" session="quick"
from lazycim.demo import load_nordic44
from lazycim.viz import draw

repo = load_nordic44()

figure = draw(repo, style="ieee_2col", title="Nordic44")
figure.save("nordic44.pdf")
```

```python exec="on" html="1" session="quick"
assert len(figure.graph.nodes) == 45
print(figure.to_svg())
```

The same model three other ways: on its coordinates, as a single-line diagram
on the model's own drawing, and with the solved case on top:

```python exec="on" source="above" session="quick"
on_a_map = draw(repo, level="substation", layout="geographic")
diagram = draw(repo, kind="sld", level="substation", layout="diagram")
solved = draw(repo, layout="diagram").values("voltage").flows()
```

```python exec="on" html="1" session="quick"
print('<div style="display: flex; flex-wrap: wrap; gap: 1rem">')
for shown in (on_a_map, diagram, solved):
    print(shown.to_svg())
print("</div>")
assert solved.scene.of_kind("flow_arrow")
```

The extension picks the format: `.pdf`, `.svg` and `.png` for papers and slides,
`.tex` and `.tikz` for LaTeX, `.html` for a page you can pan, zoom and hover.

```python exec="on" source="above" session="quick"
for name in ("nordic44.svg", "nordic44.png", "nordic44.tikz", "nordic44.html"):
    figure.save(name)
```

```python exec="on" session="quick"
assert all(os.path.exists(n) for n in ("nordic44.pdf", "nordic44.html"))
os.chdir(_home)
```

*The figures on this page are drawn from the Nordic44 test model, Statnett SF,
licensed CC BY-NC-SA 4.0.*

## Where next

- [Choosing what to draw](select.md): part of a grid, by query, voltage or
  neighbourhood; buses, nodes or substations.
- [Placing it](layout.md): automatic layouts, the model's own coordinates and
  diagrams, and positions you tune by hand.
- [Single-line diagrams](sld.md): bars, ports and orthogonal links.
- [Results and notes](results.md): values, flows, highlights, callouts, regions,
  braces and marks.
- [Styles for papers](style.md): column widths, grayscale, fonts and labels.
- [Output formats](output.md): files, LaTeX, Plotly, and testing a figure.
- [A kind of your own](kinds.md): register a new kind of drawing.
- Notebooks: [Drawing Nordic44](https://github.com/p-swamp/LazyCIM/blob/main/examples/Drawing%20Nordic44.ipynb)
  and [Drawing Svedala](https://github.com/p-swamp/LazyCIM/blob/main/examples/Drawing%20Svedala.ipynb).
