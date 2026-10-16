"""Unit tests for the Oxigraph server backend.

The HTTP surface is driven through ``requests_mock``, so no server is involved;
``tests/integration/test_oxigraph.py`` runs the same flows against a real one.
"""

from urllib.parse import parse_qs

import pytest

from lazycim.backends.oxigraph_server import OxigraphServerBackend
from lazycim.config import MissingSettingError

from ..fixtures.cgmes_mini import INSTANCE_FILES, VOCABULARY_FILES

BASE = "http://oxigraph.test:7878"
QUERY_URL = f"{BASE}/query"
UPDATE_URL = f"{BASE}/update"
STORE_URL = f"{BASE}/store"

EMPTY_RESULT = {"head": {"vars": []}, "results": {"bindings": []}}

CIM_PROFILES = "http://iec.ch/TC57/ns/CIM"
SCHEMA_KEYWORDS = {
    "head": {"vars": ["profile", "keyword"]},
    "results": {
        "bindings": [
            {
                "profile": {"type": "uri", "value": f"{CIM_PROFILES}/{name}/3.0"},
                "keyword": {"type": "literal", "value": keyword},
            }
            for name, keyword in (
                ("CoreEquipment-EU", "EQ"),
                ("SteadyStateHypothesis-EU", "SSH"),
                ("Topology-EU", "TP"),
            )
        ]
    },
}


@pytest.fixture
def backend() -> OxigraphServerBackend:
    return OxigraphServerBackend(BASE)


def test_endpoints_hang_off_the_base_url():
    backend = OxigraphServerBackend(f"{BASE}/")

    assert backend.query_url == QUERY_URL
    assert backend.update_url == UPDATE_URL
    assert backend.store_url == STORE_URL


def test_basic_authentication_needs_both_halves():
    assert OxigraphServerBackend(BASE, username="u", password="p").session.auth == (
        "u",
        "p",
    )
    assert OxigraphServerBackend(BASE, username="u").session.auth is None


def test_a_query_is_posted_to_the_query_endpoint(backend, requests_mock):
    requests_mock.post(QUERY_URL, json=EMPTY_RESULT)

    assert backend.execute("ASK {}") == EMPTY_RESULT

    request = requests_mock.last_request
    assert parse_qs(request.text) == {"query": ["ASK {}"]}
    assert request.headers["Accept"] == "application/sparql-results+json"


def test_a_commit_is_one_request_to_the_update_endpoint(backend, requests_mock):
    requests_mock.post(UPDATE_URL)

    backend.apply(
        [
            ("add", [("urn:a", "urn:p", "x", "urn:g")]),
            ("remove", [("urn:b", "urn:p", "y", "urn:g")]),
        ]
    )

    assert requests_mock.call_count == 1
    update = parse_qs(requests_mock.last_request.text)["update"][0]
    assert "INSERT DATA" in update
    assert "DELETE DATA" in update
    assert "GRAPH <urn:g>" in update


def test_an_http_error_is_raised(backend, requests_mock):
    requests_mock.post(UPDATE_URL, status_code=400)

    with pytest.raises(Exception, match="400"):
        backend.update("nonsense")


def test_the_store_binds_no_prefixes_that_lazycim_can_read(backend):
    assert backend.namespaces() == {}


CIM_XML = b"""<?xml version="1.0"?>
<rdf:RDF xmlns:rdf="http://www.w3.org/1999/02/22-rdf-syntax-ns#"
         xmlns:cim="http://iec.ch/TC57/CIM100#">
  <cim:Breaker rdf:ID="_b1"><cim:IdentifiedObject.name>B1</cim:IdentifiedObject.name></cim:Breaker>
</rdf:RDF>
"""


def test_a_file_is_loaded_into_the_graph_it_is_given(backend, tmp_path, requests_mock):
    requests_mock.post(STORE_URL)
    path = tmp_path / "eq.xml"
    path.write_bytes(CIM_XML)

    backend.load_file(path, graph="cgmes:model:EQ")

    request = requests_mock.last_request
    assert request.qs == {"graph": ["cgmes:model:eq"]}
    assert request.headers["Content-Type"] == "application/n-triples"
    # Fragments resolve against urn:cim, as every other backend loads them.
    assert b"<urn:cim#_b1>" in request.body


def test_a_file_can_be_loaded_into_the_default_graph(backend, tmp_path, requests_mock):
    requests_mock.post(STORE_URL)
    path = tmp_path / "eq.xml"
    path.write_bytes(CIM_XML)

    backend.load_file(path)

    assert requests_mock.last_request.qs == {"default": [""]}


def test_load_profiles_sends_one_request_per_profile(backend, tmp_path, requests_mock):
    requests_mock.post(STORE_URL)
    eq = tmp_path / "eq.xml"
    ssh = tmp_path / "ssh.xml"
    eq.write_bytes(CIM_XML)
    ssh.write_bytes(CIM_XML)

    backend.load_profiles({"EQ": eq, "SSH": ssh})

    graphs = [request.qs["graph"] for request in requests_mock.request_history]
    assert graphs == [["cgmes:model:eq"], ["cgmes:model:ssh"]]


def test_a_vocabulary_is_loaded_into_the_graph_of_its_keyword(backend, requests_mock):
    requests_mock.post(STORE_URL)

    backend.load_vocabularies(VOCABULARY_FILES[:1])

    [graph] = requests_mock.last_request.qs["graph"]
    assert graph.startswith("cgmes:schema:")


def test_load_cgmes_posts_each_file_to_the_graph_of_its_profile(backend, requests_mock):
    requests_mock.post(STORE_URL)
    requests_mock.post(QUERY_URL, json=SCHEMA_KEYWORDS)

    placed = backend.load_cgmes(INSTANCE_FILES)

    graphs = [
        r.qs["graph"]
        for r in requests_mock.request_history
        if r.url.startswith(STORE_URL)
    ]
    assert graphs == [["cgmes:model:eq"], ["cgmes:model:ssh"], ["cgmes:model:tp"]]
    assert list(placed) == ["EQ", "SSH", "TP"]


def test_from_env_reads_the_url(monkeypatch):
    monkeypatch.setenv("CENTRAL_OXIGRAPH_URL", BASE)

    backend = OxigraphServerBackend.from_env("central", timeout=5)

    assert backend.query_url == QUERY_URL
    assert backend.name == "central"
    assert backend.timeout == 5


def test_from_env_requires_the_url(monkeypatch):
    monkeypatch.delenv("CENTRAL_OXIGRAPH_URL", raising=False)

    with pytest.raises(MissingSettingError, match="CENTRAL_OXIGRAPH_URL"):
        OxigraphServerBackend.from_env("central")
