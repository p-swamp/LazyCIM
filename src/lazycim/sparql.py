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


def with_dataset(query: str, dataset: str) -> str:
    """Put a dataset clause (``FROM <g>``, ``FROM NAMED <g>``) into `query`.

    It goes in front of the query's ``WHERE`` -- the keyword, or the opening
    brace when the keyword is left out -- which is where SPARQL wants it. IRIs,
    strings, comments and variables before that point are skipped, so a prefix
    or variable spelled ``where`` is not taken for the clause. An empty
    `dataset` returns `query` unchanged.

    Raises
    ------
    ValueError
        When `query` has no ``WHERE`` clause to put the dataset before.
    """
    if not dataset:
        return query
    at = _where_clause_start(query)
    if at is None:
        raise ValueError(f"no WHERE clause to scope by dataset in:\n{query}")
    head = query[:at]
    space = "" if head[-1:].isspace() else " "
    return f"{head}{space}{dataset}{query[at:]}"


def has_dataset_clause(query: str) -> bool:
    """Whether `query` names its own graphs with ``FROM`` or ``FROM NAMED``.

    Only the part before the ``WHERE`` clause is read, with IRIs, strings,
    comments, variables and prefixed names skipped, so a ``from`` spelled in
    any of those is not taken for the clause.
    """
    return _scan_head(query)[1]


def _where_clause_start(query: str) -> int | None:
    """Where the outer ``WHERE`` clause of `query` starts, or None."""
    return _scan_head(query)[0]


def _scan_head(query: str) -> tuple[int | None, bool]:
    """Where the outer ``WHERE`` clause starts, and whether a ``FROM`` came before."""
    i, end = 0, len(query)
    saw_from = False
    while i < end:
        char = query[i]
        if char == "<":  # An IRI; only IRIs use < before the WHERE clause.
            close = query.find(">", i + 1)
            i = end if close < 0 else close + 1
        elif char == "#":  # A comment, to the end of the line.
            newline = query.find("\n", i)
            i = end if newline < 0 else newline + 1
        elif char in "\"'":
            i = _string_end(query, i)
        elif char == "{":
            return i, saw_from
        elif char in "?$":  # A variable, whatever its name.
            i = _name_end(query, i + 1)
        elif char.isalpha() or char == "_":
            word_end = _name_end(query, i)
            word = query[i:word_end].upper()
            if query[word_end : word_end + 1] == ":":  # A prefixed name.
                i = _name_end(query, word_end + 1)
            elif word == "WHERE":
                return i, saw_from
            else:
                saw_from = saw_from or word == "FROM"
                i = word_end
        else:
            i += 1
    return None, saw_from


def _name_end(text: str, start: int) -> int:
    """The index just past the name (letters, digits, ``_``) at `start`."""
    i = start
    while i < len(text) and (text[i].isalnum() or text[i] == "_"):
        i += 1
    return i


def _string_end(text: str, start: int) -> int:
    """The index just past the string literal that opens at `start`."""
    quote = text[start]
    i = start + 1
    while i < len(text):
        if text[i] == "\\":
            i += 2
        elif text[i] == quote:
            return i + 1
        else:
            i += 1
    return len(text)


__all__ = ["has_dataset_clause", "iri", "literal", "values_block", "with_dataset"]
