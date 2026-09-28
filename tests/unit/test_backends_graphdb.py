"""Unit tests for the GraphDB backend.

The serialization helpers are pure and tested directly; the HTTP surface is
driven through ``requests_mock``, so no server is involved.
"""

from datetime import date

import pytest
from rdflib import BNode, Literal, URIRef

from lazycim.backends.graphdb import GraphDBBackend
from lazycim.config import MissingSettingError

REPOSITORY_URL = "http://graphdb.test/repositories/cim"
UPDATE_URL = f"{REPOSITORY_URL}/statements"


@pytest.fixture
def backend() -> GraphDBBackend:
    return GraphDBBackend(REPOSITORY_URL)


# ======================================================
# Construction
# ======================================================


def test_trailing_slash_is_stripped_from_the_repository_url():
    backend = GraphDBBackend(f"{REPOSITORY_URL}/")

    assert backend.repository_url == REPOSITORY_URL
    assert backend.update_url == UPDATE_URL


def test_credentials_configure_session_auth():
    backend = GraphDBBackend(REPOSITORY_URL, username="user", password="secret")

    assert backend.session.auth == ("user", "secret")


def test_session_is_unauthenticated_when_credentials_are_partial():
    """A username without a password must not half-configure auth."""
    assert GraphDBBackend(REPOSITORY_URL, username="user").session.auth is None
    assert GraphDBBackend(REPOSITORY_URL, password="secret").session.auth is None


def test_defaults():
    backend = GraphDBBackend(REPOSITORY_URL)

    assert backend.name == "GraphDB"
    assert backend.timeout == 60
    assert backend.session.auth is None


# ======================================================
# execute
# ======================================================


def test_execute_posts_the_query_and_returns_the_bindings(backend, requests_mock):
    payload = {
        "head": {"vars": ["s"]},
        "results": {"bindings": [{"s": {"type": "uri", "value": "http://grid/a"}}]},
    }
    matcher = requests_mock.post(REPOSITORY_URL, json=payload)

    result = backend.execute("SELECT ?s WHERE { ?s ?p ?o }")

    assert result == payload
    assert matcher.last_request.text == "query=SELECT+%3Fs+WHERE+%7B+%3Fs+%3Fp+%3Fo+%7D"
    assert matcher.last_request.headers["Accept"] == "application/sparql-results+json"


def test_execute_raises_on_an_error_response(backend, requests_mock):
    requests_mock.post(REPOSITORY_URL, status_code=500, text="boom")

    with pytest.raises(Exception, match="500"):
        backend.execute("SELECT ?s WHERE { ?s ?p ?o }")


# ======================================================
# Writes
# ======================================================


def test_add_triple_emits_insert_data(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.add_triple("http://grid/a", "http://grid/p", "value")

    body = matcher.last_request.text
    assert "INSERT+DATA" in body
    assert "%3Chttp%3A%2F%2Fgrid%2Fa%3E" in body


def test_remove_triple_emits_delete_where(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triple("http://grid/a", "http://grid/p", "value")

    body = matcher.last_request.text
    assert "DELETE" in body
    assert "WHERE" in body


def test_remove_triple_treats_none_as_a_wildcard(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triple("http://grid/a", None, None)

    body = matcher.last_request.text
    assert "%3Fp" in body  # ?p
    assert "%3Fo" in body  # ?o


def test_remove_triple_can_wildcard_the_subject(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triple(None, None, "http://grid/a")

    assert "%3Fs" in matcher.last_request.text  # ?s


def test_update_posts_an_arbitrary_sparql_update(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.update("CLEAR ALL")

    assert matcher.last_request.text == "update=CLEAR+ALL"


def test_update_raises_on_an_error_response(backend, requests_mock):
    requests_mock.post(UPDATE_URL, status_code=400, text="bad update")

    with pytest.raises(Exception, match="400"):
        backend.update("NOT SPARQL")


# ======================================================
# _to_sparql_term
# ======================================================


@pytest.mark.parametrize(
    ("value", "expected"),
    [
        (None, "UNDEF"),
        (URIRef("http://grid/a"), "<http://grid/a>"),
        ("http://grid/a", "<http://grid/a>"),
        ("https://grid/a", "<https://grid/a>"),
        ("urn:uuid:1234", "<urn:uuid:1234>"),
    ],
)
def test_to_sparql_term_renders_references(value, expected):
    assert GraphDBBackend._to_sparql_term(value) == expected


def test_to_sparql_term_renders_a_blank_node():
    assert GraphDBBackend._to_sparql_term(BNode("b0")) == "_:b0"


def test_to_sparql_term_preserves_an_explicit_literal():
    literal = Literal(42)

    assert GraphDBBackend._to_sparql_term(literal) == literal.n3()


@pytest.mark.parametrize("value", ["plain text", 42, 3.5, True])
def test_to_sparql_term_renders_plain_values_as_literals(value):
    assert GraphDBBackend._to_sparql_term(value) == Literal(value).n3()


def test_to_sparql_term_quotes_a_string_that_is_not_a_uri():
    assert GraphDBBackend._to_sparql_term("ftp://grid/a").startswith('"')


# ======================================================
# _convert_term
# ======================================================


def test_convert_term_returns_a_uriref():
    result = GraphDBBackend._convert_term({"type": "uri", "value": "http://grid/a"})

    assert result == URIRef("http://grid/a")
    assert isinstance(result, URIRef)


def test_convert_term_returns_a_bnode():
    result = GraphDBBackend._convert_term({"type": "bnode", "value": "b0"})

    assert isinstance(result, BNode)
    assert str(result) == "b0"


def test_convert_term_returns_a_plain_literal_as_text():
    assert (
        GraphDBBackend._convert_term({"type": "literal", "value": "hello"}) == "hello"
    )


def test_convert_term_maps_a_known_typed_literal():
    result = GraphDBBackend._convert_term(
        {
            "type": "typed-literal",
            "value": "2026-09-23",
            "datatype": "http://www.w3.org/2001/XMLSchema#date",
        }
    )

    assert result == date(2026, 9, 23)


def test_convert_term_passes_through_an_unknown_datatype():
    result = GraphDBBackend._convert_term(
        {"type": "typed-literal", "value": "42", "datatype": "http://grid/custom"}
    )

    assert result == "42"


def test_convert_term_passes_through_a_typed_literal_without_a_datatype():
    """rdflib maps None to None, so a missing datatype must not be looked up."""
    assert (
        GraphDBBackend._convert_term({"type": "typed-literal", "value": "42"}) == "42"
    )


def test_convert_term_maps_a_typed_literal_given_as_a_plain_string_datatype():
    """The datatype arrives from JSON as str, but rdflib keys its mapping by URIRef.

    URIRef.__eq__ rejects plain str, so without wrapping the lookup silently
    misses and every typed literal degrades to its lexical form.
    """
    result = GraphDBBackend._convert_term(
        {
            "type": "typed-literal",
            "value": "42",
            "datatype": "http://www.w3.org/2001/XMLSchema#integer",
        }
    )

    assert result == 42
    assert isinstance(result, int)


def test_convert_term_passes_through_an_unrecognised_term_type():
    assert GraphDBBackend._convert_term({"type": "mystery", "value": "x"}) == "x"


# ======================================================
# from_env
# ======================================================


def test_from_env_builds_a_backend(monkeypatch):
    monkeypatch.setenv("ARCHIVE_GRAPHDB_URL", REPOSITORY_URL)

    backend = GraphDBBackend.from_env("archive")

    assert backend.repository_url == REPOSITORY_URL
    assert backend.name == "archive"
    assert backend.timeout == 60


def test_from_env_accepts_overrides(monkeypatch):
    monkeypatch.setenv("ARCHIVE_GRAPHDB_URL", REPOSITORY_URL)

    backend = GraphDBBackend.from_env(
        "archive", username="user", password="secret", timeout=5
    )

    assert backend.session.auth == ("user", "secret")
    assert backend.timeout == 5


def test_from_env_requires_the_url(monkeypatch):
    monkeypatch.delenv("ARCHIVE_GRAPHDB_URL", raising=False)

    with pytest.raises(MissingSettingError, match="ARCHIVE_GRAPHDB_URL"):
        GraphDBBackend.from_env("archive")


def test_env_settings_are_declared():
    assert [setting.setting for setting in GraphDBBackend.env_settings] == [
        "GRAPHDB_URL"
    ]
    assert GraphDBBackend.env_settings[0].required is True


def test_show_config_lists_the_url_variable(capsys):
    GraphDBBackend.show_config("archive")

    assert "ARCHIVE_GRAPHDB_URL" in capsys.readouterr().out


# ======================================================
# Unsupported conversions
# ======================================================


def test_to_cimgraph_backend_is_not_implemented(backend):
    with pytest.raises(NotImplementedError, match="not implemented yet"):
        backend.to_CIMGraph_backend()


# ======================================================
# Batched writes
# ======================================================


def test_add_triples_is_a_single_request(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.add_triples(
        [
            ("http://grid/a", "http://grid/p", "one"),
            ("http://grid/b", "http://grid/p", "two"),
        ]
    )

    assert matcher.call_count == 1
    body = matcher.last_request.text
    assert "INSERT+DATA" in body
    assert "one" in body
    assert "two" in body


def test_add_triples_sends_nothing_when_there_is_nothing_to_add(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.add_triples([])

    assert matcher.call_count == 0


def test_add_triples_chunks_very_large_batches(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.add_triples(
        [(f"http://grid/{index}", "http://grid/p", index) for index in range(2500)]
    )

    assert matcher.call_count > 1


def test_remove_triples_groups_concrete_patterns(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples(
        [
            ("http://grid/a", "http://grid/p", "one"),
            ("http://grid/b", "http://grid/p", "two"),
        ]
    )

    assert matcher.call_count == 1
    assert "DELETE+DATA" in matcher.last_request.text


def test_remove_triples_groups_subject_wildcards(backend, requests_mock):
    """Erasing several objects is one DELETE over a VALUES block."""
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples(
        [("http://grid/a", None, None), ("http://grid/b", None, None)]
    )

    assert matcher.call_count == 1
    body = matcher.last_request.text
    assert "VALUES" in body
    assert "%3Fs" in body  # ?s


def test_remove_triples_groups_object_wildcards(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples(
        [(None, None, "http://grid/a"), (None, None, "http://grid/b")]
    )

    assert matcher.call_count == 1
    assert "VALUES" in matcher.last_request.text


def test_remove_triples_partitions_by_pattern_shape(backend, requests_mock):
    """Patterns are alternatives, so they must not be folded into one BGP.

    Concatenating them into a single basic graph pattern would make them
    conjunctive and delete nothing.
    """
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples(
        [
            ("http://grid/a", None, None),
            (None, None, "http://grid/b"),
            ("http://grid/c", "http://grid/p", "value"),
        ]
    )

    # One request per shape, not one giant conjunction and not one per pattern.
    assert matcher.call_count == 3


def test_remove_triples_falls_back_for_an_unusual_pattern(backend, requests_mock):
    """A shape with no grouped form still gets its own update."""
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples([(None, "http://grid/p", None)])

    assert matcher.call_count == 1
    assert "%3Fs" in matcher.last_request.text


def test_remove_triples_sends_nothing_when_there_is_nothing_to_remove(
    backend, requests_mock
):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples([])

    assert matcher.call_count == 0
