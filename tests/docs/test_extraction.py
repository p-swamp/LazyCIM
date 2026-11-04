"""Unit tests for the documentation code-block extractor.

This decides which examples the documentation tier runs, so a mistake here does
not fail loudly -- it silently stops testing a page. Hence the coverage.
"""

import pytest

from tests.docs.extract import ExampleBlock, extract_examples, missing_requirements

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


def test_a_block_can_name_the_packages_it_needs():
    source = "<!-- requires: tops -->\n```python\nx = 1\n```\n"

    blocks = extract_examples(source)

    assert [(block.source, block.requires) for block in blocks] == [
        ("x = 1\n", ("tops",))
    ]


def test_a_block_can_need_several_packages():
    source = "<!-- requires: tops, matplotlib -->\n```python\nx = 1\n```\n"

    assert extract_examples(source)[0].requires == ("tops", "matplotlib")


def test_a_block_with_no_marker_needs_nothing():
    assert extract_examples("```python\nx = 1\n```\n")[0].requires == ()


def test_the_requirement_only_affects_the_next_block():
    source = (
        "<!-- requires: tops -->\n"
        "```python\nneeds_tops = 1\n```\n"
        "\n"
        "```python\nneeds_nothing = 2\n```\n"
    )

    assert [block.requires for block in extract_examples(source)] == [("tops",), ()]


def test_an_opted_out_block_consumes_the_requirement():
    """A skipped block uses up the marker, as it uses up `skip` itself."""
    source = (
        "<!-- requires: tops -->\n<!-- skip -->\n"
        "```python\nraise SystemExit\n```\n"
        "```python\nkept = True\n```\n"
    )

    assert [(b.source, b.requires) for b in extract_examples(source)] == [
        ("kept = True\n", ())
    ]


def test_a_requirement_names_what_cannot_be_imported():
    present = ExampleBlock(source="x = 1\n", index=0, line=1, requires=("lazycim",))
    assert missing_requirements(present) == ()

    absent = ExampleBlock(
        source="x = 1\n",
        index=0,
        line=1,
        requires=("lazycim", "no_such_package_xyz", "another_missing_one"),
    )
    assert missing_requirements(absent) == (
        "no_such_package_xyz",
        "another_missing_one",
    )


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
