"""Conversion between rdflib terms and the SPARQL-JSON contract backends speak.

Three places used to carry their own copy of these rules: the kgraphpy backend,
the test double, and the CIM/XML graph fixtures. Keeping one copy is what stops
them drifting apart.

Nothing here talks to a store. It is pure term handling plus the CIM/XML base
URI rule, which is the one piece of parsing that CGMES needs and rdflib does not
do on its own.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from typing import TYPE_CHECKING, Any

from rdflib import BNode, Graph, Literal, URIRef

if TYPE_CHECKING:
    from collections.abc import Iterable
    from pathlib import Path

    from rdflib.query import Result

    from lazycim.backend import SparqlJsonResult, SparqlValue

#: Base URI that ``rdf:ID`` fragments resolve against when none is given.
#:
#: A URN rather than a file path, because CGMES profile files refer to each
#: other by bare fragment and every file must resolve them the same way. See
#: :func:`parse_into`.
DEFAULT_PUBLIC_ID = "urn:cim"

#: URI schemes that mark a string as a reference rather than a literal.
_URI_PREFIXES = ("http://", "https://", "urn:")


def to_term(value: Any) -> URIRef | Literal | BNode:
    """Convert a Python value into the rdflib term a CIM graph stores for it.

    Parameters
    ----------
    value : Any
        The value to convert. Terms are passed through untouched.

    Returns
    -------
    URIRef | Literal | BNode
        A ``URIRef`` for strings carrying a URI scheme, a ``Literal`` otherwise.

    Notes
    -----
    The scheme test mirrors ``CIMRepository._looks_like_uri``. The two must
    agree: one decides how a value is written, the other how it is read back, so
    a value that round trips through the store has to be classified identically
    on both sides.
    """
    if isinstance(value, (URIRef, Literal, BNode)):
        return value
    if isinstance(value, str) and value.startswith(_URI_PREFIXES):
        return URIRef(value)
    return Literal(value)


def to_binding(term: Any) -> SparqlValue:
    """Render one rdflib term as a SPARQL-JSON binding value."""
    if isinstance(term, URIRef):
        return {"type": "uri", "value": str(term)}
    if isinstance(term, BNode):
        return {"type": "bnode", "value": str(term)}
    return {"type": "literal", "value": str(term)}


def result_to_sparql_json(result: Result) -> SparqlJsonResult:
    """Render an rdflib query result in the SPARQL-JSON shape backends return.

    Parameters
    ----------
    result : rdflib.query.Result
        The result of ``Graph.query``.

    Returns
    -------
    SparqlJsonResult
        ``{"head": {"vars": [...]}, "results": {"bindings": [...]}}``.

    Notes
    -----
    Unbound variables -- from an ``OPTIONAL`` that did not match, or a ``UNION``
    branch that does not project them -- are left out of their binding rather
    than carried as null, which is what the SPARQL results format specifies.

    rdflib pads a row with ``None`` up to the full variable list, so the zip
    below has equal-length inputs in practice. It is left non-strict anyway: a
    ``UNION`` can yield a genuinely short row, and row padding is an
    implementation detail of rdflib rather than something it promises.
    """
    variables = [str(variable) for variable in result.vars or []]

    bindings = []
    for row in result:
        binding = {}
        for variable, value in zip(variables, row):  # noqa: B905 - see above
            if value is not None:
                binding[variable] = to_binding(value)
        bindings.append(binding)

    return {"head": {"vars": variables}, "results": {"bindings": bindings}}


def parse_into(
    graph: Graph,
    sources: Iterable[str | Path],
    *,
    format: str | None = None,
    public_id: str = DEFAULT_PUBLIC_ID,
) -> Graph:
    """Parse RDF sources into ``graph`` under one shared base URI.

    Parameters
    ----------
    graph : Graph
        The graph to parse into. Returned for chaining.
    sources : Iterable[str | Path]
        Files to parse. Each is parsed under the same ``public_id``.
    format : str | None
        An rdflib parser name. ``None`` lets rdflib infer it from the suffix,
        which covers ``.xml``, ``.rdf``, ``.ttl`` and ``.jsonld`` -- needed
        because instance data is CIM/XML while profiles may be either.
    public_id : str
        Base URI that ``rdf:ID``/``rdf:about`` fragments resolve against.

    Returns
    -------
    Graph
        The same graph, with every source merged in.

    Notes
    -----
    CGMES splits one model across profile files that refer to each other by bare
    fragment (``rdf:ID="_x"`` here, ``rdf:about="#_x"`` there). Parsing each file
    under the same ``public_id`` is what makes those fragments name the same
    resource; parse them under their own file URIs and the EQ/TP/SSH links
    silently become distinct resources.

    ``public_id`` is a URN, which is not hierarchical, so rdflib leaves the
    references as relative ``#_x`` URIRefs rather than resolving them. They are
    rewritten to absolute form here, once, after every source is loaded.
    """
    for source in sources:
        graph.parse(str(source), format=format, publicID=public_id)

    _absolutise_fragments(graph, public_id)

    return graph


def _absolutise_fragments(graph: Graph, public_id: str) -> None:
    """Rewrite leftover relative ``#fragment`` references to absolute URIs."""

    def absolute(term: Any) -> Any:
        if isinstance(term, URIRef) and str(term).startswith("#"):
            return URIRef(f"{public_id}{term}")
        return term

    replacements = [
        (
            (subject, predicate, obj),
            (absolute(subject), absolute(predicate), absolute(obj)),
        )
        for subject, predicate, obj in graph
        if (absolute(subject), absolute(predicate), absolute(obj))
        != (subject, predicate, obj)
    ]

    for old_triple, new_triple in replacements:
        graph.remove(old_triple)
        graph.add(new_triple)
