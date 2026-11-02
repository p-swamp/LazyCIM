"""Execute every Python example in the documentation.

Documentation that is not run is documentation that drifts. Each page's blocks
run in order, sharing one namespace, so a page reads as a narrative rather than
a sequence of self-contained snippets.

Because nothing here checks printed output, a claim a page makes in prose is
only pinned if the example asserts it. Write ``assert repo.query(...).count()
== 68`` rather than trusting the reader to compare.
"""

from __future__ import annotations

from pathlib import Path

import pytest

from tests.docs.extract import extract_examples, missing_requirements

pytestmark = pytest.mark.docs

ROOT = Path(__file__).resolve().parents[2]
DOCS = ROOT / "docs"


def _pages() -> list[Path]:
    """Every Markdown page whose examples should run."""
    pages = sorted(DOCS.rglob("*.md")) if DOCS.is_dir() else []
    readme = ROOT / "README.md"
    if readme.is_file():
        pages.append(readme)
    return pages


def _page_id(path: Path) -> str:
    return path.relative_to(ROOT).as_posix()


@pytest.mark.parametrize("page", _pages(), ids=_page_id)
def test_page_examples(page: Path, warm_demo_corpus):
    """Run a page's examples in order, in one shared namespace."""
    from lazycim.demo import CorpusUnavailable

    blocks = extract_examples(page.read_text(encoding="utf-8"))
    if not blocks:
        pytest.skip("no runnable examples")

    namespace: dict[str, object] = {"__name__": "__docs__"}
    left_out: list[str] = []

    for block in blocks:
        if missing := missing_requirements(block):
            left_out.append(f"line {block.line} needs {', '.join(missing)}")
            continue

        compiled = compile(block.source, f"{_page_id(page)}:{block.line}", "exec")
        try:
            exec(compiled, namespace)  # noqa: S102 - running the docs is the point
        except CorpusUnavailable as error:
            pytest.skip(f"demo corpus unavailable: {error}")
        except Exception as error:
            raise AssertionError(
                f"{_page_id(page)} example {block.index + 1} "
                f"(line {block.line}) failed: {error!r}"
            ) from error

    # Everything that could run did, and passed; say what was not run, so a
    # missing extra shows in the report instead of looking like a clean page.
    if left_out:
        pytest.skip("optional packages missing: " + "; ".join(left_out))


def test_there_are_pages_to_check():
    """Guard against the tier quietly matching nothing at all."""
    assert _pages(), "no documentation pages were found"
