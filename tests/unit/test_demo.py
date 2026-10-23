"""Unit tests for the demo models.

The Nordic44 corpus is faked here with a tiny CIM/XML file, so these run
offline and in milliseconds. That the real corpus still loads is the
integration tier's job.
"""

import pytest
from rdflib import Graph, URIRef

from lazycim import CIMRepository, F, L, demo
from lazycim._corpora import CorpusUnavailable
from lazycim.backends.memory import InMemoryGraphBackend

CIM = "http://iec.ch/TC57/CIM100#"
RDF_NS = "http://www.w3.org/1999/02/22-rdf-syntax-ns#"


@pytest.fixture(autouse=True)
def _forget_memoised_graphs():
    """The parsed graph is cached per process; keep that out of other tests."""
    demo.nordic44_graph.cache_clear()
    demo.microgrid_graph.cache_clear()
    demo.svedala_graph.cache_clear()
    yield
    demo.nordic44_graph.cache_clear()
    demo.microgrid_graph.cache_clear()
    demo.svedala_graph.cache_clear()


@pytest.fixture
def fake_corpus(monkeypatch, tmp_path):
    """Stand in for the downloaded Nordic44 and CGMES files."""
    instances = tmp_path / "Nordic44-HV_EQ.xml"
    instances.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="{CIM}">
    <cim:ACLineSegment rdf:ID="_line1">
        <cim:IdentifiedObject.mRID>LINE-1</cim:IdentifiedObject.mRID>
        <cim:IdentifiedObject.name>HJALTA-LINE</cim:IdentifiedObject.name>
    </cim:ACLineSegment>
</rdf:RDF>
""",
        encoding="utf-8",
    )

    ontology = tmp_path / "Equipment-AP.rdf"
    ontology.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}"
         xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#"
         xmlns:cim="{CIM}">
    <rdf:Description rdf:about="{CIM}ACLineSegment">
        <rdfs:subClassOf rdf:resource="{CIM}IdentifiedObject"/>
    </rdf:Description>
    <rdf:Description rdf:about="{CIM}IdentifiedObject.name">
        <rdfs:domain rdf:resource="{CIM}IdentifiedObject"/>
        <rdfs:range rdf:resource="http://www.w3.org/2001/XMLSchema#string"/>
    </rdf:Description>
</rdf:RDF>
""",
        encoding="utf-8",
    )

    monkeypatch.setattr(demo._corpora, "nordic44_files", lambda *a, **k: [instances])
    monkeypatch.setattr(demo._corpora, "microgrid_files", lambda *a, **k: [instances])
    monkeypatch.setattr(demo._corpora, "cgmes_rdfs_files", lambda *a, **k: [ontology])
    monkeypatch.setattr(
        demo._corpora,
        "natural_earth_countries",
        lambda *a, **k: tmp_path / "ne.geojson",
    )
    return instances, ontology


# ======================================================
# The toy model
# ======================================================


def test_the_toy_model_needs_no_network():
    """The first quickstart snippet has to work on a plane."""
    repo = demo.load_toy()

    assert isinstance(repo, CIMRepository)
    assert repo.query(L.ACLineSegments).count() > 0


def test_the_toy_model_supports_filtering_and_traversal():
    repo = demo.load_toy()

    line = repo.query(L.ACLineSegments).first()

    assert line.name
    assert len(line.Terminals) == 2
    assert line.Terminals[0].ConnectivityNode is not None


def test_the_toy_model_supports_dataframes():
    repo = demo.load_toy()

    frame = repo.query(L.ACLineSegments).to_dataframe(name=F.name, mrid=F.mRID)

    assert list(frame.columns) == ["name", "mrid"]
    assert len(frame) == repo.query(L.ACLineSegments).count()


def test_the_toy_model_supports_writing():
    repo = demo.load_toy()
    line = repo.query(L.ACLineSegments).first()

    line.name = "RENAMED"
    repo.commit()

    assert repo.query(L.ACLineSegments).where(F.name == "RENAMED").exists()


def test_each_toy_repository_is_independent():
    """One example editing the model must not change the next one."""
    first = demo.load_toy()
    first.query(L.ACLineSegments).first().name = "RENAMED"
    first.commit()

    second = demo.load_toy()

    assert not second.query(L.ACLineSegments).where(F.name == "RENAMED").exists()


# ======================================================
# The Nordic44 model
# ======================================================


def test_loading_nordic44_returns_a_wired_repository(fake_corpus):
    repo = demo.load_nordic44()

    assert isinstance(repo, CIMRepository)
    assert isinstance(repo.db, InMemoryGraphBackend)
    assert repo.default_namespace == demo.CIM100


def test_the_ontology_is_merged_into_the_same_graph(fake_corpus):
    """LazyCIM resolves schema from RDFS in the graph it queries."""
    repo = demo.load_nordic44()

    subclass_of = URIRef("http://www.w3.org/2000/01/rdf-schema#subClassOf")
    assert (URIRef(f"{CIM}ACLineSegment"), subclass_of, None) in repo.db.graph


def test_the_ontology_can_be_left_out(fake_corpus):
    repo = demo.load_nordic44(ontology=False)

    subclass_of = URIRef("http://www.w3.org/2000/01/rdf-schema#subClassOf")
    assert (None, subclass_of, None) not in repo.db.graph


def test_the_model_is_queryable(fake_corpus):
    repo = demo.load_nordic44()

    assert repo.query(L.ACLineSegments).where(F.name.contains("HJALTA")).count() == 1


def test_a_fresh_repository_does_not_share_edits(fake_corpus):
    first = demo.load_nordic44()
    first.query(L.ACLineSegments).first().name = "RENAMED"
    first.commit()

    second = demo.load_nordic44()

    assert not second.query(L.ACLineSegments).where(F.name == "RENAMED").exists()


def test_the_parse_is_reused_across_calls(fake_corpus):
    """Parsing the real corpus takes seconds, so it must happen once."""
    demo.load_nordic44()
    hits = demo.nordic44_graph.cache_info().hits

    demo.load_nordic44()

    assert demo.nordic44_graph.cache_info().hits == hits + 1


def test_repository_arguments_are_passed_through(fake_corpus):
    repo = demo.load_nordic44(batch_size=7)

    assert repo.batch_size == 7


def test_the_backend_is_reachable_for_export(fake_corpus):
    backend = demo.nordic44_backend()

    assert isinstance(backend, InMemoryGraphBackend)
    assert "HJALTA-LINE" in backend.serialize(format="turtle")


def test_a_shared_graph_can_be_requested(fake_corpus):
    """fresh=False hands back the memoised graph, for read-only speed."""
    assert demo.nordic44_backend(fresh=False).graph is demo.nordic44_graph()


def test_the_default_and_explicit_argument_share_one_parse(fake_corpus):
    """lru_cache keys on the call shape, so nordic44_graph() and (True) would
    otherwise parse the corpus twice and hand out two different graphs."""
    assert demo.nordic44_graph() is demo.nordic44_graph(True)
    assert demo.nordic44_graph() is demo.nordic44_graph(ontology=True)


def test_the_memoised_graph_is_not_handed_out_by_default(fake_corpus):
    assert demo.nordic44_backend().graph is not demo.nordic44_graph()


# ======================================================
# Provenance and failure
# ======================================================


def test_describe_states_the_licences(fake_corpus):
    text = demo.describe()

    assert "CC BY-NC-SA" in text
    assert "Statnett" in text
    assert "Apache-2.0" in text


def test_describe_names_the_cache_location(fake_corpus):
    assert str(demo.cache_dir()) in demo.describe()


def test_describe_pins_the_revisions(fake_corpus):
    text = demo.describe()

    assert demo._corpora.NORDIC44_REF[:12] in text
    assert demo._corpora.CGMES_REF[:12] in text


def test_an_unavailable_corpus_says_how_to_pre_warm(monkeypatch):
    def unavailable(*args, **kwargs):
        raise CorpusUnavailable("no network")

    monkeypatch.setattr(demo._corpora, "nordic44_files", unavailable)

    with pytest.raises(CorpusUnavailable, match=r"python -m lazycim.demo"):
        demo.load_nordic44()


def test_the_demo_uses_the_profile_set_that_includes_operation(monkeypatch):
    """Measurement classes need the Operation profile to have a schema."""
    requested = {}

    def record(cache_dir=None, files=None):
        requested["files"] = files
        return []

    monkeypatch.setattr(demo._corpora, "cgmes_rdfs_files", record)

    demo.cgmes_profile_files()

    assert requested["files"] == demo._corpora.CGMES_DEMO_FILES


def test_the_toy_graph_is_a_plain_graph():
    assert isinstance(demo.toy_graph(), Graph)


def test_the_module_doctests_are_accurate():
    """The demo docstrings are the first code a new user copies; run them."""
    import doctest

    runner = doctest.DocTestRunner(verbose=False)
    for test in doctest.DocTestFinder(exclude_empty=True).find(demo, name="demo"):
        runner.run(test)

    assert runner.tries > 0
    assert runner.failures == 0


def test_the_prewarm_entry_point_fetches_and_reports(fake_corpus, capsys):
    """`python -m lazycim.demo` is what CI and offline users run first."""
    demo._main()

    printed = capsys.readouterr().out
    assert "LazyCIM demo data" in printed
    assert "CC BY-NC-SA" in printed


# ======================================================
# MicroGrid
# ======================================================


def test_loading_microgrid_returns_a_wired_repository(fake_corpus):
    repo = demo.load_microgrid()

    assert isinstance(repo, CIMRepository)
    assert repo.default_namespace == CIM
    assert repo.query(L.ACLineSegments).count() == 1


def test_the_microgrid_ontology_can_be_left_out(fake_corpus):
    graph = demo.microgrid_graph(ontology=False)

    assert (URIRef(f"{CIM}IdentifiedObject.name"), None, None) not in graph


def test_a_fresh_microgrid_repository_does_not_share_edits(fake_corpus):
    first = demo.load_microgrid()
    first.query(L.ACLineSegments).first().name = "EDITED"
    first.commit()

    second = demo.load_microgrid()

    assert second.query(L.ACLineSegments).where(F.name == "EDITED").count() == 0


def test_the_microgrid_parse_is_reused_across_calls(fake_corpus):
    demo.load_microgrid()
    demo.load_microgrid()

    assert demo.microgrid_graph.cache_info().misses == 1


def test_an_unavailable_microgrid_says_how_to_pre_warm(monkeypatch):
    def unavailable(*args, **kwargs):
        raise CorpusUnavailable("no network")

    monkeypatch.setattr(demo._corpora, "microgrid_files", unavailable)

    with pytest.raises(CorpusUnavailable, match=r"python -m lazycim.demo"):
        demo.microgrid_files()


def test_describe_states_the_entsoe_terms(fake_corpus):
    text = demo.describe()

    assert "MicroGrid" in text
    assert "ENTSO-E" in text
    assert demo._corpora.MICROGRID_REF[:12] in text


def test_the_prewarm_entry_point_fetches_microgrid_too(
    monkeypatch, fake_corpus, capsys
):
    fetched = []
    monkeypatch.setattr(
        demo._corpora, "microgrid_files", lambda *a, **k: fetched.append(True) or []
    )

    demo._main()

    assert fetched == [True]
    assert "MicroGrid" in capsys.readouterr().out


# ======================================================
# Svedala
# ======================================================

NC = "https://cim4.eu/ns/nc#"


@pytest.fixture
def fake_svedala(monkeypatch, fake_corpus, tmp_path):
    """Stand in for Svedala: the fake grid plus one Network Code dataset."""
    grid, _ontology = fake_corpus
    network_code = tmp_path / "Svedala_CO.xml"
    network_code.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:cim="https://cim.ucaiug.io/ns#" xmlns:nc="{NC}">
    <nc:OrdinaryContingency rdf:ID="_contingency1">
        <cim:IdentifiedObject.name>LOSS-OF-LINE</cim:IdentifiedObject.name>
    </nc:OrdinaryContingency>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    vocabulary = tmp_path / "Contingency-AP-Voc-RDFS2020.rdf"
    vocabulary.write_text(
        f"""<?xml version="1.0" encoding="UTF-8"?>
<rdf:RDF xmlns:rdf="{RDF_NS}" xmlns:rdfs="http://www.w3.org/2000/01/rdf-schema#">
    <rdf:Description rdf:about="{NC}OrdinaryContingency">
        <rdfs:subClassOf rdf:resource="{NC}Contingency"/>
    </rdf:Description>
</rdf:RDF>
""",
        encoding="utf-8",
    )
    monkeypatch.setattr(
        demo._corpora, "svedala_files", lambda *a, **k: [grid, network_code]
    )
    monkeypatch.setattr(demo._corpora, "ncp_rdfs_files", lambda *a, **k: [vocabulary])
    monkeypatch.setattr(demo._corpora, "profile_descriptor_files", lambda *a, **k: [])
    return grid, network_code, vocabulary


def test_loading_svedala_returns_a_wired_repository(fake_svedala):
    repo = demo.load_svedala()

    assert isinstance(repo, CIMRepository)
    assert repo.default_namespace == CIM
    assert repo.query(L.ACLineSegments).count() == 1


def test_svedala_network_codes_are_queried_in_their_namespace(fake_svedala):
    repo = demo.load_svedala()

    contingencies = repo.query(L.OrdinaryContingencys, namespace=demo.NC).all()

    assert [c.name for c in contingencies] == ["LOSS-OF-LINE"]
    assert demo.CIM_NC == "https://cim.ucaiug.io/ns#"


def test_the_svedala_ontology_takes_in_the_network_code_vocabularies(fake_svedala):
    with_ontology = demo.svedala_graph()
    without = demo.svedala_graph(ontology=False)

    subclass = URIRef("http://www.w3.org/2000/01/rdf-schema#subClassOf")
    assert (URIRef(f"{NC}OrdinaryContingency"), subclass, None) in with_ontology
    assert (URIRef(f"{NC}OrdinaryContingency"), subclass, None) not in without


def test_a_fresh_svedala_repository_does_not_share_edits(fake_svedala):
    first = demo.load_svedala()
    first.query(L.ACLineSegments).first().name = "EDITED"
    first.commit()

    second = demo.load_svedala()

    assert second.query(L.ACLineSegments).where(F.name == "EDITED").count() == 0


def test_the_svedala_parse_is_reused_across_calls(fake_svedala):
    demo.load_svedala()
    demo.load_svedala()

    assert demo.svedala_graph.cache_info().misses == 1


def test_the_svedala_profile_files_are_everything_an_export_needs(fake_svedala):
    _grid, _network_code, vocabulary = fake_svedala

    files = demo.svedala_profile_files()

    assert vocabulary in files
    assert any(path.name == "Equipment-AP.rdf" for path in files)


def test_an_unavailable_svedala_says_how_to_pre_warm(monkeypatch):
    def unavailable(*args, **kwargs):
        raise CorpusUnavailable("no network")

    monkeypatch.setattr(demo._corpora, "svedala_files", unavailable)

    with pytest.raises(CorpusUnavailable, match=r"python -m lazycim.demo"):
        demo.svedala_files()


def test_describe_states_the_svedala_licence(fake_corpus):
    text = demo.describe()

    assert "Svedala" in text
    assert "CC BY-SA 4.0" in text
    assert demo._corpora.SVEDALA_REF[:12] in text


def test_the_prewarm_entry_point_fetches_svedala_too(monkeypatch, fake_svedala, capsys):
    fetched = []
    monkeypatch.setattr(
        demo._corpora, "svedala_files", lambda *a, **k: fetched.append("grid") or []
    )
    monkeypatch.setattr(
        demo._corpora, "ncp_rdfs_files", lambda *a, **k: fetched.append("ncp") or []
    )
    monkeypatch.setattr(
        demo._corpora,
        "profile_descriptor_files",
        lambda *a, **k: fetched.append("prof") or [],
    )

    demo._main()

    assert fetched == ["grid", "ncp", "prof"]
    assert "Svedala" in capsys.readouterr().out


def test_the_demo_graph_stores_what_the_backends_store():
    from lazycim._rdf import to_term
    from lazycim.demo import _term

    for value in ("http://grid/a", "urn:uuid:1", "text", 0.5, True):
        assert _term(value) == to_term(value)


# ======================================================
# Choosing the backend
# ======================================================


def test_an_unknown_backend_is_refused():
    with pytest.raises(ValueError, match="'rdflib' or 'oxigraph', not 'neo4j'"):
        demo.load_nordic44(backend="neo4j")


def test_the_oxigraph_backend_needs_the_profiles_to_sort_files_by():
    with pytest.raises(ValueError, match="ontology=True"):
        demo.load_nordic44(backend="oxigraph", ontology=False)


def test_the_oxigraph_backend_is_always_its_own_copy():
    with pytest.raises(ValueError, match="fresh=False"):
        demo.load_nordic44(backend="oxigraph", fresh=False)
