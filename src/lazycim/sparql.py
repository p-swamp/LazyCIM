"""Serialization of Python values into SPARQL terms.

Query text is assembled by string interpolation throughout the library, so a
value that carries a quote, a backslash or a space has to be escaped before it
reaches the query -- otherwise it ends the term it was meant to be part of and
changes what the query asks. Keeping that in one place means a fix here reaches
every query rather than half of them.
"""

from __future__ import annotations

from collections.abc import Iterable

#: Characters SPARQL 1.1 excludes from IRIREF above the space; everything
#: from the space down (C0 controls included) is excluded by code point.
_IRI_FORBIDDEN = frozenset('<>"{}|^`\\')

#: Escapes recognized inside a SPARQL string literal (ECHAR).
_LITERAL_ESCAPES = {
    "\\": "\\\\",
    '"': '\\"',
    "\n": "\\n",
    "\r": "\\r",
    "\t": "\\t",
    "\b": "\\b",
    "\f": "\\f",
}


def iri(value: str) -> str:
    """Render a URI as a SPARQL IRIREF.

    Raises
    ------
    TypeError
        If `value` is not a string.
    ValueError
        If `value` contains a character that cannot appear in an IRIREF.
        Emitting it anyway would silently produce a query that means something
        other than what the caller asked for.
    """
    if not isinstance(value, str):
        raise TypeError(f"A SPARQL IRI must be a string, got {type(value).__name__}")

    for character in value:
        if character in _IRI_FORBIDDEN or ord(character) <= 0x20:
            raise ValueError(
                f"{value!r} is not a valid IRI: it contains {character!r}, "
                "which SPARQL does not allow between < and >."
            )

    return f"<{value}>"


def literal(value: object) -> str:
    """Render a Python value as a SPARQL literal.

    Strings are quoted and escaped so that no input can terminate the literal
    early. Booleans are rendered before integers, because `bool` is an `int`
    subclass and `true` is not `1` to a SPARQL engine.

    Raises
    ------
    TypeError
        If the value has no SPARQL literal form.
    ValueError
        If a string contains a control character, which has no escape and
        cannot appear literally.
    """
    if isinstance(value, bool):
        return "true" if value else "false"

    if isinstance(value, (int, float)):
        return str(value)

    if isinstance(value, str):
        return f'"{_escape(value)}"'

    raise TypeError(f"Unsupported CIM filter literal: {type(value).__name__}")


def _escape(value: str) -> str:
    escaped: list[str] = []

    for character in value:
        replacement = _LITERAL_ESCAPES.get(character)
        if replacement is not None:
            escaped.append(replacement)
        elif ord(character) < 0x20 or ord(character) == 0x7F:
            raise ValueError(
                f"{value!r} contains control character {character!r}, "
                "which has no SPARQL escape."
            )
        else:
            escaped.append(character)

    return "".join(escaped)


def values_block(variable: str, terms: Iterable[str]) -> str:
    """Render an inline `VALUES` block binding `variable` to each IRI in `terms`.

    An empty block is valid SPARQL and binds nothing, which is the right
    behaviour for a batch that turned out to have no members.
    """
    rendered = " ".join(iri(term) for term in terms)
    if not rendered:
        return f"VALUES {variable} {{ }}"
    return f"VALUES {variable} {{ {rendered} }}"


__all__ = ["iri", "literal", "values_block"]
