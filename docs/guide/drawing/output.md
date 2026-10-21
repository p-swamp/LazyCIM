# Output formats

`figure.save(path)` picks the format from the extension, and returns the path it
wrote:

| Extension | What | Made with |
| --- | --- | --- |
| `.pdf`, `.svg`, `.png` | a figure for a paper or slides | matplotlib |
| `.tex` | a standalone LaTeX document | TikZ |
| `.tikz` | the bare picture, to `\input` in a paper | TikZ |
| `.html` | a page to pan, zoom and hover | Plotly |

```python exec="on" session="output"
import os
import tempfile

_home = os.getcwd()
os.chdir(tempfile.mkdtemp())  # the examples save files; keep them out of the docs
```

```python exec="on" source="above" html="1" session="output"
from lazycim.demo import load_toy
from lazycim.viz import draw

figure = draw(load_toy(), title="Toy grid")

pdf = figure.save("toy.pdf")
figure.save("toy.png", dpi=600)
figure.save("toy.svg", transparent=True)

assert pdf.read_bytes().startswith(b"%PDF")
```

PDF and SVG are written without timestamps, so saving the same figure twice gives
identical files and a figure under version control does not churn. PDF fonts are
embedded as TrueType, which publishers' PDF checkers accept. `dpi` sets a PNG's
resolution, the style's by default; `transparent=True` leaves the background
clear, for PDF, SVG and PNG.

In a notebook a figure shows itself. Elsewhere, `figure.show()` opens a
matplotlib window. `to_svg()` gives the drawing as markup for a web page,
`to_matplotlib()` a matplotlib figure to adjust further, and `to_plotly()` a
Plotly figure.

## LaTeX

The TikZ output needs only `tikz` and its `shapes.geometric` library. Its
symbols are drawn from the same shapes as the PDF, so the two agree, and one
point is one point, so the figure is as large in the document as it was drawn.

```python exec="on" source="above" html="1" session="output"
figure.save("toy.tikz")
document = figure.save("toy.tex")
assert "\\documentclass" in document.read_text(encoding="utf-8")
```

```latex
\usepackage{tikz}
\usetikzlibrary{shapes.geometric}
% ...
\begin{figure}
  \centering
  \input{toy.tikz}
  \caption{The toy grid.}
\end{figure}
```

## Interactive

`figure.save("grid.html")` writes a Plotly page: pan, zoom, and hover a node or
branch for its mRID, name, voltage and the values drawn on it. It is for looking,
not editing: nothing drags.

```python exec="on" source="above" html="1" session="output"
figure.save("toy.html")
print(figure.to_plotly().to_html(full_html=False, include_plotlyjs="cdn"))
```

## Testing what you drew

A figure is built from plain data, so a test can check it without comparing
pixels. `figure.scene.primitives` are markers, lines, symbols, texts, regions
and colour bars in page coordinates (points), each with a `kind` saying what it
draws; `of_kind` finds them, and `scene.meta` holds what building found, such as
the labels that did not fit. `figure.graph` is what was drawn and
`figure.layout` where.

```python exec="on" source="above" html="1" session="output"
nodes = figure.scene.of_kind("node")
lines = figure.scene.of_kind("branch")
assert len(nodes) == 4
assert len(lines) == 3
assert figure.scene.meta["level"] == "node"
```

```python exec="on" session="output"
os.chdir(_home)
```
