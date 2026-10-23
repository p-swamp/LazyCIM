"""The public surface of ``lazycim.viz`` and its optional-extra guard."""

import importlib

import pytest

from lazycim import viz


@pytest.fixture
def fake_exports(monkeypatch):
    """Two exports that resolve against the standard library, one needing an extra."""
    exports = {
        "dumps": ("json", None),
        "loads": ("json", "viz"),
    }
    monkeypatch.setattr(viz, "_LAZY_EXPORTS", exports)
    monkeypatch.delitem(viz.__dict__, "dumps", raising=False)
    monkeypatch.delitem(viz.__dict__, "loads", raising=False)
    return exports


def test_importing_the_package_needs_no_extra():
    """Only resolving a name that needs an extra may fail, never the import."""
    assert viz.__name__ == "lazycim.viz"


def test_every_exported_name_resolves():
    for name in viz.__all__:
        assert getattr(viz, name) is not None


def test_dir_lists_the_public_surface():
    assert dir(viz) == sorted(viz.__all__)


def test_the_public_surface_is_what_a_drawing_needs():
    assert sorted(viz.__all__) == [
        "Attachment",
        "Container",
        "Figure",
        "GridBranch",
        "GridGraph",
        "GridNode",
        "Layout",
        "Selection",
        "Style",
        "draw",
        "draw_sld",
        "draw_topology",
        "layout",
        "register_kind",
        "select",
        "unregister_kind",
    ]


def test_the_export_table_and_all_agree():
    assert list(viz.__all__) == sorted(viz._LAZY_EXPORTS)


def test_layout_and_select_are_the_submodules_themselves():
    assert viz.layout.geographic is not None
    assert viz.select.around is not None


def test_unknown_attributes_raise():
    with pytest.raises(AttributeError, match="has no attribute 'NotAThing'"):
        viz.NotAThing


def test_a_name_is_resolved_lazily_and_cached(fake_exports):
    import json

    assert "dumps" not in viz.__dict__

    assert viz.dumps is json.dumps
    assert viz.__dict__["dumps"] is json.dumps


def test_a_missing_extra_is_reported_with_its_install_hint(fake_exports, monkeypatch):
    """The error names the extra to install rather than the missing module."""

    def unavailable(name: str):
        raise ImportError(f"No module named '{name}'")

    monkeypatch.setattr(importlib, "import_module", unavailable)

    with pytest.raises(ImportError, match=r"pip install 'LazyCIM\[viz\]'") as raised:
        viz.loads

    assert "loads" in str(raised.value)
    assert isinstance(raised.value.__cause__, ImportError)


def test_a_name_without_an_extra_reports_the_real_error(fake_exports, monkeypatch):
    def unavailable(name: str):
        raise ImportError("the genuine cause")

    monkeypatch.setattr(importlib, "import_module", unavailable)

    with pytest.raises(ImportError, match="the genuine cause"):
        viz.dumps


def _viz_modules() -> list[str]:
    import pkgutil

    return sorted(m.name for m in pkgutil.walk_packages(viz.__path__, "lazycim.viz."))


@pytest.mark.parametrize("name", _viz_modules())
def test_the_docstring_examples_are_accurate(name):
    """The examples in the API pages are code readers copy; run them."""
    import doctest
    import importlib

    runner = doctest.DocTestRunner(optionflags=doctest.ELLIPSIS, verbose=False)
    for test in doctest.DocTestFinder(exclude_empty=True).find(
        importlib.import_module(name), name=name
    ):
        runner.run(test)

    assert runner.failures == 0
