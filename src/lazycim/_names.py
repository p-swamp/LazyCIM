"""Pure helpers for the names CIM encodes in its URIs."""

from __future__ import annotations


def property_name(uri: str) -> str:
    """Return the local property name of a predicate URI.

    ``http://iec.ch/TC57/CIM100#IdentifiedObject.name`` becomes ``name``.
    """
    name = uri.split("#")[-1] if "#" in uri else uri.split("/")[-1]
    if "." in name:
        name = name.split(".")[-1]
    return name
