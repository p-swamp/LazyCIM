"""Fingerprinting the store, to learn cheaply whether anything changed.

A SPARQL endpoint offers no change feed, so the probe summarises the triples in
one aggregate query. Two summaries that differ prove the data changed; two that
match mean it almost certainly did not. It is a heuristic, not a guarantee: an
edit that leaves every component below unchanged goes unseen.
"""

from __future__ import annotations

from dataclasses import dataclass

XSD_DECIMAL = "<http://www.w3.org/2001/XMLSchema#decimal>"

#: Each output of the probe query, in the order a token keeps them.
#:
#: ``triples``       how many statements there are
#: ``length``        the total length of every object, so a longer value shows
#: ``numeric``       the sum of the objects that read as numbers, so a changed
#:                   number shows even when its length did not
#: ``hex_letters``   a checksum of the objects' MD5 digests, so a same-length
#: ``hex_abc``       rename shows; two independent counts keep a coincidence rare
COMPONENTS = ("triples", "length", "numeric", "hex_letters", "hex_abc")


@dataclass(frozen=True)
class ChangeToken:
    """An opaque fingerprint of the store at one moment.

    Tokens compare for equality and nothing else. Two tokens of different
    scopes are never equal, so a class-scoped token cannot be mistaken for a
    whole-store one.

    Attributes
    ----------
    scope : tuple[str, str] | None
        The class name and namespace the fingerprint covers, or ``None`` for
        every triple in the store.
    values : tuple[str, ...]
        The aggregate results, as the store returned them.
    """

    scope: tuple[str, str] | None
    values: tuple[str, ...]

    @classmethod
    def from_row(
        cls, scope: tuple[str, str] | None, row: dict[str, str]
    ) -> ChangeToken:
        """Build a token from the one row the probe query returns.

        An aggregate over nothing may leave an output unbound, which reads as
        zero rather than as a different fingerprint.
        """
        return cls(scope, tuple(row.get(name, "0") for name in COMPONENTS))


def probe_query(patterns: str | None = None, subject: str = "?s") -> str:
    """The aggregate query behind a token.

    Parameters
    ----------
    patterns : str | None
        Graph patterns binding `subject`, to cover only those subjects. ``None``
        covers every triple.
    subject : str
        The variable `patterns` binds.
    """
    scope = f"{patterns}\n" if patterns else ""
    # COALESCE keeps one value that is not a number, or that has no string form,
    # from turning the whole aggregate into an error.
    return f"""
        SELECT (COUNT(*) AS ?triples)
               (SUM(COALESCE(STRLEN(STR(?o)), 0)) AS ?length)
               (SUM(COALESCE({XSD_DECIMAL}(STR(?o)), 0)) AS ?numeric)
               (SUM(STRLEN(REPLACE(?digest, "[0-9]", ""))) AS ?hex_letters)
               (SUM(STRLEN(REPLACE(?digest, "[^a-c]", ""))) AS ?hex_abc)
        WHERE {{
            {scope}{subject} ?p ?o .
            BIND(MD5(STR(?o)) AS ?digest)
        }}
    """


__all__ = ["COMPONENTS", "ChangeToken", "probe_query"]
