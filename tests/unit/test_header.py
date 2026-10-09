"""Reading a model header: the W3C vocabularies first, CIM 61970-552 as fallback.

A CGMES 3.0 file opens with an ``md:FullModel``; a Network Code file with a
``dcat:Dataset``, described in DCAT and Dublin Core. Both say the same things
-- which profiles the data conforms to, when it was issued, what it replaces
and what it needs -- so every role is read from the W3C term when the header
states it, and from the ``md:`` term otherwise.
"""

from rdflib import Graph, Literal, URIRef

from lazycim._header import CIM, W3C, find_header, first_value, values

RDF_TYPE = URIRef("http://www.w3.org/1999/02/22-rdf-syntax-ns#type")
DCAT = "http://www.w3.org/ns/dcat#"
DCTERMS = "http://purl.org/dc/terms/"
MD = "http://iec.ch/TC57/61970-552/ModelDescription/1#"

SUBJECT = URIRef("urn:uuid:0a000000-0000-4000-8000-000000000001")
CONTINGENCY = "https://ap.cim4.eu/Contingency/2.3"
EQUIPMENT = "http://iec.ch/TC57/ns/CIM/CoreEquipment-EU/3.0"


def header(*statements) -> Graph:
    graph = Graph()
    for predicate, obj in statements:
        graph.add((SUBJECT, URIRef(predicate), obj))
    return graph


def test_a_dcat_dataset_is_a_w3c_header():
    graph = header(
        (RDF_TYPE, URIRef(f"{DCAT}Dataset")),
        (f"{DCTERMS}conformsTo", URIRef(CONTINGENCY)),
    )

    found = find_header(graph)

    assert found.subject == SUBJECT
    assert found.vocabulary is W3C
    assert found.profiles == frozenset({CONTINGENCY})


def test_a_full_model_is_a_cim_header():
    graph = header(
        (RDF_TYPE, URIRef(f"{MD}FullModel")),
        (f"{MD}Model.profile", Literal(EQUIPMENT)),
    )

    found = find_header(graph)

    assert found.subject == SUBJECT
    assert found.vocabulary is CIM
    assert found.profiles == frozenset({EQUIPMENT})


def test_a_header_typed_both_ways_is_read_as_w3c():
    graph = header(
        (RDF_TYPE, URIRef(f"{MD}FullModel")),
        (RDF_TYPE, URIRef(f"{DCAT}Dataset")),
    )

    assert find_header(graph).vocabulary is W3C


def test_each_role_falls_back_to_its_cim_term():
    # A W3C header that only states its profile the 552 way still has one.
    graph = header(
        (RDF_TYPE, URIRef(f"{DCAT}Dataset")),
        (f"{MD}Model.profile", Literal(EQUIPMENT)),
    )

    assert find_header(graph).profiles == frozenset({EQUIPMENT})


def test_the_w3c_term_wins_when_both_are_stated():
    graph = header(
        (RDF_TYPE, URIRef(f"{MD}FullModel")),
        (f"{DCTERMS}conformsTo", URIRef(CONTINGENCY)),
        (f"{MD}Model.profile", Literal(EQUIPMENT)),
    )

    assert find_header(graph).profiles == frozenset({CONTINGENCY})


def test_a_graph_without_a_header_has_none():
    assert find_header(Graph()) is None


def test_values_and_first_value_read_a_role_w3c_first():
    graph = header(
        (RDF_TYPE, URIRef(f"{DCAT}Dataset")),
        (f"{DCTERMS}issued", Literal("2026-09-30T12:00:00Z")),
        (f"{MD}Model.created", Literal("2020-01-01T00:00:00Z")),
        (f"{DCTERMS}requires", URIRef("urn:uuid:1")),
        (f"{DCTERMS}requires", URIRef("urn:uuid:2")),
    )

    assert first_value(graph, SUBJECT, "issued") == Literal("2026-09-30T12:00:00Z")
    assert set(values(graph, SUBJECT, "depends_on")) == {
        URIRef("urn:uuid:1"),
        URIRef("urn:uuid:2"),
    }
    assert first_value(graph, SUBJECT, "version") is None


def test_the_two_vocabularies_name_the_same_roles():
    assert W3C.type == URIRef(f"{DCAT}Dataset")
    assert W3C.supersedes == URIRef(f"{DCAT}previousVersion")
    assert W3C.depends_on == URIRef(f"{DCTERMS}requires")
    assert CIM.type == URIRef(f"{MD}FullModel")
    assert CIM.supersedes == URIRef(f"{MD}Model.Supersedes")
    assert CIM.depends_on == URIRef(f"{MD}Model.DependentOn")
