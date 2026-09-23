"""Unit tests for the documentation code-block extractor.

This decides which examples the documentation tier runs, so a mistake here does
not fail loudly -- it silently stops testing a page. Hence the coverage.
"""

import pytest

from tests.docs.extract import ExampleBlock, extract_examples

pytestmark = pytest.mark.docs


def test_a_python_block_is_executed():
    blocks = extract_examples("```python\nx = 1\n```\n")

    assert [block.source for block in blocks] == ["x = 1\n"]


def test_material_code_annotations_do_not_disable_a_block():
    """```python title="a.py"``` is still Python.

    The obvious off-the-shelf extractor compares the whole info string to
    "python", so adding a title silently drops the block from the tier.
    """
    blocks = extract_examples('```python title="demo.py" hl_lines="1"\nx = 1\n```\n')

    assert [block.source for block in blocks] == ["x = 1\n"]


@pytest.mark.parametrize("info", ["py", "bash", "text", "yaml", "console", ""])
def test_other_languages_are_left_alone(info):
    assert extract_examples(f"```{info}\nnot python\n```\n") == []


def test_pycon_is_not_executed_here():
    """Doctest-style blocks are prose, not something to exec()."""
    assert extract_examples("```pycon\n>>> 1 + 1\n2\n```\n") == []


def test_a_block_can_opt_out():
    source = "<!-- skip -->\n```python\nraise SystemExit\n```\n"

    assert extract_examples(source) == []


def test_the_opt_out_only_affects_the_next_block():
    source = (
        "<!-- skip -->\n"
        "```python\nraise SystemExit\n```\n"
        "\n"
        "```python\nkept = True\n```\n"
    )

    assert [block.source for block in extract_examples(source)] == ["kept = True\n"]


def test_blocks_are_numbered_and_carry_their_line():
    source = (
        "intro\n\n```python\nfirst = 1\n```\n\ntext\n\n```python\nsecond = 2\n```\n"
    )

    blocks = extract_examples(source)

    assert [block.index for block in blocks] == [0, 1]
    assert blocks[0].line < blocks[1].line
    assert blocks[0].line == 3


def test_indented_blocks_are_dedented():
    source = "- a list item:\n\n    ```python\n    x = 1\n    ```\n"

    assert [block.source for block in extract_examples(source)] == ["x = 1\n"]


def test_a_tilde_fence_works_too():
    """Material uses ~~~ where a block itself contains backticks."""
    assert [b.source for b in extract_examples("~~~python\nx = 1\n~~~\n")] == [
        "x = 1\n"
    ]


def test_a_fence_inside_a_longer_fence_is_not_a_delimiter():
    source = "````markdown\n```python\nnot code\n```\n````\n"

    assert extract_examples(source) == []


def test_an_unclosed_fence_is_reported_rather_than_guessed():
    with pytest.raises(ValueError, match="unclosed"):
        extract_examples("```python\nx = 1\n")


def test_an_empty_block_is_ignored():
    assert extract_examples("```python\n```\n") == []


def test_blocks_are_hashable_records():
    block = extract_examples("```python\nx = 1\n```\n")[0]

    assert isinstance(block, ExampleBlock)
    assert block.source == "x = 1\n"
