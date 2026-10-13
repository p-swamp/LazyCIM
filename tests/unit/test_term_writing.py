"""An edit removes the term the store held and writes one in the same spelling."""

import pytest
from rdflib import Literal, URIRef
from rdflib.namespace import XSD

from lazycim import CIMRepository
from lazycim._rdf import Term

from ..conftest import RecordingRDFStore
from ..fixtures.namespaces import (
    CIM,
    LINE,
    LOCATION,
    multi_namespace_graph,
)

R = f"{CIM}Conductor.r"
X = f"{CIM}Conductor.x"
NAME = f"{CIM}IdentifiedObject.name"
DESCRIPTION = f"{CIM}IdentifiedObject.description"


def repository(*triples):
    """The multi-namespace model with `triples` set on top, as (s, p, o)."""
    graph = multi_namespace_graph()
    for subject, predicate, obj in triples:
        graph.set((URIRef(subject), URIRef(predicate), obj))
    return CIMRepository(RecordingRDFStore(graph), default_namespace=CIM)


def stored(repo, subject, predicate):
    return sorted(repo.db.graph.objects(URIRef(subject), URIRef(predicate)))


def only(terms):
    assert len(terms) == 1, terms
    return terms[0]


# ======================================================
# Lexical forms
# ======================================================


@pytest.mark.parametrize(
    ("stored_term", "new_value", "expected"),
    [
        (Literal("0.050"), 0.07, Literal("0.07")),
        (Literal("0.05", datatype=XSD.double), 0.07, Literal(0.07)),
        (
            Literal("0.050", datatype=XSD.double, normalize=False),
            0.07,
            Literal(0.07),
        ),
        (
            Literal("0.05", datatype=XSD.float),
            0.07,
            Literal("0.07", datatype=XSD.float),
        ),
        (
            Literal("0.05", datatype=XSD.decimal),
            0.07,
            Literal("0.07", datatype=XSD.decimal),
        ),
        (Literal("2"), 3, Literal("3")),
        (Literal(2), 3, Literal(3)),
        (Literal("false"), True, Literal("true")),
        (Literal(False), True, Literal(True)),
    ],
    ids=[
        "plain-noncanonical",
        "double",
        "double-noncanonical",
        "float",
        "decimal",
        "plain-int",
        "typed-int",
        "plain-bool",
        "typed-bool",
    ],
)
def test_an_edit_replaces_the_stored_term_and_keeps_its_spelling(
    stored_term, new_value, expected
):
    repo = repository((LINE, R, stored_term))
    line = repo.from_uri(LINE)

    line.r = new_value
    repo.commit()

    written = only(stored(repo, LINE, R))
    assert (str(written), written.datatype) == (str(expected), expected.datatype)


def test_a_language_tag_survives_an_edit():
    repo = repository((LINE, NAME, Literal("Linje", lang="nb")))

    repo.from_uri(LINE).name = "Ny linje"
    repo.commit()

    written = only(stored(repo, LINE, NAME))
    assert (str(written), written.language) == ("Ny linje", "nb")


def test_an_edit_of_a_typed_value_leaves_the_untouched_ones_alone():
    repo = repository()
    line = repo.from_uri(LINE)

    line.r = 0.07
    repo.commit()

    assert only(stored(repo, LINE, X)) == Literal("0.145", datatype=XSD.double)


# ======================================================
# Two edits, two commits
# ======================================================


@pytest.mark.parametrize("predicate", [R, X], ids=["plain", "typed"])
def test_two_edits_across_two_commits_leave_one_value(predicate):
    repo = repository()
    line = repo.from_uri(LINE)
    field = "r" if predicate == R else "x"
    first_datatype = only(stored(repo, LINE, predicate)).datatype

    setattr(line, field, 0.07)
    repo.commit()
    setattr(line, field, 0.08)
    repo.commit()

    written = only(stored(repo, LINE, predicate))
    assert (float(written), written.datatype) == (0.08, first_datatype)


def test_a_commit_brings_the_kept_terms_up_to_date():
    repo = repository()
    line = repo.from_uri(LINE)

    line.r = 0.07
    repo.commit()

    assert line._terms[R] == (Term("0.07", "literal"),)


def test_an_object_created_and_committed_knows_its_terms():
    repo = repository()

    location = repo.L.Location(name="Site")
    repo.commit()

    assert location._terms[NAME] == (Term("Site", "literal"),)
    location.name = "Renamed"
    repo.commit()
    assert only(stored(repo, location.uri, NAME)) == Literal("Renamed")


def test_a_rollback_leaves_the_kept_terms_untouched():
    repo = repository()
    line = repo.from_uri(LINE)
    before = dict(line._terms)

    line.r = 0.07
    repo.rollback()

    assert line._terms == before
    assert line.r == 0.05
    assert only(stored(repo, LINE, R)) == Literal("0.05")


def test_a_commit_that_fails_does_not_update_the_kept_terms():
    repo = repository()
    line = repo.from_uri(LINE)
    before = dict(line._terms)
    line.r = 0.07

    def fail(patterns):
        raise RuntimeError("store is down")

    repo.db.remove_triples = fail
    with pytest.raises(RuntimeError):
        repo.commit()

    assert line._terms == before


# ======================================================
# Without a stored term
# ======================================================


def test_an_object_that_was_not_read_from_the_store_falls_back_to_the_value():
    repo = repository()
    line = repo.from_uri(LINE)
    line._terms.clear()

    line.r = 0.07
    repo.commit()

    # A plain "0.05" is removed by its Python spelling.
    assert [float(term) for term in stored(repo, LINE, R)] == [0.07]


def test_an_unset_field_is_written_for_the_first_time():
    repo = repository()
    line = repo.from_uri(LINE)

    line.name = None
    repo.commit()
    assert stored(repo, LINE, NAME) == []

    line.name = "Back"
    repo.commit()
    assert only(stored(repo, LINE, NAME)) == Literal("Back")


# ======================================================
# URL: a literal on an attribute, an IRI on an association
# ======================================================


def test_a_url_edited_into_an_attribute_stays_a_literal():
    repo = repository()

    repo.from_uri(LOCATION).description = "https://example.org/other"
    repo.commit()

    written = only(stored(repo, LOCATION, DESCRIPTION))
    assert isinstance(written, Literal)
    assert str(written) == "https://example.org/other"


def test_a_url_on_a_new_object_stays_a_literal_on_an_attribute():
    repo = repository()

    location = repo.L.Location(name="Site", description="https://example.org/new")
    repo.commit()

    assert only(stored(repo, location.uri, DESCRIPTION)) == Literal(
        "https://example.org/new"
    )


def test_a_reference_edit_removes_the_old_iri_and_writes_an_iri():
    repo = repository()
    first = repo.L.Location(name="First")
    second = repo.L.Location(name="Second")
    repo.commit()
    line = repo.from_uri(LINE)
    link = f"{CIM}PowerSystemResource.Location"

    line.Location = first
    repo.commit()
    line.Location = second
    repo.commit()

    assert only(stored(repo, LINE, link)) == URIRef(second.uri)


# ======================================================
# Only the term that was meant
# ======================================================


def test_an_edit_does_not_remove_a_stored_term_that_only_equals_in_python():
    # True == 1 in Python; the stored "1" is a different value from "true".
    repo = repository((LINE, X, Literal("true")))
    repo.db.graph.add((URIRef(LINE), URIRef(X), Literal("1")))
    line = repo.from_uri(LINE)
    assert line.x == 1 and line.x is not True  # the last literal read wins
    line.x = 5
    repo.commit()

    assert Literal("true") in stored(repo, LINE, X)
    assert Literal("1") not in stored(repo, LINE, X)


def test_an_edit_after_a_rollback_removes_the_term_that_is_still_stored():
    repo = repository()
    line = repo.from_uri(LINE)

    line.r = 0.07
    repo.rollback()
    line.r = 0.09
    repo.commit()

    assert stored(repo, LINE, R) == [Literal("0.09")]
