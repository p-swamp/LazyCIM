"""Deprecated alias module.

``RdflibGraphBackend`` moved to :mod:`lazycim.backends.kgraphpy` as
``KGraphPyBackend`` (it always wrapped ``kgraphpy``, never plain RDFLib).
Import from there instead; this module only keeps the old name working.
"""

from __future__ import annotations

import os
import warnings
from typing import Any


def __getattr__(name: str) -> Any:
    if name != "RdflibGraphBackend":
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}")

    warnings.warn(
        "RdflibGraphBackend is deprecated, use KGraphPyBackend from "
        "lazycim.backends.kgraphpy instead.",
        DeprecationWarning,
        # Skip the package rather than count frames: `lazycim.RdflibGraphBackend`
        # reaches here through the package's own __getattr__.
        skip_file_prefixes=(os.path.dirname(os.path.dirname(__file__)),),
    )
    from .kgraphpy import KGraphPyBackend

    return KGraphPyBackend
