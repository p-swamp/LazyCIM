"""Pure helpers for the names CIM encodes in its URIs."""

from __future__ import annotations


def local_name(uri: str) -> str:
    """Return the name after a URI's fragment, or its last path segment.

    ``...CIM100#ACLineSegment`` and ``.../model/ACLineSegment`` both become
    ``ACLineSegment``.
    """
    return uri.rpartition("#" if "#" in uri else "/")[2]


def property_name(uri: str) -> str:
    """Return the local property name of a predicate URI.

    ``http://iec.ch/TC57/CIM100#IdentifiedObject.name`` becomes ``name``.
    """
    return local_name(uri).rpartition(".")[2]


def pluralize(name: str) -> str:
    """Compute canonical English plural for a CIM class name."""
    if name.endswith(("s", "x", "ch", "sh")):
        return f"{name}es"
    if name.endswith("y") and not name.endswith(("ay", "ey", "oy", "uy")):
        return f"{name[:-1]}ies"
    return f"{name}s"
