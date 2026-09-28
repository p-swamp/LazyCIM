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
    MINI_DIR,
    SSH_PROFILE,
    TP_PROFILE,
    VOCABULARY_FILES,
)

CIMS = "http://iec.ch/TC57/1999/rdf-schema-extensions-19990926#"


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


def test_a_vocabulary_source_accepts_a_relative_path(monkeypatch):
    monkeypatch.chdir(MINI_DIR)

    source = vocabulary_source("mini_SSH.rdf")

    assert source.keyword == "SSH"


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


# ======================================================
# The type a file states for a subject
#
# A profile file types each subject it describes, and each file uses the most
# specific *concrete* class its own vocabulary declares: Nordic44's SSH file
# calls a line cim:Equipment, because SSH declares neither ACLineSegment nor
# Conductor and ConductingEquipment is abstract there.
# ======================================================


def test_the_most_specific_type_skips_abstract_classes():
    index = mini_index()

    assert index.most_specific({cim("ACLineSegment")}, SSH_PROFILE) == cim("Equipment")


def test_a_class_the_profile_declares_is_its_own_most_specific_type():
    index = mini_index()

    assert index.most_specific({cim("Breaker")}, SSH_PROFILE) == cim("Breaker")
    assert index.most_specific(
        {cim("ACLineSegment"), cim("Equipment")}, EQ_PROFILE
    ) == cim("ACLineSegment")


def test_a_profile_that_declares_no_ancestor_has_no_type():
    index = mini_index()

    assert index.most_specific({cim("ACLineSegment")}, TP_PROFILE) is None


def test_without_stereotypes_any_declared_class_will_do():
    vocabulary = vocabulary_source(VOCABULARY_FILES[1])
    stereotype = URIRef(f"{CIMS}stereotype")
    vocabulary.triples.remove((None, stereotype, None))

    index = ProfileIndex.from_sources(
        [vocabulary_source(VOCABULARY_FILES[0]), vocabulary]
    )

    assert index.most_specific({cim("Breaker")}, SSH_PROFILE) == cim("Breaker")
    assert index.most_specific({cim("Conductor")}, SSH_PROFILE) == cim(
        "ConductingEquipment"
    )
