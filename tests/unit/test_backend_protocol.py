"""Unit tests for the backend Protocol and the not_implemented helper."""

import doctest

import pytest

from lazycim.backend import GraphBackendModel
from lazycim.config import EnvSetting
from lazycim.utils import not_implemented

# ======================================================
# utils.not_implemented
# ======================================================


class _Sample:
    def do_work(self) -> None:
        not_implemented()


def _module_level_function() -> None:
    not_implemented()


def test_not_implemented_names_the_class_and_method():
    with pytest.raises(NotImplementedError, match=r"_Sample\.do_work\(\) is not"):
        _Sample().do_work()


def test_not_implemented_falls_back_when_there_is_no_self():
    """Called outside a method, the class is unknown rather than guessed."""
    with pytest.raises(
        NotImplementedError, match=r"<unknown>\._module_level_function\(\)"
    ):
        _module_level_function()


# ======================================================
# GraphBackendModel
# ======================================================


class _BareBackend(GraphBackendModel):
    """A backend that implements nothing, to exercise the Protocol defaults.

    The abstract members delegate straight back to the Protocol, so the
    not-implemented bodies it declares are what actually runs.
    """

    env_settings = (
        EnvSetting("URL", "Endpoint URL", required=True),
        EnvSetting("TIMEOUT", "Request timeout", default="60"),
    )

    def execute(self, query: str):
        return super().execute(query)

    @classmethod
    def from_env(cls, name: str = "<name>"):
        return super().from_env(name)

    def to_CIMGraph_backend(self):
        return super().to_CIMGraph_backend()


def test_optional_write_methods_raise_by_default():
    """A backend without write support reports that clearly rather than silently."""
    backend = _BareBackend()

    with pytest.raises(NotImplementedError, match=r"_BareBackend\.add_triple\(\)"):
        backend.add_triple("s", "p", "o")

    with pytest.raises(NotImplementedError, match=r"_BareBackend\.remove_triple\(\)"):
        backend.remove_triple("s", "p", "o")


def test_abstract_members_raise_by_default():
    backend = _BareBackend()

    with pytest.raises(NotImplementedError, match=r"_BareBackend\.execute\(\)"):
        backend.execute("SELECT * WHERE { ?s ?p ?o }")

    with pytest.raises(
        NotImplementedError, match=r"_BareBackend\.to_CIMGraph_backend\(\)"
    ):
        backend.to_CIMGraph_backend()

    # from_env is a classmethod, so there is no `self` to name the class from.
    with pytest.raises(NotImplementedError, match=r"<unknown>\.from_env\(\)"):
        _BareBackend.from_env("archive")


def test_show_config_prints_the_declared_settings(capsys):
    _BareBackend.show_config("archive")

    output = capsys.readouterr().out
    assert "_BareBackend configuration for client 'archive':" in output
    assert "ARCHIVE_URL" in output
    assert "required" in output
    assert "ARCHIVE_TIMEOUT" in output
    assert "default: 60" in output


def test_show_config_uses_a_placeholder_name_by_default(capsys):
    _BareBackend.show_config()

    assert "'<name>'" in capsys.readouterr().out


def test_backends_declare_no_settings_by_default(capsys):
    class _NoSettings(GraphBackendModel):
        pass

    _NoSettings.show_config()

    assert "takes no environment configuration" in capsys.readouterr().out


def test_the_show_config_docstring_example_is_accurate():
    """The docstring example is rendered in the API reference, so it must be real.

    It previously demonstrated a CsvClient that exists nowhere in the project.
    """
    tests = doctest.DocTestFinder().find(
        GraphBackendModel.show_config, name="show_config"
    )
    runner = doctest.DocTestRunner(verbose=False)
    for test in tests:
        runner.run(test)

    assert runner.tries > 0, "the example must actually be a runnable doctest"
    assert runner.failures == 0
