"""
Environment-variable configuration for data clients.

Every setting is namespaced by the client's own name, so several clients of the
same type coexist without colliding::

    ARCHIVE_DIRECTORY=/var/lib/pswamp/archive
    ARCHIVE_PRIORITY=10
    BUS_BOOTSTRAP_SERVERS=kafka-1:9092,kafka-2:9092
    BUS_RETENTION_SECONDS=1200

Model classes are never read from the environment: they are types, so they stay
in code and are passed to ``from_env`` directly.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

import os
import re
from dataclasses import dataclass
from datetime import timedelta
from typing import TYPE_CHECKING

if TYPE_CHECKING:
    from collections.abc import Iterable


__all__ = [
    "EnvSetting",
    "MissingSettingError",
    "env_int",
    "env_key",
    "env_list",
    "env_required",
    "env_seconds",
    "env_str",
    "format_settings",
]


class MissingSettingError(RuntimeError):
    """Raised when a client is built from an environment that lacks a setting."""


@dataclass(frozen=True, slots=True)
class EnvSetting:
    """
    One environment variable a client understands.

    Attributes
    ----------
    setting : str
        Suffix appended to the client name, such as ``"DIRECTORY"``.
    description : str
        One-line explanation shown by ``show_config``.
    required : bool
        Whether the client refuses to start without it.
    default : str | None
        Value used when the variable is unset, rendered as text.
    """

    setting: str
    description: str
    required: bool = False
    default: str | None = None


def env_key(name: str, setting: str) -> str:
    """
    Environment variable backing ``setting`` for the client called ``name``.

    Parameters
    ----------
    name : str
        Client name, in any case or with separators.
    setting : str
        Setting name, such as ``"DIRECTORY"``.

    Returns
    -------
    str
        The variable name, for example ``ARCHIVE_DIRECTORY``.
    """
    normalised = re.sub(r"[^A-Za-z0-9]+", "_", name).strip("_").upper()

    return f"{normalised}_{setting.upper()}"


def env_str(name: str, setting: str, default: str | None = None) -> str | None:
    """Read a setting as text, falling back to ``default`` when unset or blank."""
    value = os.environ.get(env_key(name, setting), "").strip()

    return value or default


def env_required(name: str, setting: str) -> str:
    """
    Read a setting that has no sensible default.

    Raises
    ------
    MissingSettingError
        When the variable is unset or blank.
    """
    value = env_str(name, setting)

    if value is None:
        raise MissingSettingError(
            f"{env_key(name, setting)} is required to configure {name!r}"
        )

    return value


def env_list(
    name: str, setting: str, default: list[str] | None = None
) -> list[str] | None:
    """Read a comma-separated setting."""
    value = env_str(name, setting)

    if value is None:
        return default

    return [item.strip() for item in value.split(",") if item.strip()]


def env_int(name: str, setting: str, default: int) -> int:
    """
    Read a setting as an integer.

    Raises
    ------
    MissingSettingError
        When the value is not a valid integer.
    """
    value = env_str(name, setting)

    if value is None:
        return default

    try:
        return int(value)
    except ValueError as error:
        raise MissingSettingError(
            f"{env_key(name, setting)} must be an integer"
        ) from error


def env_seconds(name: str, setting: str, default: timedelta) -> timedelta:
    """
    Read a setting expressed in seconds as a duration.

    Raises
    ------
    MissingSettingError
        When the value is not a valid number.
    """
    value = env_str(name, setting)

    if value is None:
        return default

    try:
        return timedelta(seconds=float(value))
    except ValueError as error:
        raise MissingSettingError(
            f"{env_key(name, setting)} must be a number of seconds"
        ) from error


def format_settings(client: str, name: str, settings: Iterable[EnvSetting]) -> str:
    """
    Render the environment variables a client understands as a table.

    Parameters
    ----------
    client : str
        Class name, used as the heading.
    name : str
        Client name the variables would be prefixed with.
    settings : Iterable[EnvSetting]
        Declared settings.

    Returns
    -------
    str
        The table as text, ready to print.
    """
    rows = [
        (
            env_key(name, setting.setting),
            "required" if setting.required else f"default: {setting.default}",
            setting.description,
        )
        for setting in settings
    ]

    if not rows:
        return f"{client} takes no environment configuration."

    key_width = max(len(row[0]) for row in rows)
    state_width = max(len(row[1]) for row in rows)

    lines = [f"{client} configuration for client {name!r}:", ""]
    lines += [
        f"  {key:<{key_width}}  {state:<{state_width}}  {description}"
        for key, state, description in rows
    ]

    return "\n".join(lines)
