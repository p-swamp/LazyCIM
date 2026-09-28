"""Which CGMES profile declares which predicate and class.

A property in CGMES RDFS names no profile of its own; it belongs to whichever
vocabulary document declares it, and a shared one such as
``IdentifiedObject.name`` belongs to several.
"""

from rdflib import URIRef

from lazycim.export import ProfileIndex, SourceFile, vocabulary_source

from ..fixtures.cgmes_mini import (
    CIM,
    EQ_PROFILE,
    SSH_PROFILE,
    TP_PROFILE,
    VOCABULARY_FILES,
)


def cim(name: str) -> URIRef:
    return URIRef(f"{CIM}{name}")


def mini_index() -> ProfileIndex:
    return ProfileIndex.from_sources(
        vocabulary_source(path) for path in VOCABULARY_FILES
    )


def test_a_vocabulary_source_names_its_profile():
    source = vocabulary_source(VOCABULARY_FILES[1])

    assert source.kind == "vocabulary"
    assert source.keyword == "SSH"
    assert source.profiles == frozenset({SSH_PROFILE})
    assert (cim("Equipment.inService"), None, None) in source.triples


def test_a_predicate_belongs_to_every_vocabulary_declaring_it():
    index = mini_index()

    assert index.profiles_of_predicate(cim("IdentifiedObject.name")) == {
        EQ_PROFILE,
        TP_PROFILE,
    }
    assert index.profiles_of_predicate(cim("Equipment.inService")) == {SSH_PROFILE}
    assert index.profiles_of_predicate(cim("Terminal.TopologicalNode")) == {TP_PROFILE}


def test_an_undeclared_predicate_belongs_to_no_profile():
    index = mini_index()

    extension = URIRef("http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#x")

    assert index.profiles_of_predicate(extension) == frozenset()


def test_a_class_belongs_to_every_vocabulary_declaring_it():
    index = mini_index()

    assert index.profiles_of_class(cim("Terminal")) == {
        EQ_PROFILE,
        SSH_PROFILE,
        TP_PROFILE,
    }
    assert index.profiles_of_class(cim("TopologicalNode")) == {TP_PROFILE}


def test_a_profile_iri_resolves_to_its_keyword():
    index = mini_index()

    assert index.keyword(EQ_PROFILE) == "EQ"
    assert index.keyword(TP_PROFILE) == "TP"
    assert index.keyword("http://example.org/unknown/1.0") is None


def test_only_vocabulary_sources_contribute():
    vocabulary = vocabulary_source(VOCABULARY_FILES[0])
    instance = SourceFile(
        path=VOCABULARY_FILES[1],
        kind="instance",
        triples=vocabulary_source(VOCABULARY_FILES[1]).triples,
    )

    index = ProfileIndex.from_sources([vocabulary, instance])

    assert index.profiles_of_predicate(cim("Equipment.inService")) == frozenset()
