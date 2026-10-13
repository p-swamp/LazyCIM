"""Aliases named by the user: for a store that binds no prefixes, such as a SPARQL server.

``namespace_aliases={data IRI: ontology IRI}`` says outright which namespace
the data states under which IRI. Nothing is probed and nothing is warned:
the user said it.
"""

import warnings

import pytest

from lazycim import CIMRepository, F, L

from ..conftest import RecordingRDFStore
from ..fixtures.namespaces import CIM, EU, EU_DATA, LINE_2, multi_namespace_graph


def mapped(**options):
    store = RecordingRDFStore(multi_namespace_graph())
    options.setdefault("namespace_aliases", {EU_DATA: EU})
    return CIMRepository(store, default_namespace=CIM, **options), store


def test_a_named_alias_is_used_without_a_probe_or_a_warning():
    repo, _ = mapped()

    with warnings.catch_warnings():
        warnings.simplefilter("error")
        [alias] = repo.namespaces.aliases

    assert (alias.data_uri, alias.canonical_uri) == (EU_DATA, EU)
    assert alias.applied is True
    assert "catalog" not in repo.stats.by_kind


def test_a_named_alias_makes_a_filter_find_what_the_data_states_under_it():
    repo, _ = mapped()

    found = repo.query(L.ACLineSegments).where(F.shortName == "L2").all()

    assert [line.uri for line in found] == [LINE_2]


def test_a_named_alias_may_be_written_without_its_separator():
    repo, _ = mapped(namespace_aliases={EU_DATA.rstrip("#"): EU.rstrip("#")})

    [alias] = repo.namespaces.aliases

    assert (alias.data_uri, alias.canonical_uri) == (EU_DATA, EU)


def test_naming_aliases_looks_for_no_other():
    repo, _ = mapped(namespace_aliases={"http://data.example/x#": EU})

    [alias] = repo.namespaces.aliases

    assert alias.data_uri == "http://data.example/x#"


@pytest.mark.parametrize(
    "aliases",
    [
        {EU_DATA: ""},
        {"": EU},
        {EU_DATA: 3},
        {EU: EU},
    ],
    ids=["empty-target", "empty-source", "not-a-string", "itself"],
)
def test_a_malformed_alias_is_a_value_error(aliases):
    with pytest.raises(ValueError, match="namespace_aliases"):
        mapped(namespace_aliases=aliases)


def test_suggest_is_gone_and_the_error_names_what_is_left():
    with pytest.raises(ValueError, match="'apply', 'off'"):
        mapped(namespace_aliases="suggest")
