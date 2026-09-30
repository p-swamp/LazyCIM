"""Which CGMES profile declares which predicate and class.

A property in CGMES RDFS names no profile of its own; it belongs to whichever
vocabulary document declares it, and a shared one such as
``IdentifiedObject.name`` belongs to several.
"""

from pathlib import Path

from rdflib import Graph, Literal, URIRef

from lazycim.constants import (
    CIMS_STEREOTYPE,
    RDF_PROPERTY,
    RDF_TYPE,
    RDFS_CLASS,
    RDFS_DOMAIN,
    RDFS_SUBCLASS_OF,
    UML_CONCRETE,
)
from lazycim.export import ProfileIndex, SourceFile, vocabulary_source

from ..fixtures.cgmes_mini import (
    CIM,
    EQ_PROFILE,
    MINI_DIR,
    SSH_PROFILE,
    TP_PROFILE,
    VOCABULARY_FILES,
)
from ..fixtures.nc_mini import (
    CO_APPLICATION_PROFILE,
    CO_DESCRIPTOR,
    CO_PRIOR_VERSION,
    CO_PROFILE_IRI,
    CO_VOCABULARY,
    CO_VOCABULARY_IRI,
    EQ_APPLICATION_PROFILE,
    EQ_DESCRIPTOR,
    NC_NAMESPACE_CONFORMANCE,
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


# ======================================================
# What counts as a declaration
#
# Every statement below is a near miss: it mentions the right term in the wrong
# role, and must not make anything a property, a class, concrete or a parent.
# ======================================================

EX = "http://example.org/v#"
PROFILE = "http://example.org/profile/1.0"


def ex(name: str) -> URIRef:
    return URIRef(f"{EX}{name}")


def synthetic_vocabulary() -> SourceFile:
    graph = Graph()
    rdf_type, domain = URIRef(RDF_TYPE), URIRef(RDFS_DOMAIN)
    stereotype, concrete = URIRef(CIMS_STEREOTYPE), URIRef(UML_CONCRETE)
    # What it does declare.
    graph.add((ex("typedProperty"), rdf_type, URIRef(RDF_PROPERTY)))
    graph.add((ex("domainProperty"), domain, ex("Concrete")))
    for name in ("Concrete", "Base", "Abstract", "Enum", "Tricky"):
        graph.add((ex(name), rdf_type, URIRef(RDFS_CLASS)))
    graph.add((ex("Concrete"), stereotype, concrete))
    graph.add((ex("Concrete"), URIRef(RDFS_SUBCLASS_OF), ex("Base")))
    graph.add((ex("Enum"), stereotype, Literal("enumeration")))
    graph.add((ex("Tricky"), URIRef(f"{EX}says"), concrete))
    # Near misses.
    graph.add((ex("seeAlsoProperty"), URIRef(f"{EX}seeAlso"), URIRef(RDF_PROPERTY)))
    graph.add((ex("seeAlsoClass"), URIRef(f"{EX}seeAlso"), URIRef(RDFS_CLASS)))
    graph.add((ex("otherKind"), rdf_type, ex("Else")))
    graph.add((ex("labelled"), URIRef(f"{EX}label"), Literal("a label")))
    return SourceFile(
        path=Path("synthetic.rdf"),
        kind="vocabulary",
        triples=graph,
        profiles=frozenset({PROFILE}),
        keyword="SYN",
    )


def synthetic_index() -> ProfileIndex:
    return ProfileIndex.from_sources([synthetic_vocabulary()])


def test_a_property_is_typed_or_has_a_domain_and_nothing_else_is():
    index = synthetic_index()

    declared = {
        name
        for name in (
            "typedProperty",
            "domainProperty",
            "seeAlsoProperty",
            "otherKind",
            "labelled",
            "Concrete",
        )
        if index.profiles_of_predicate(ex(name))
    }

    assert declared == {"typedProperty", "domainProperty"}


def test_a_class_is_what_the_vocabulary_types_as_one_and_nothing_else_is():
    index = synthetic_index()

    declared = {
        name
        for name in (
            "Concrete",
            "Base",
            "seeAlsoClass",
            "otherKind",
            "typedProperty",
            "labelled",
        )
        if index.profiles_of_class(ex(name))
    }

    assert declared == {"Concrete", "Base"}


def test_only_a_class_stereotyped_concrete_can_be_instantiated():
    index = synthetic_index()

    assert index.most_specific({ex("Concrete")}, PROFILE) == ex("Concrete")
    for name in ("Abstract", "Enum", "Tricky", "Base"):
        assert index.most_specific({ex(name)}, PROFILE) is None, name


def test_only_a_subclass_statement_makes_a_parent():
    index = synthetic_index()

    assert index._ancestry(ex("Concrete")) == [(0, ex("Concrete")), (1, ex("Base"))]
    assert index._ancestry(ex("labelled")) == [(0, ex("labelled"))]


def test_a_vocabulary_listed_after_an_instance_file_still_counts():
    instance = SourceFile(path=Path("data.xml"), kind="instance", triples=Graph())

    index = ProfileIndex.from_sources([instance, synthetic_vocabulary()])

    assert index.profiles_of_predicate(ex("typedProperty")) == {PROFILE}


# ======================================================
# Walking up the class hierarchy
# ======================================================


def hierarchy() -> ProfileIndex:
    # D is a subclass of B and C, both subclasses of A; E is a subclass of M,
    # which is a subclass of A2.
    return ProfileIndex(
        {},
        {},
        {},
        parents={
            ex("D"): frozenset({ex("B"), ex("C")}),
            ex("B"): frozenset({ex("A")}),
            ex("C"): frozenset({ex("A")}),
            ex("E"): frozenset({ex("M")}),
            ex("M"): frozenset({ex("A2")}),
        },
    )


def test_ancestors_come_nearest_first_each_once():
    assert hierarchy()._ancestry(ex("D")) == [
        (0, ex("D")),
        (1, ex("B")),
        (1, ex("C")),
        (2, ex("A")),
    ]


def test_a_chain_counts_one_step_per_generation():
    assert hierarchy()._ancestry(ex("E")) == [
        (0, ex("E")),
        (1, ex("M")),
        (2, ex("A2")),
    ]


def test_a_class_of_its_own_beats_the_parent_of_another():
    index = ProfileIndex(
        {},
        {ex("Parent"): frozenset({PROFILE}), ex("Own"): frozenset({PROFILE})},
        {PROFILE: "X"},
        parents={ex("Child"): frozenset({ex("Parent")})},
    )

    assert index.most_specific([ex("Child"), ex("Own")], PROFILE) == ex("Own")


def test_the_nearer_ancestor_beats_a_farther_one_that_sorts_first():
    index = ProfileIndex(
        {},
        {ex("Near"): frozenset({PROFILE}), ex("Far"): frozenset({PROFILE})},
        {PROFILE: "X"},
        parents={
            ex("A"): frozenset({ex("Near")}),
            ex("B"): frozenset({ex("Mid")}),
            ex("Mid"): frozenset({ex("Far")}),
        },
    )

    assert index.most_specific([ex("B"), ex("A")], PROFILE) == ex("Near")


def test_equally_near_classes_settle_on_the_lower_iri_whatever_the_order():
    declared = {ex("B"): frozenset({PROFILE}), ex("A"): frozenset({PROFILE})}
    index = ProfileIndex({}, declared, {PROFILE: "X"})

    assert index.most_specific([ex("B"), ex("A")], PROFILE) == ex("A")
    assert index.most_specific([ex("A"), ex("B")], PROFILE) == ex("A")


# ======================================================
# Reading a vocabulary file
# ======================================================


def write_vocabulary(path: Path, body: str) -> Path:
    path.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#">
{body}
</rdf:RDF>
""",
        encoding="utf-8",
    )
    return path


def test_a_relative_identifier_resolves_against_the_vocabulary_file(tmp_path):
    path = write_vocabulary(tmp_path / "v.rdf", '<rdfs:Class rdf:about="Thing"/>')

    source = vocabulary_source(path)

    resolved = URIRef(path.resolve().parent.as_uri() + "/Thing")
    assert (resolved, URIRef(RDF_TYPE), URIRef(RDFS_CLASS)) in source.triples


def test_a_vocabulary_without_an_ontology_has_no_keyword(tmp_path):
    path = write_vocabulary(tmp_path / "v.rdf", '<rdfs:Class rdf:about="Thing"/>')

    source = vocabulary_source(path)

    assert source.keyword is None
    assert source.profiles == frozenset()


# Which vocabulary an instance file's profile names
#
# W3C first: a DX-PROF descriptor ties an application profile -- what a
# Network Code file conforms to -- to the vocabulary it is made of. Without a
# descriptor, a profile names a vocabulary only by being its versionIRI, the
# way a CGMES md:Model.profile does.
# ======================================================


def nc_index(*paths) -> ProfileIndex:
    return ProfileIndex.from_sources(vocabulary_source(path) for path in paths)


def test_a_prof_descriptor_ties_an_application_profile_to_its_vocabulary():
    index = nc_index(CO_VOCABULARY, CO_DESCRIPTOR)

    assert index.resolve({CO_APPLICATION_PROFILE}) == {CO_VOCABULARY_IRI}


def test_a_profile_is_found_by_its_iri_or_prior_version_too():
    index = nc_index(CO_VOCABULARY, CO_DESCRIPTOR)

    assert index.resolve({CO_PROFILE_IRI}) == {CO_VOCABULARY_IRI}
    assert index.resolve({CO_PRIOR_VERSION}) == {CO_VOCABULARY_IRI}


def test_a_descriptor_can_name_its_vocabulary_by_file_name():
    # ENTSO-E's CGMES descriptors give the vocabulary resource an IRI of its
    # own; only the artifact's file name says which RDFS document it is.
    index = nc_index(VOCABULARY_FILES[0], EQ_DESCRIPTOR)

    assert index.resolve({EQ_APPLICATION_PROFILE}) == {EQ_PROFILE}


def test_without_a_descriptor_a_profile_names_the_vocabulary_directly():
    index = mini_index()

    assert index.resolve({EQ_PROFILE, SSH_PROFILE}) == {EQ_PROFILE, SSH_PROFILE}


def test_a_conformance_that_names_no_vocabulary_is_ignored():
    # NC files also "conform to" the nc namespace and CIM100; neither is a
    # profile any vocabulary declares.
    index = nc_index(CO_VOCABULARY, CO_DESCRIPTOR)

    assert index.resolve({CO_APPLICATION_PROFILE, NC_NAMESPACE_CONFORMANCE}) == {
        CO_VOCABULARY_IRI
    }
    assert index.resolve({"http://example.org/unknown/1.0"}) == frozenset()


def test_a_descriptor_is_not_a_vocabulary_of_its_own():
    descriptor = vocabulary_source(CO_DESCRIPTOR)

    assert descriptor.kind == "vocabulary"
    assert descriptor.profiles == frozenset()
    assert descriptor.keyword is None


def test_an_application_profile_has_its_vocabularys_keyword():
    index = nc_index(CO_VOCABULARY, CO_DESCRIPTOR)

    assert index.keyword(CO_APPLICATION_PROFILE) == "CO"
    assert index.keyword(NC_NAMESPACE_CONFORMANCE) is None


def test_a_profile_without_a_vocabulary_resource_names_nothing(tmp_path):
    # Only the constraints resource is left: the profile names no vocabulary.
    text = CO_DESCRIPTOR.read_text(encoding="utf-8").replace(
        '<prof:hasResource rdf:resource="https://ap-voc.cim4.eu/Contingency/2.3"/>',
        "",
    )
    descriptor = tmp_path / "constraints-only-PROF.rdf"
    descriptor.write_text(text, encoding="utf-8")

    assert vocabulary_source(descriptor).profile_vocabularies == {}
    assert nc_index(CO_VOCABULARY, descriptor).resolve({CO_APPLICATION_PROFILE}) == (
        frozenset()
    )
