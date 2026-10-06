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

from ..conftest import reported_outside_lazycim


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


@pytest.mark.parametrize(
    ("access", "message"),
    [
        (
            lambda: lazycim.backends.rdflib.RdflibGraphBackend,
            (
                "RdflibGraphBackend is deprecated, use KGraphPyBackend from "
                "lazycim.backends.kgraphpy instead."
            ),
        ),
        (
            lambda: lazycim.RdflibGraphBackend,
            "RdflibGraphBackend is deprecated, use KGraphPyBackend instead.",
        ),
    ],
    ids=["module", "package"],
)
def test_the_deprecation_names_the_replacement_at_the_callers_line(access, message):
    import lazycim.backends.rdflib  # noqa: F401 - makes the module attribute exist

    with warnings.catch_warnings(record=True) as caught:
        warnings.simplefilter("always")
        access()

    assert [str(warning.message) for warning in caught] == [message]
    assert caught[0].category is DeprecationWarning
    assert reported_outside_lazycim(caught[0])


def test_the_old_module_has_no_other_names():
    import lazycim.backends.rdflib as old

    with pytest.raises(
        AttributeError,
        match=r"^module 'lazycim\.backends\.rdflib' has no attribute 'Other'$",
    ):
        old.Other
