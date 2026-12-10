"""Unit tests for the Fuseki backend: its HTTP surface through requests_mock."""

from urllib.parse import parse_qs

import pytest

import lazycim
from lazycim.backends.fuseki import FusekiBackend
from lazycim.config import MissingSettingError

DATASET_URL = "http://fuseki.test/lazycim"


def sent_updates(matcher) -> list[str]:
    return [
        " ".join(parse_qs(request.text)["update"][0].split())
        for request in matcher.request_history
    ]


def test_queries_and_updates_go_to_the_dataset_endpoints():
    backend = FusekiBackend(f"{DATASET_URL}/")

    assert backend.dataset_url == DATASET_URL
    assert backend.query_url == f"{DATASET_URL}/query"
    assert backend.update_url == f"{DATASET_URL}/update"


def test_defaults():
    backend = FusekiBackend(DATASET_URL)

    assert backend.name == "Fuseki"
    assert backend.timeout == 60
    assert backend.session.auth is None
    assert backend.namespaces() == {}


def test_credentials_configure_session_auth():
    backend = FusekiBackend(DATASET_URL, username="admin", password="pw")

    assert backend.session.auth == ("admin", "pw")


def test_execute_posts_to_the_query_endpoint(requests_mock):
    payload = {"head": {"vars": []}, "boolean": True}
    matcher = requests_mock.post(f"{DATASET_URL}/query", json=payload)

    assert FusekiBackend(DATASET_URL).execute("ASK {}") == payload
    assert matcher.last_request.headers["Accept"] == "application/sparql-results+json"


def test_apply_with_quads_is_one_update_request(requests_mock):
    matcher = requests_mock.post(f"{DATASET_URL}/update")

    FusekiBackend(DATASET_URL).apply(
        [
            ("remove", [("http://grid/a", "http://grid/p", "old", "urn:g:ssh")]),
            ("add", [("http://grid/a", "http://grid/p", "new", "urn:g:ssh")]),
        ]
    )

    assert sent_updates(matcher) == [
        (
            'DELETE DATA { GRAPH <urn:g:ssh> { <http://grid/a> <http://grid/p> "old" . } } ; '
            'INSERT DATA { GRAPH <urn:g:ssh> { <http://grid/a> <http://grid/p> "new" . } }'
        )
    ]


def test_update_raises_on_an_error_response(requests_mock):
    requests_mock.post(f"{DATASET_URL}/update", status_code=400, text="Parse error")

    with pytest.raises(Exception, match="400"):
        FusekiBackend(DATASET_URL).update("NOT SPARQL")


def test_from_env_reads_the_url_under_the_client_name(monkeypatch):
    monkeypatch.setenv("PSWAMP_FUSEKI_URL", DATASET_URL)

    backend = FusekiBackend.from_env("pswamp", username="u", password="p", timeout=5)

    assert backend.dataset_url == DATASET_URL
    assert backend.name == "pswamp"
    assert backend.session.auth == ("u", "p")
    assert backend.timeout == 5


def test_from_env_with_the_client_name_fuseki_reads_fuseki_fuseki_url(monkeypatch):
    monkeypatch.setenv("FUSEKI_FUSEKI_URL", DATASET_URL)

    assert FusekiBackend.from_env("fuseki").dataset_url == DATASET_URL


def test_from_env_requires_the_url(monkeypatch):
    monkeypatch.delenv("PSWAMP_FUSEKI_URL", raising=False)

    with pytest.raises(MissingSettingError, match="PSWAMP_FUSEKI_URL"):
        FusekiBackend.from_env("pswamp")


def test_env_settings_are_declared():
    assert [s.setting for s in FusekiBackend.env_settings] == ["FUSEKI_URL"]
    assert FusekiBackend.env_settings[0].required is True


def test_the_backend_is_exported_lazily():
    assert lazycim.FusekiBackend is FusekiBackend
    assert "FusekiBackend" in lazycim.__all__
