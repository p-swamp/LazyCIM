"""Find the runnable Python examples in a Markdown page.

Written here rather than taken off the shelf because the obvious libraries
compare the whole fence info string to ``python``, so ``python title="a.py"``
-- ordinary MkDocs Material syntax -- stops being executed without anything
failing. A silently untested page is worse than no tier at all.

The rules:

``python``
    Executed, with or without Material's attributes.
``py``, ``pycon``, or anything else
    Left alone. ``py`` is the tag for an illustrative block; Material
    highlights it identically.
``<!-- skip -->``
    Placed on the line before a fence, exempts that one block. For the rare
    example that cannot run, such as one that connects to a real endpoint.
"""

from __future__ import annotations

import re
import textwrap
from dataclasses import dataclass

#: Opens or closes a fence: three or more backticks or tildes, then an info string.
_FENCE = re.compile(r"^(?P<indent>\s*)(?P<marker>`{3,}|~{3,})(?P<info>.*)$")

#: Marks the following block as not to be executed.
_SKIP = "<!-- skip -->"


@dataclass(frozen=True)
class ExampleBlock:
    """One runnable example, and enough context to say where it came from."""

    #: The code, dedented, ready to compile.
    source: str
    #: Position among the runnable blocks on the page, counting from zero.
    index: int
    #: 1-based line of the opening fence, for error messages.
    line: int


def _is_python(info: str) -> bool:
    """Whether a fence info string marks a block as runnable Python.

    Accepts ``python`` and ``python title="x" hl_lines="1"``, rejects ``py``,
    ``pycon`` and everything else.
    """
    stripped = info.strip()
    if not stripped:
        return False

    # Material also allows `{.python ...}` braced attribute lists.
    stripped = stripped.removeprefix("{").removesuffix("}").lstrip(".")
    first = stripped.split(maxsplit=1)[0] if stripped else ""

    return first == "python"


def extract_examples(markdown: str) -> list[ExampleBlock]:
    """Return the runnable Python blocks in ``markdown``, in order.

    Parameters
    ----------
    markdown : str
        The page source.

    Returns
    -------
    list[ExampleBlock]
        Blocks tagged ``python`` and not exempted, dedented and non-empty.

    Raises
    ------
    ValueError
        When a fence is opened and never closed. Guessing where it ends would
        mean executing prose.
    """
    blocks: list[ExampleBlock] = []
    lines = markdown.splitlines(keepends=True)

    open_marker: str | None = None
    open_indent = ""
    collecting = False
    body: list[str] = []
    start_line = 0
    skip_next = False

    for number, line in enumerate(lines, start=1):
        match = _FENCE.match(line.rstrip("\n"))

        if open_marker is None:
            if match is None:
                if line.strip() == _SKIP:
                    skip_next = True
                continue

            open_marker = match["marker"]
            open_indent = match["indent"]
            collecting = _is_python(match["info"]) and not skip_next
            skip_next = False
            body = []
            start_line = number
            continue

        # Inside a fence. It closes only on a marker of the same kind that is
        # at least as long, so a ```python nested in a ````markdown example
        # does not end the outer block.
        closes = (
            match is not None
            and not match["info"].strip()
            and match["marker"][0] == open_marker[0]
            and len(match["marker"]) >= len(open_marker)
        )
        if closes:
            if collecting:
                source = textwrap.dedent("".join(body))
                if source.strip():
                    blocks.append(
                        ExampleBlock(source=source, index=len(blocks), line=start_line)
                    )
            open_marker = None
            collecting = False
            body = []
            continue

        if collecting:
            body.append(_undent(line, open_indent))

    if open_marker is not None:
        raise ValueError(
            f"unclosed code fence opened on line {start_line}; "
            "the page cannot be parsed safely"
        )

    return blocks


def _undent(line: str, indent: str) -> str:
    """Drop the fence's own indentation, so a block inside a list dedents."""
    if indent and line.startswith(indent):
        return line[len(indent) :]
    return line
