"""Deprecation coverage for the old ``RdflibGraphBackend`` name.

The implementation moved to :mod:`lazycim.backends.kgraphpy` as
``KGraphPyBackend`` (it was always KGraphPy-backed, not plain RDFLib). This
module only pins the backward-compatible alias's behaviour; see
``test_backends_kgraphpy.py`` for the real functional test suite.
"""

import warnings

import pytest

import lazycim

pytest.importorskip(
    "kgraphpy", reason="RdflibGraphBackend requires the 'kgraphpy' extra"
)

from lazycim.backends.kgraphpy import KGraphPyBackend


def test_importing_the_old_module_path_warns_and_returns_the_same_class():
    with pytest.warns(DeprecationWarning, match="KGraphPyBackend"):
        from lazycim.backends.rdflib import RdflibGraphBackend

    assert RdflibGraphBackend is KGraphPyBackend


def test_top_level_alias_warns_and_returns_the_same_class():
    with pytest.warns(DeprecationWarning, match="KGraphPyBackend"):
        alias = lazycim.RdflibGraphBackend

    assert alias is KGraphPyBackend


def test_top_level_alias_warns_on_every_access():
    """Unlike real backends, the alias must not be cached silently on `lazycim`."""
    with warnings.catch_warnings(record=True) as first:
        warnings.simplefilter("always")
        lazycim.RdflibGraphBackend

    with warnings.catch_warnings(record=True) as second:
        warnings.simplefilter("always")
        lazycim.RdflibGraphBackend

    assert len(first) == 1
    assert len(second) == 1


def test_alias_is_not_part_of_the_public_surface():
    assert "RdflibGraphBackend" not in lazycim.__all__
    assert "RdflibGraphBackend" not in dir(lazycim)
