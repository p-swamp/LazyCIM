"""Unit tests for the GraphDB backend.

The serialization helpers are pure and tested directly; the HTTP surface is
driven through ``requests_mock``, so no server is involved.
"""

from urllib.parse import parse_qs

import pytest
from rdflib import BNode, Literal, URIRef
from rdflib.namespace import XSD

from lazycim._rdf import to_sparql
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


def test_only_slashes_are_stripped_from_the_repository_url():
    backend = GraphDBBackend("http://graphdb.test/repositories/BOX/")

    assert backend.repository_url == "http://graphdb.test/repositories/BOX"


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


def test_every_request_carries_the_timeout(requests_mock):
    backend = GraphDBBackend(REPOSITORY_URL, timeout=7)
    query = requests_mock.post(REPOSITORY_URL, json={})
    update = requests_mock.post(UPDATE_URL)

    backend.execute("ASK {}")
    backend.update("CLEAR ALL")

    assert query.last_request.timeout == 7
    assert update.last_request.timeout == 7


def test_execute_raises_on_an_error_response(backend, requests_mock):
    requests_mock.post(REPOSITORY_URL, status_code=500, text="boom")

    with pytest.raises(Exception, match="500"):
        backend.execute("SELECT ?s WHERE { ?s ?p ?o }")


# ======================================================
# Writes
# ======================================================


def sent_updates(matcher) -> list[str]:
    """Every SPARQL update sent, decoded, with its whitespace collapsed."""
    return [
        " ".join(parse_qs(request.text)["update"][0].split())
        for request in matcher.request_history
    ]


def test_add_triple_emits_insert_data(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.add_triple("http://grid/a", "http://grid/p", "value")

    assert sent_updates(matcher) == [
        'INSERT DATA { <http://grid/a> <http://grid/p> "value" . }'
    ]


def test_remove_triple_emits_delete_where(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triple("http://grid/a", "http://grid/p", "value")

    assert sent_updates(matcher) == [
        (
            'DELETE { <http://grid/a> <http://grid/p> "value" . } '
            'WHERE { <http://grid/a> <http://grid/p> "value" . }'
        )
    ]


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        (("http://grid/a", None, None), "<http://grid/a> ?p ?o"),
        ((None, "http://grid/p", None), "?s <http://grid/p> ?o"),
        ((None, None, "http://grid/a"), "?s ?p <http://grid/a>"),
        (
            ("http://grid/a", "http://grid/p", None),
            "<http://grid/a> <http://grid/p> ?o",
        ),
    ],
)
def test_remove_triple_treats_none_as_a_wildcard(
    backend, requests_mock, pattern, expected
):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triple(*pattern)

    assert sent_updates(matcher) == [
        f"DELETE {{ {expected} . }} WHERE {{ {expected} . }}"
    ]


@pytest.mark.parametrize("pattern", [("", None, None), (None, "", None)])
def test_remove_triple_treats_only_none_as_a_wildcard(backend, requests_mock, pattern):
    """An empty string is a (bad) term, not "anything": it must never wipe."""
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triple(*pattern)

    (update,) = sent_updates(matcher)
    assert not update.startswith("DELETE { ?s ?p ?o")
    assert '""' in update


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
    with pytest.raises(
        NotImplementedError,
        match=r"^Conversion to CIMGraph backend is not implemented yet\.$",
    ):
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

    assert sent_updates(matcher) == [
        (
            'INSERT DATA { <http://grid/a> <http://grid/p> "one" . '
            '<http://grid/b> <http://grid/p> "two" . }'
        )
    ]


def test_add_triples_sends_nothing_when_there_is_nothing_to_add(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.add_triples([])

    assert matcher.call_count == 0


def test_add_triples_chunks_very_large_batches(backend, requests_mock):
    """A thousand triples per request, and none of them lost at the seam."""
    matcher = requests_mock.post(UPDATE_URL)

    backend.add_triples(
        [(f"http://grid/{index}", "http://grid/p", index) for index in range(1001)]
    )

    first, second = sent_updates(matcher)
    assert first.startswith(
        'INSERT DATA { <http://grid/0> <http://grid/p> "0"^^<http://www.w3.org/2001/XMLSchema#integer> . '
    )
    assert first.endswith(
        '<http://grid/999> <http://grid/p> "999"^^<http://www.w3.org/2001/XMLSchema#integer> . }'
    )
    assert first.count(" . ") == 1000
    assert (
        second
        == 'INSERT DATA { <http://grid/1000> <http://grid/p> "1000"^^<http://www.w3.org/2001/XMLSchema#integer> . }'
    )


def test_remove_triples_groups_concrete_patterns(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples(
        [
            ("http://grid/a", "http://grid/p", "one"),
            ("http://grid/b", "http://grid/p", "two"),
        ]
    )

    assert sent_updates(matcher) == [
        (
            'DELETE DATA { <http://grid/a> <http://grid/p> "one" . '
            '<http://grid/b> <http://grid/p> "two" . }'
        )
    ]


@pytest.mark.parametrize(
    ("patterns", "variable"),
    [
        ([("http://grid/a", None, None), ("http://grid/b", None, None)], "?s"),
        ([(None, None, "http://grid/a"), (None, None, "http://grid/b")], "?o"),
    ],
    ids=["subjects", "objects"],
)
def test_remove_triples_groups_wildcards_by_position(
    backend, requests_mock, patterns, variable
):
    """Erasing several objects is one DELETE over a VALUES block."""
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples(patterns)

    assert sent_updates(matcher) == [
        (
            f"DELETE {{ ?s ?p ?o }} WHERE {{ VALUES {variable} "
            "{ <http://grid/a> <http://grid/b> } ?s ?p ?o . }"
        )
    ]


def test_remove_triples_chunks_very_large_batches(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples(
        [(f"http://grid/{index}", "http://grid/p", index) for index in range(1001)]
        + [(f"http://grid/{index}", None, None) for index in range(1001)]
    )

    updates = sent_updates(matcher)
    assert len(updates) == 4
    assert (
        updates[1]
        == 'DELETE DATA { <http://grid/1000> <http://grid/p> "1000"^^<http://www.w3.org/2001/XMLSchema#integer> . }'
    )
    assert updates[2].count("<http://grid/") == 1000
    assert updates[3] == (
        "DELETE { ?s ?p ?o } WHERE { VALUES ?s { <http://grid/1000> } ?s ?p ?o . }"
    )


def test_remove_triples_partitions_by_pattern_shape(backend, requests_mock):
    """Patterns are alternatives, so they must not be folded into one BGP.

    Concatenating them into a single basic graph pattern would make them
    conjunctive and delete nothing.
    """
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples(
        [
            (None, "http://grid/p", None),
            ("http://grid/a", None, None),
            (None, None, "http://grid/b"),
            ("http://grid/c", "http://grid/p", "value"),
        ]
    )

    # One request per shape: concrete, by subject, by object, then the rest.
    assert sent_updates(matcher) == [
        'DELETE DATA { <http://grid/c> <http://grid/p> "value" . }',
        "DELETE { ?s ?p ?o } WHERE { VALUES ?s { <http://grid/a> } ?s ?p ?o . }",
        "DELETE { ?s ?p ?o } WHERE { VALUES ?o { <http://grid/b> } ?s ?p ?o . }",
        "DELETE { ?s <http://grid/p> ?o . } WHERE { ?s <http://grid/p> ?o . }",
    ]


@pytest.mark.parametrize(
    ("pattern", "expected"),
    [
        (
            ("http://grid/a", "http://grid/p", None),
            "<http://grid/a> <http://grid/p> ?o",
        ),
        (("http://grid/a", None, "value"), '<http://grid/a> ?p "value"'),
        ((None, "http://grid/p", "value"), '?s <http://grid/p> "value"'),
    ],
)
def test_remove_triples_keeps_a_partly_bound_pattern_as_it_is(
    backend, requests_mock, pattern, expected
):
    """Only a lone subject or object is grouped; any other bound term narrows."""
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples([pattern])

    assert sent_updates(matcher) == [
        f"DELETE {{ {expected} . }} WHERE {{ {expected} . }}"
    ]


@pytest.mark.parametrize(
    "pattern",
    [
        ("http://grid/a", "http://grid/p", "value"),
        ("http://grid/a", None, None),
        (None, None, "http://grid/a"),
        (None, "http://grid/p", None),
        ("http://grid/a", "http://grid/p", None),
        (None, "http://grid/p", "value"),
        ("http://grid/a", None, "value"),
    ],
)
def test_no_pattern_with_a_bound_term_deletes_the_whole_store(
    backend, requests_mock, pattern
):
    """A bound term that went missing from the update would match every triple."""
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples([pattern])

    for update in sent_updates(matcher):
        assert "UNDEF" not in update
        if "?s ?p ?o" in update:
            assert "VALUES" in update


def test_remove_triples_sends_nothing_when_there_is_nothing_to_remove(
    backend, requests_mock
):
    matcher = requests_mock.post(UPDATE_URL)

    backend.remove_triples([])

    assert matcher.call_count == 0


@pytest.mark.parametrize(
    "value",
    [
        None,
        "http://grid/a",
        "plain text",
        "https://example.org/a-url-in-a-description",
        42,
        True,
        URIRef("http://grid/a"),
        BNode("b0"),
        Literal("0.050", datatype=XSD.double, normalize=False),
        Literal("hei", lang="nb"),
    ],
)
def test_to_sparql_term_is_the_shared_rendering(value):
    assert GraphDBBackend._to_sparql_term(value) == to_sparql(value)


# ======================================================
# One request per change set
# ======================================================


def test_apply_sends_every_run_in_one_request_in_order(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.apply(
        [
            ("remove", [("http://grid/a", "http://grid/p", "old")]),
            ("add", [("http://grid/a", "http://grid/p", "new")]),
        ]
    )

    assert sent_updates(matcher) == [
        (
            'DELETE DATA { <http://grid/a> <http://grid/p> "old" . } ; '
            'INSERT DATA { <http://grid/a> <http://grid/p> "new" . }'
        )
    ]


def test_apply_keeps_wildcard_removals_in_the_same_request(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.apply(
        [
            ("add", [("http://grid/b", "http://grid/p", "kept")]),
            ("remove", [("http://grid/a", None, None), (None, None, "http://grid/a")]),
        ]
    )

    assert sent_updates(matcher) == [
        (
            'INSERT DATA { <http://grid/b> <http://grid/p> "kept" . } ; '
            "DELETE { ?s ?p ?o } WHERE { VALUES ?s { <http://grid/a> } ?s ?p ?o . } ; "
            "DELETE { ?s ?p ?o } WHERE { VALUES ?o { <http://grid/a> } ?s ?p ?o . }"
        )
    ]


def test_apply_is_one_request_however_large(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.apply(
        [("add", [(f"http://grid/{i}", "http://grid/p", i) for i in range(2500)])]
    )

    assert matcher.call_count == 1
    assert sent_updates(matcher)[0].count(" . ") == 2500


def test_apply_sends_nothing_when_there_is_nothing_to_change(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.apply([("add", []), ("remove", [])])

    assert matcher.call_count == 0


def test_apply_writes_each_quad_in_its_named_graph(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.apply(
        [
            ("remove", [("http://grid/a", "http://grid/p", "old", "urn:g:ssh")]),
            (
                "add",
                [
                    ("http://grid/a", "http://grid/p", "new", "urn:g:ssh"),
                    ("http://grid/a", "http://grid/q", "x", "urn:g:eq"),
                ],
            ),
        ]
    )

    assert sent_updates(matcher) == [
        (
            'DELETE DATA { GRAPH <urn:g:ssh> { <http://grid/a> <http://grid/p> "old" . } } ; '
            'INSERT DATA { GRAPH <urn:g:eq> { <http://grid/a> <http://grid/q> "x" . } '
            'GRAPH <urn:g:ssh> { <http://grid/a> <http://grid/p> "new" . } }'
        )
    ]


def test_apply_deletes_a_resource_from_every_graph_it_names(backend, requests_mock):
    matcher = requests_mock.post(UPDATE_URL)

    backend.apply(
        [("remove", [("http://grid/a", None, None, ("urn:g:eq", "urn:g:ssh"))])]
    )

    assert sent_updates(matcher) == [
        (
            "DELETE { GRAPH ?g { <http://grid/a> ?p ?o . } } WHERE { "
            "VALUES ?g { <urn:g:eq> <urn:g:ssh> } GRAPH ?g { <http://grid/a> ?p ?o . } }"
        )
    ]
