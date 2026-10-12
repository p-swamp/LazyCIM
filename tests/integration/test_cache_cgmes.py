"""Cache expiry by CGMES profile, over Nordic44 and the real CGMES 3.0 vocabularies.

The unit tier pins the rules on a hand-written exchange; this checks they hold
for the vocabularies ENTSO-E publishes: an SV voltage expires at SV speed, a
line's impedance never does, and the shared ``IdentifiedObject.name`` follows
EQ although nearly every profile declares it.
"""

from __future__ import annotations

import pytest
from rdflib import Dataset, Literal, URIRef

from lazycim import CachePolicy, CIMRepository, L, ProfileIndex

from ..conftest import FakeClock, RecordingRDFStore
from ..fixtures.corpora import CorpusUnavailable, cgmes_rdfs_files, nordic44_files
from ..fixtures.graphs import graph_from_cimxml_files, vocabulary_dataset

CIM = "http://iec.ch/TC57/CIM100#"

pytestmark = pytest.mark.integration


@pytest.fixture(scope="module")
def vocabularies():
    try:
        return cgmes_rdfs_files()
    except CorpusUnavailable as error:
        pytest.skip(f"CGMES RDFS profiles unavailable: {error}")


@pytest.fixture(scope="module")
def nordic44(vocabularies) -> Dataset:
    """Nordic44 in the default graph, each vocabulary in a named graph."""
    try:
        files = nordic44_files()
    except CorpusUnavailable as error:
        pytest.skip(f"Nordic44 corpus unavailable: {error}")
    instances = graph_from_cimxml_files([str(path) for path in files])
    return vocabulary_dataset(instances, vocabularies)


@pytest.fixture(scope="module")
def file_index(vocabularies) -> ProfileIndex:
    return ProfileIndex.from_files(*vocabularies)


@pytest.mark.parametrize(
    ("predicate", "keyword"),
    [
        ("SvVoltage.v", "SV"),
        ("Equipment.inService", "SSH"),
        ("ACLineSegment.r", "EQ"),
        ("IdentifiedObject.name", "EQ"),
        ("Terminal.TopologicalNode", "TP"),
    ],
)
def test_each_predicate_has_the_home_profile_cgmes_gives_it(
    file_index, predicate, keyword
):
    policy = CachePolicy.cgmes_realtime(profile_index=file_index)

    home = policy.home_profile(f"{CIM}{predicate}", file_index)

    assert file_index.keyword(home) == keyword


def test_the_store_and_the_files_give_the_same_index(nordic44, file_index):
    store_index = ProfileIndex.from_store(CIMRepository(RecordingRDFStore(nordic44)))

    assert store_index.keywords == file_index.keywords
    for predicate in ("SvVoltage.v", "Equipment.inService", "IdentifiedObject.name"):
        assert store_index.profiles_of_predicate(
            f"{CIM}{predicate}"
        ) == file_index.profiles_of_predicate(f"{CIM}{predicate}")


def test_the_realtime_preset_expires_sv_voltages_after_one_second(nordic44):
    clock = FakeClock()
    store = RecordingRDFStore(nordic44)
    repo = CIMRepository(
        store,
        default_namespace=CIM,
        cache_policy=CachePolicy.cgmes_realtime(),
        clock=clock,
    )
    voltage = repo.query(L.SvVoltage).first()
    before = voltage.v
    subject, predicate = URIRef(voltage.uri), URIRef(f"{CIM}SvVoltage.v")
    original = nordic44.value(subject, predicate)

    try:
        nordic44.set((subject, predicate, Literal(str(before + 1.0))))

        clock.advance(0.5)
        assert voltage.v == before
        clock.advance(0.5)
        assert voltage.v == before + 1.0
    finally:
        nordic44.set((subject, predicate, original))


def test_the_realtime_preset_never_refetches_equipment(nordic44):
    clock = FakeClock()
    repo = CIMRepository(
        RecordingRDFStore(nordic44),
        default_namespace=CIM,
        cache_policy=CachePolicy.cgmes_realtime(),
        clock=clock,
    )
    line = repo.query(L.ACLineSegment).first()
    clock.advance(24 * 3600)

    with repo.measure() as work:
        line.r
        line.x
        line.name

    assert work.queries == 0
