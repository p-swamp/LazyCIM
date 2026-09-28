"""Unit tests for the environment-variable configuration helpers."""

from datetime import timedelta

import pytest

from lazycim.config import (
    EnvSetting,
    MissingSettingError,
    env_int,
    env_key,
    env_list,
    env_required,
    env_seconds,
    env_str,
    format_settings,
)

# ======================================================
# env_key
# ======================================================


@pytest.mark.parametrize(
    ("name", "setting", "expected"),
    [
        ("archive", "DIRECTORY", "ARCHIVE_DIRECTORY"),
        ("ARCHIVE", "directory", "ARCHIVE_DIRECTORY"),
        ("my-client", "URL", "MY_CLIENT_URL"),
        ("my client", "URL", "MY_CLIENT_URL"),
        ("my.client", "URL", "MY_CLIENT_URL"),
        ("_leading_", "URL", "LEADING_URL"),
        ("a--b", "URL", "A_B_URL"),
        ("client9", "TIMEOUT", "CLIENT9_TIMEOUT"),
    ],
)
def test_env_key_normalizes_client_names(name, setting, expected):
    """Separators collapse to underscores and the result is upper case."""
    assert env_key(name, setting) == expected


# ======================================================
# env_str
# ======================================================


def test_env_str_reads_the_namespaced_variable(monkeypatch):
    monkeypatch.setenv("ARCHIVE_DIRECTORY", "/var/archive")

    assert env_str("archive", "DIRECTORY") == "/var/archive"


def test_env_str_strips_surrounding_whitespace(monkeypatch):
    monkeypatch.setenv("ARCHIVE_DIRECTORY", "  /var/archive  ")

    assert env_str("archive", "DIRECTORY") == "/var/archive"


def test_env_str_treats_blank_as_unset(monkeypatch):
    """A variable set to whitespace falls back to the default, like an unset one."""
    monkeypatch.setenv("ARCHIVE_DIRECTORY", "   ")

    assert env_str("archive", "DIRECTORY", "fallback") == "fallback"


def test_env_str_returns_none_when_unset_without_default(monkeypatch):
    monkeypatch.delenv("ARCHIVE_DIRECTORY", raising=False)

    assert env_str("archive", "DIRECTORY") is None


# ======================================================
# env_required
# ======================================================


def test_env_required_returns_the_value(monkeypatch):
    monkeypatch.setenv("GRAPH_URL", "http://localhost:7200")

    assert env_required("graph", "URL") == "http://localhost:7200"


def test_env_required_raises_naming_the_variable_and_client(monkeypatch):
    monkeypatch.delenv("GRAPH_URL", raising=False)

    with pytest.raises(MissingSettingError, match=r"GRAPH_URL.*'graph'"):
        env_required("graph", "URL")


# ======================================================
# env_list
# ======================================================


def test_env_list_splits_on_commas(monkeypatch):
    monkeypatch.setenv("CIM_FILES", "a.xml,b.xml,c.xml")

    assert env_list("cim", "FILES") == ["a.xml", "b.xml", "c.xml"]


def test_env_list_trims_items_and_drops_empties(monkeypatch):
    monkeypatch.setenv("CIM_FILES", " a.xml , , b.xml ,")

    assert env_list("cim", "FILES") == ["a.xml", "b.xml"]


def test_env_list_returns_default_when_unset(monkeypatch):
    monkeypatch.delenv("CIM_FILES", raising=False)

    assert env_list("cim", "FILES") is None
    assert env_list("cim", "FILES", ["fallback.xml"]) == ["fallback.xml"]


# ======================================================
# env_int
# ======================================================


def test_env_int_parses_an_integer(monkeypatch):
    monkeypatch.setenv("GRAPH_TIMEOUT", "120")

    assert env_int("graph", "TIMEOUT", 60) == 120


def test_env_int_returns_default_when_unset(monkeypatch):
    monkeypatch.delenv("GRAPH_TIMEOUT", raising=False)

    assert env_int("graph", "TIMEOUT", 60) == 60


def test_env_int_raises_on_a_non_integer(monkeypatch):
    monkeypatch.setenv("GRAPH_TIMEOUT", "soon")

    with pytest.raises(MissingSettingError, match="GRAPH_TIMEOUT must be an integer"):
        env_int("graph", "TIMEOUT", 60)


# ======================================================
# env_seconds
# ======================================================


def test_env_seconds_parses_a_duration(monkeypatch):
    monkeypatch.setenv("BUS_RETENTION", "90.5")

    assert env_seconds("bus", "RETENTION", timedelta(seconds=1)) == timedelta(
        seconds=90.5
    )


def test_env_seconds_returns_default_when_unset(monkeypatch):
    monkeypatch.delenv("BUS_RETENTION", raising=False)
    default = timedelta(minutes=20)

    assert env_seconds("bus", "RETENTION", default) == default


def test_env_seconds_raises_on_a_non_number(monkeypatch):
    monkeypatch.setenv("BUS_RETENTION", "twenty")

    with pytest.raises(
        MissingSettingError, match="BUS_RETENTION must be a number of seconds"
    ):
        env_seconds("bus", "RETENTION", timedelta(seconds=1))


# ======================================================
# format_settings
# ======================================================


def test_format_settings_renders_a_table():
    settings = (
        EnvSetting("URL", "Repository URL", required=True),
        EnvSetting("TIMEOUT", "Request timeout", default="60"),
    )

    output = format_settings("GraphDBBackend", "archive", settings)

    assert "GraphDBBackend configuration for client 'archive':" in output
    assert "ARCHIVE_URL" in output
    assert "required" in output
    assert "Repository URL" in output
    assert "ARCHIVE_TIMEOUT" in output
    assert "default: 60" in output


def test_format_settings_aligns_the_columns():
    """Keys and states are padded to a common width so the table reads as one."""
    settings = (
        EnvSetting("URL", "Short key"),
        EnvSetting("A_MUCH_LONGER_SETTING", "Long key"),
    )

    lines = format_settings("Client", "c", settings).splitlines()
    rows = [line for line in lines if line.startswith("  ")]

    assert len(rows) == 2
    assert len({row.index("default:") for row in rows}) == 1


def test_format_settings_reports_when_there_is_nothing_to_configure():
    assert format_settings("PlainClient", "any", ()) == (
        "PlainClient takes no environment configuration."
    )


def test_env_setting_defaults():
    setting = EnvSetting("URL", "Repository URL")

    assert setting.required is False
    assert setting.default is None
