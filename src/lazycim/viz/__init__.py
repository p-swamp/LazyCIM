"""Draw CIM grids: topology graphs, maps, single-line diagrams.

The package is pure Python. Everything that needs a third-party library lives in
the optional ``viz`` extra (``pip install 'LazyCIM[viz]'``), so ``import
lazycim.viz`` always succeeds and only resolving a name that needs the extra can
fail, with a message naming what to install.

Examples
--------
>>> import lazycim.viz as viz
>>> "GridGraph" in dir(viz)
True
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from typing import Any

# Names resolve on first attribute access rather than at import time, as the
# backends in ``lazycim`` do. Each entry maps a public name to its module and the
# extra that provides that module's dependencies; ``None`` marks a name that
# needs no extra and so is always available.
_LAZY_EXPORTS: dict[str, tuple[str, str | None]] = {
    "Annotation": ("lazycim.viz.overlay", None),
    "Attachment": ("lazycim.viz.graph", None),
    "Brace": ("lazycim.viz.overlay", None),
    "Callout": ("lazycim.viz.overlay", None),
    "Container": ("lazycim.viz.graph", None),
    "Figure": ("lazycim.viz.figure", None),
    "FlowArrows": ("lazycim.viz.overlay", None),
    "GridBranch": ("lazycim.viz.graph", None),
    "GridGraph": ("lazycim.viz.graph", None),
    "GridNode": ("lazycim.viz.graph", None),
    "Highlight": ("lazycim.viz.overlay", None),
    "Layout": ("lazycim.viz.layout", None),
    "Mark": ("lazycim.viz.overlay", None),
    "Outline": ("lazycim.viz.overlay", None),
    "RegionOverlay": ("lazycim.viz.overlay", None),
    "Selection": ("lazycim.viz.select", None),
    "Style": ("lazycim.viz.style", None),
    "ValueOverlay": ("lazycim.viz.overlay", None),
    "draw": ("lazycim.viz.drawing", "viz"),
    "draw_sld": ("lazycim.viz.drawing", "viz"),
    "draw_topology": ("lazycim.viz.drawing", "viz"),
    "layout": ("lazycim.viz.layout", None),
    "register_kind": ("lazycim.viz.kinds", None),
    "select": ("lazycim.viz.select", None),
}

#: The names above that are submodules, exported as themselves.
_SUBMODULES = frozenset({"layout", "select"})


def __getattr__(name: str) -> Any:
    """Resolve public names on demand (PEP 562)."""
    try:
        module_name, extra = _LAZY_EXPORTS[name]
    except KeyError:
        raise AttributeError(f"module {__name__!r} has no attribute {name!r}") from None

    from importlib import import_module

    try:
        module = import_module(module_name)
    except ImportError as error:
        if extra is None:
            # Nothing optional to install, so the real error is the useful one.
            raise
        raise ImportError(
            f"{name} requires the optional '{extra}' dependencies. "
            f"Install them with: pip install 'LazyCIM[{extra}]'"
        ) from error

    # A submodule is exported as itself, so ``viz.layout.geographic`` works.
    value = module if name in _SUBMODULES else getattr(module, name)
    globals()[name] = value  # Cache so __getattr__ runs at most once per name.
    return value


def __dir__() -> list[str]:
    return sorted(__all__)


__all__ = [
    "Annotation",
    "Attachment",
    "Brace",
    "Callout",
    "Container",
    "Figure",
    "FlowArrows",
    "GridBranch",
    "GridGraph",
    "GridNode",
    "Highlight",
    "Layout",
    "Mark",
    "Outline",
    "RegionOverlay",
    "Selection",
    "Style",
    "ValueOverlay",
    "draw",
    "draw_sld",
    "draw_topology",
    "layout",
    "register_kind",
    "select",
]
