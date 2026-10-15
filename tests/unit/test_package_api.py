"""Unit tests for the package's public surface and lazy backend resolution."""

import importlib

import pytest

import lazycim
from lazycim import cim_loader


def test_every_exported_name_resolves():
    for name in lazycim.__all__:
        assert getattr(lazycim, name) is not None


def test_dir_lists_the_public_surface():
    assert dir(lazycim) == sorted(lazycim.__all__)


def test_unknown_attributes_raise():
    with pytest.raises(AttributeError, match="has no attribute 'NotABackend'"):
        lazycim.NotABackend


def test_backends_are_resolved_lazily_and_cached():
    """The first access imports the module; later ones read the cached global."""
    lazycim.__dict__.pop("GraphDBBackend", None)

    first = lazycim.GraphDBBackend

    assert "GraphDBBackend" in lazycim.__dict__
    assert lazycim.GraphDBBackend is first


@pytest.mark.parametrize(
    ("attribute", "extra"),
    [
        ("GraphDBBackend", "graphdb"),
        ("KGraphPyBackend", "kgraphpy"),
        ("OxigraphBackend", "oxigraph"),
        ("OxigraphServerBackend", "oxigraph"),
    ],
)
def test_a_missing_extra_is_reported_with_its_install_hint(
    monkeypatch, attribute, extra
):
    """The error names the extra to install rather than the internal module."""
    lazycim.__dict__.pop(attribute, None)

    def unavailable(name: str):
        raise ImportError(f"No module named '{name}'")

    monkeypatch.setattr(importlib, "import_module", unavailable)

    with pytest.raises(ImportError, match=rf"pip install 'LazyCIM\[{extra}\]'"):
        getattr(lazycim, attribute)

    lazycim.__dict__.pop(attribute, None)


def test_deprecated_alias_still_reports_the_install_hint(monkeypatch):
    """The deprecated `RdflibGraphBackend` name delegates to the same resolver."""
    lazycim.__dict__.pop("KGraphPyBackend", None)

    def unavailable(name: str):
        raise ImportError(f"No module named '{name}'")

    monkeypatch.setattr(importlib, "import_module", unavailable)

    with (
        pytest.warns(DeprecationWarning, match="KGraphPyBackend"),
        pytest.raises(ImportError, match=r"pip install 'LazyCIM\[kgraphpy\]'"),
    ):
        lazycim.RdflibGraphBackend

    lazycim.__dict__.pop("KGraphPyBackend", None)


def test_the_in_memory_backend_is_public():
    """It needs no extra, so it must be reachable straight from the package."""
    assert "InMemoryGraphBackend" in lazycim.__all__
    assert lazycim.InMemoryGraphBackend.__name__ == "InMemoryGraphBackend"


def test_a_core_backend_failing_to_import_is_not_blamed_on_an_extra(monkeypatch):
    """There is no extra to suggest, so the real ImportError must surface intact."""
    lazycim.__dict__.pop("InMemoryGraphBackend", None)

    def unavailable(name: str):
        raise ImportError(f"No module named '{name}'")

    monkeypatch.setattr(importlib, "import_module", unavailable)

    with pytest.raises(ImportError, match="No module named") as caught:
        lazycim.InMemoryGraphBackend

    assert "pip install" not in str(caught.value)

    lazycim.__dict__.pop("InMemoryGraphBackend", None)


def test_cim_loader_reexports_stay_in_sync():
    """The backwards-compatibility shim must actually export what it advertises."""
    for name in cim_loader.__all__:
        assert hasattr(cim_loader, name), f"{name} is in __all__ but not importable"


def test_cim_loader_reexports_the_same_objects():
    assert cim_loader.CIMRepository is lazycim.CIMRepository
    assert cim_loader.DynamicCIMObject is lazycim.DynamicCIMObject
    assert cim_loader.LazyList is lazycim.LazyList
    assert cim_loader.LazyObject is lazycim.LazyObject
    assert cim_loader.debug_object is lazycim.debug_object
