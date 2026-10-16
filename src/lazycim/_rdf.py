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

from dataclasses import dataclass, field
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

#: The XML Schema datatype namespace, which is where a literal's range lives.
XSD_NS = "http://www.w3.org/2001/XMLSchema#"
_XSD_STRING = f"{XSD_NS}string"
_XSD_BOOLEAN = f"{XSD_NS}boolean"
_XSD_INTEGERS = frozenset(
    f"{XSD_NS}{name}"
    for name in (
        "integer",
        "int",
        "long",
        "short",
        "byte",
        "nonNegativeInteger",
        "positiveInteger",
        "nonPositiveInteger",
        "negativeInteger",
        "unsignedLong",
        "unsignedInt",
        "unsignedShort",
        "unsignedByte",
    )
)
_XSD_REALS = frozenset(f"{XSD_NS}{name}" for name in ("float", "double", "decimal"))


@dataclass(frozen=True)
class Term:
    """One RDF term as a store holds it: its lexical value and what kind it is.

    The Python value an object exposes (``0.05``) is not the term the store
    holds (``"0.050"^^xsd:double``, or a plain ``"0.05"``), and removing a value
    means removing *that* term. This is the shared record of it, so the reading
    side can keep what it saw and the writing side can hand it back.

    Attributes
    ----------
    value : str
        The IRI, blank-node label or lexical form.
    kind : str | None
        ``"uri"``, ``"literal"`` or ``"bnode"``; ``None`` when the source does
        not say, as for a backend that returns bare strings. Callers then fall
        back to guessing from the value.
    datatype : str | None
        The literal's datatype IRI; ``None`` for a plain or language literal.
    lang : str | None
        The literal's language tag.
    graph : str | None
        The named graph it was read from; ``None`` for the default graph, or
        when the read did not say. Not part of equality: a term is the same
        value wherever it is stored.
    """

    value: str
    kind: str | None = None
    datatype: str | None = None
    lang: str | None = None
    graph: str | None = field(default=None, compare=False)

    @property
    def is_reference(self) -> bool:
        """True for an IRI or blank node, False for a literal."""
        return self.kind in ("uri", "bnode")

    @classmethod
    def from_binding(cls, binding: Any) -> Term:
        """Build a term from a SPARQL-JSON binding, or from a bare value."""
        if isinstance(binding, Term):
            return binding
        if isinstance(binding, dict) and "value" in binding:
            kind = binding.get("type")
            return cls(
                str(binding["value"]),
                "literal" if kind == "typed-literal" else kind,
                binding.get("datatype"),
                binding.get("xml:lang"),
            )
        return cls(str(binding))

    @classmethod
    def from_rdflib(cls, term: Any) -> Term:
        """Build a term from an rdflib term."""
        if isinstance(term, URIRef):
            return cls(str(term), "uri")
        if isinstance(term, BNode):
            return cls(str(term), "bnode")
        if isinstance(term, Literal):
            datatype = None if term.datatype is None else str(term.datatype)
            return cls(str(term), "literal", datatype, term.language)
        return cls(str(term))

    def to_rdflib(self) -> URIRef | Literal | BNode:
        """The rdflib term this stands for, spelled exactly as it was stored.

        A literal is built without normalising, so ``"0.050"^^xsd:double`` stays
        ``0.050`` and removing it removes what the store actually holds.
        """
        if self.kind == "uri":
            return URIRef(self.value)
        if self.kind == "bnode":
            return BNode(self.value)
        if self.kind == "literal":
            return Literal(
                self.value,
                lang=self.lang,
                datatype=None if self.datatype is None else URIRef(self.datatype),
                normalize=False,
            )
        return to_term(self.value)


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
    Only ``http://``, ``https://`` and ``urn:`` mark a reference here.
    ``lazycim._rows.looks_like_uri``, which decides how a value is read back, is
    wider: it takes any ``scheme://``, so that stores which emit ``file://``
    resource IRIs still read as references. A string such as ``ftp://host`` is
    therefore read as a reference but written as a literal; write it as a
    ``URIRef`` to keep it one.
    """
    if isinstance(value, Term):
        return value.to_rdflib()
    if isinstance(value, (URIRef, Literal, BNode)):
        return value
    if isinstance(value, str) and value.startswith(_URI_PREFIXES):
        return URIRef(value)
    return Literal(value)


def to_binding(term: Any) -> SparqlValue:
    """Render one rdflib term as a SPARQL-JSON binding value.

    A typed literal carries its ``datatype`` and a language-tagged one its
    ``xml:lang``, as the SPARQL results format specifies. A plain literal has
    neither, which is how a reader tells it from an ``xsd:string`` one.
    """
    if isinstance(term, URIRef):
        return {"type": "uri", "value": str(term)}
    if isinstance(term, BNode):
        return {"type": "bnode", "value": str(term)}
    binding: SparqlValue = {"type": "literal", "value": str(term)}
    if isinstance(term, Literal):
        if term.datatype is not None:
            binding["datatype"] = str(term.datatype)
        if term.language:
            binding["xml:lang"] = term.language
    return binding


def coerce_literal(value: Any) -> Any:
    """Coerce RDF string literals to native Python bool, int, or float when possible."""
    if not isinstance(value, str):
        return value

    lower = value.lower()
    if lower == "true":
        return True
    if lower == "false":
        return False

    try:
        if "." in value or "e" in lower:
            return float(value)
        return int(value)
    except ValueError:
        return value


def lexical_form(value: Any) -> str:
    """Spell a Python value the way CIM/XML spells it: ``true``, not ``True``."""
    if isinstance(value, bool):
        return "true" if value else "false"
    return str(value)


def to_sparql(value: object) -> str:
    """Render a Python value or rdflib term as SPARQL syntax.

    ``None`` is ``UNDEF``. A string with a URI scheme is a reference and any
    other value a literal, the rule :func:`to_term` applies when writing.
    """
    if value is None:
        return "UNDEF"
    term = to_term(value)
    if isinstance(term, URIRef):
        return f"<{term}>"
    if isinstance(term, BNode):
        return f"_:{term}"
    return term.n3()


def is_xsd(range_uri: str | None) -> bool:
    """True when ``range_uri`` is an XML Schema datatype."""
    return range_uri is not None and range_uri.startswith(XSD_NS)


def encode(
    value: Any,
    existing: Term | None = None,
    range_uri: str | None = None,
    is_attribute: bool = False,
) -> URIRef | Literal | BNode:
    """Choose the RDF term that stores ``value`` on a field.

    Parameters
    ----------
    value : Any
        What the field now holds. An rdflib term or a :class:`Term` is used as
        it is.
    existing : Term | None
        The term the store held for this field before the edit. Its datatype and
        language carry over, so a plain literal stays plain and a typed one stays
        typed.
    range_uri : str | None
        The ``rdfs:range`` the ontology declares for the field.
    is_attribute : bool
        Whether the ontology says the field is a literal attribute
        (``cims:dataType``), as opposed to an association to another resource.

    Returns
    -------
    URIRef | Literal | BNode
        The term to add.

    Notes
    -----
    In order: a stored reference stays a reference, and a stored literal passes
    its datatype and language on. With nothing stored, an XSD range types the
    value, a ``cims:dataType`` attribute is written plain (CIM/XML has no
    datatypes), and anything else gets the type Python implies. Strings stay
    plain whatever the range. A string with a URI scheme becomes an IRI only
    when the field is not an attribute: a URL in a description is text.
    """
    if isinstance(value, (Term, URIRef, Literal, BNode)):
        return to_term(value)

    if isinstance(value, str) and value.startswith(_URI_PREFIXES):
        if existing is not None:
            return URIRef(value) if existing.is_reference else Literal(value)
        if is_attribute or is_xsd(range_uri):
            return Literal(value)
        return URIRef(value)

    if existing is not None and not existing.is_reference:
        if existing.lang and isinstance(value, str):
            return Literal(value, lang=existing.lang)
        if existing.datatype is not None and (
            not isinstance(value, str) or existing.datatype == _XSD_STRING
        ):
            return Literal(lexical_form(value), datatype=URIRef(existing.datatype))
        if existing.kind == "literal":
            return Literal(lexical_form(value))

    if isinstance(value, str):
        return Literal(value)
    if is_xsd(range_uri):
        return Literal(lexical_form(value), datatype=URIRef(range_uri))
    if is_attribute:
        return Literal(lexical_form(value))
    return Literal(value)


def decode(term: Term, range_uri: str | None = None) -> Any:
    """Read the Python value a literal term stands for.

    A typed literal is read by its datatype: ``xsd:string`` is never coerced,
    so a name that happens to read ``"1"`` stays text. A plain literal has no
    datatype to go by, so it is coerced by its look, as CIM/XML needs, unless
    the ontology says its range is ``xsd:string``. A reference is returned as
    its IRI.
    """
    if term.is_reference or term.lang:
        return term.value

    datatype = term.datatype
    if datatype is None:
        if range_uri == _XSD_STRING:
            return term.value
        return coerce_literal(term.value)

    if datatype == _XSD_STRING:
        return term.value
    try:
        if datatype == _XSD_BOOLEAN:
            lowered = term.value.strip().lower()
            if lowered in ("true", "1"):
                return True
            if lowered in ("false", "0"):
                return False
        elif datatype in _XSD_INTEGERS:
            return int(term.value)
        elif datatype in _XSD_REALS:
            return float(term.value)
    except ValueError:
        pass
    return coerce_literal(term.value)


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
        (triple, rewritten)
        for triple in graph
        if (rewritten := tuple(absolute(term) for term in triple)) != triple
    ]

    for old_triple, new_triple in replacements:
        graph.remove(old_triple)
        graph.add(new_triple)
