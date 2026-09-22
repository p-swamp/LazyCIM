"""Public behavior tests for LazyCIM object creation and change tracking."""

from typing import Any

import pytest
from rdflib import Graph, Literal, URIRef

from p_swamp.cim import CIMRepository
from p_swamp.cim.constants import RDF_TYPE, RDFS_SUBCLASS_OF

CIM = "http://iec.ch/TC57/CIM100#"
BREAKER_URI = "http://grid/breaker-1"
CN_URI = "http://grid/cn-1"

RDFS_DOMAIN_URI = "http://www.w3.org/2000/01/rdf-schema#domain"
RDFS_RANGE_URI = "http://www.w3.org/2000/01/rdf-schema#range"
XSD_STRING = "http://www.w3.org/2001/XMLSchema#string"
XSD_BOOLEAN = "http://www.w3.org/2001/XMLSchema#boolean"


def _to_term(value: Any):
    if isinstance(value, str) and (
        value.startswith("urn:")
        or value.startswith("http://")
        or value.startswith("https://")
    ):
        return URIRef(value)
    return Literal(value)


class WritableRDFStore:
    """In-memory rdflib-backed store supporting SPARQL reads and triple writes."""

    def __init__(self, graph: Graph) -> None:
        self.graph = graph

    def execute(self, query: str) -> dict[str, Any]:
        result = self.graph.query(query)
        variables = [str(v) for v in result.vars]
        bindings = []
        for row in result:
            binding = {}
            for variable, value in zip(variables, row):
                if value is not None:
                    binding[variable] = {"value": str(value)}
            bindings.append(binding)
        return {"head": {"vars": variables}, "results": {"bindings": bindings}}

    def add_triple(self, subject: str, predicate: str, obj: Any) -> None:
        self.graph.add((URIRef(subject), URIRef(predicate), _to_term(obj)))

    def remove_triple(
        self, subject: str | None, predicate: str | None = None, obj: Any = None
    ) -> None:
        s = URIRef(subject) if subject is not None else None
        p = URIRef(predicate) if predicate is not None else None
        o = None if obj is None else _to_term(obj)
        self.graph.remove((s, p, o))


def _add_ontology(graph: Graph) -> None:
    """Declare a minimal CIM-like ontology: IdentifiedObject/Measurement/Analog/ConnectivityNode/Breaker."""
    identified_object = URIRef(f"{CIM}IdentifiedObject")
    measurement = URIRef(f"{CIM}Measurement")
    analog = URIRef(f"{CIM}Analog")
    connectivity_node = URIRef(f"{CIM}ConnectivityNode")
    breaker = URIRef(f"{CIM}Breaker")
    acdc_terminal = URIRef(f"{CIM}ACDCTerminal")
    terminal = URIRef(f"{CIM}Terminal")

    graph.add((analog, URIRef(RDFS_SUBCLASS_OF), measurement))
    graph.add((measurement, URIRef(RDFS_SUBCLASS_OF), identified_object))
    graph.add((connectivity_node, URIRef(RDFS_SUBCLASS_OF), identified_object))
    graph.add((breaker, URIRef(RDFS_SUBCLASS_OF), identified_object))
    graph.add((acdc_terminal, URIRef(RDFS_SUBCLASS_OF), identified_object))
    graph.add((terminal, URIRef(RDFS_SUBCLASS_OF), acdc_terminal))

    graph.add(
        (
            URIRef(f"{CIM}IdentifiedObject.name"),
            URIRef(RDFS_DOMAIN_URI),
            identified_object,
        )
    )
    graph.add(
        (
            URIRef(f"{CIM}IdentifiedObject.name"),
            URIRef(RDFS_RANGE_URI),
            URIRef(XSD_STRING),
        )
    )

    graph.add((URIRef(f"{CIM}Analog.unitSymbol"), URIRef(RDFS_DOMAIN_URI), analog))
    graph.add(
        (URIRef(f"{CIM}Analog.unitSymbol"), URIRef(RDFS_RANGE_URI), URIRef(XSD_STRING))
    )

    graph.add(
        (
            URIRef(f"{CIM}Measurement.PowerSystemResource"),
            URIRef(RDFS_DOMAIN_URI),
            measurement,
        )
    )
    graph.add(
        (
            URIRef(f"{CIM}Measurement.PowerSystemResource"),
            URIRef(RDFS_RANGE_URI),
            connectivity_node,
        )
    )
    graph.add(
        (URIRef(f"{CIM}Measurement.Terminal"), URIRef(RDFS_DOMAIN_URI), measurement)
    )
    # Real CGMES declares this range over the ancestor ACDCTerminal, not Terminal itself.
    graph.add(
        (
            URIRef(f"{CIM}Measurement.Terminal"),
            URIRef(RDFS_RANGE_URI),
            acdc_terminal,
        )
    )

    graph.add((URIRef(f"{CIM}Breaker.open"), URIRef(RDFS_DOMAIN_URI), breaker))
    graph.add(
        (URIRef(f"{CIM}Breaker.open"), URIRef(RDFS_RANGE_URI), URIRef(XSD_BOOLEAN))
    )


@pytest.fixture
def write_repository() -> tuple[CIMRepository, WritableRDFStore]:
    """Repository with a small writable ontology plus one Breaker and one ConnectivityNode."""
    graph = Graph()
    _add_ontology(graph)

    breaker = URIRef(BREAKER_URI)
    cn = URIRef(CN_URI)
    graph.add((breaker, URIRef(RDF_TYPE), URIRef(f"{CIM}Breaker")))
    graph.add((breaker, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("BRK-1")))
    graph.add((breaker, URIRef(f"{CIM}IdentifiedObject.name"), Literal("Breaker 1")))
    graph.add((breaker, URIRef(f"{CIM}Breaker.open"), Literal(True)))

    graph.add((cn, URIRef(RDF_TYPE), URIRef(f"{CIM}ConnectivityNode")))
    graph.add((cn, URIRef(f"{CIM}IdentifiedObject.mRID"), Literal("CN-1")))
    graph.add((cn, URIRef(f"{CIM}IdentifiedObject.name"), Literal("CN 1")))

    store = WritableRDFStore(graph)
    repo = CIMRepository(store, default_namespace=CIM)
    return repo, store


def test_default_namespace_normalizes_and_stores(write_repository) -> None:
    """`default_namespace` should be stored (normalized) on the repository."""
    repo, _ = write_repository
    assert repo.default_namespace == CIM


def test_create_object_generates_uuid_identity(write_repository) -> None:
    """`repo.L.Analog(...)` creates an in-memory, ontology-validated, tracked object."""
    repo, _ = write_repository
    analog = repo.L.Analog(name="MW Flow", unitSymbol="W")

    assert analog.name == "MW Flow"
    assert analog.unitSymbol == "W"
    assert analog.uri == f"urn:uuid:{analog.mRID}"
    assert analog in repo.status().created


def test_create_with_explicit_mrid_derives_uri(write_repository) -> None:
    """An explicit `mRID` overrides the default uuid but the URI still derives from it."""
    repo, _ = write_repository
    analog = repo.L.Analog(mRID="custom-id", name="Flow")

    assert analog.mRID == "custom-id"
    assert analog.uri == "urn:uuid:custom-id"


def test_create_rejects_non_ontology_field(write_repository) -> None:
    """Fields outside the ontology-derived schema must never be accepted on creation."""
    repo, _ = write_repository
    with pytest.raises(TypeError):
        repo.L.Analog(name="MW Flow", bogusField="x")


def test_modifying_loaded_object_tracks_change(write_repository) -> None:
    """Setting an ontology field on a loaded object records old/new values."""
    repo, _ = write_repository
    breaker = repo.from_mRID("BRK-1")

    breaker.open = False

    status = repo.status()
    assert status.modified[breaker.uri]["open"] == (True, False)
    assert status.has_changes is True


def test_modifying_non_ontology_field_raises(write_repository) -> None:
    """Setting a field absent from the ontology schema must raise, never silently discover it."""
    repo, _ = write_repository
    breaker = repo.from_mRID("BRK-1")

    with pytest.raises(AttributeError):
        breaker.bogusField = "x"


def test_delete_marks_object_pending_without_writing(write_repository) -> None:
    """`delete()` only marks pending deletion; nothing is written until commit."""
    repo, store = write_repository
    breaker = repo.from_mRID("BRK-1")
    triples_before = len(store.graph)

    breaker.delete()

    status = repo.status()
    assert breaker in status.deleted
    assert len(store.graph) == triples_before
    assert repo.from_mRID("BRK-1").uri == breaker.uri


def test_repo_delete_marks_same_as_object_delete(write_repository) -> None:
    """`repo.delete(obj)` is equivalent to `obj.delete()`."""
    repo, _ = write_repository
    cn = repo.from_mRID("CN-1")

    repo.delete(cn)

    assert cn in repo.status().deleted


def test_collection_create_sets_relationship(write_repository) -> None:
    """`collection.create(cls, **fields)` builds and attaches a new related object."""
    repo, _ = write_repository
    cn = repo.from_mRID("CN-1")

    analog = cn.measurements.create(repo.L.Analog, name="MW Flow")

    assert analog.PowerSystemResource == cn
    assert analog in repo.status().created


def test_collection_add_is_equivalent(write_repository) -> None:
    """`collection.add(obj)` attaches an already-created object the same way `create()` does."""
    repo, _ = write_repository
    cn = repo.from_mRID("CN-1")
    analog = repo.L.Analog(name="MW Flow 2")

    cn.measurements.add(analog)

    assert analog.PowerSystemResource == cn


def test_declared_empty_relationship_is_attachable(write_repository) -> None:
    """A declared relationship with a None value resolves to an empty collection."""
    repo, _ = write_repository
    terminal_cls = repo.models.get_or_create("Terminal", {"Measurements": Any})
    terminal = terminal_cls.model_validate({"mRID": "TERM-1", "Measurements": None})
    terminal._repo = repo
    terminal._uri = "urn:uuid:term-1"

    measurements = terminal.Measurements

    assert measurements is not None
    assert measurements.create(repo.L.Analog, name="MW Flow 3").Terminal == terminal


def test_status_repr_lists_changes(write_repository) -> None:
    """`repo.status()` renders a human-readable summary of pending changes."""
    repo, _ = write_repository
    repo.L.Analog(name="MW Flow")
    breaker = repo.from_mRID("BRK-1")
    breaker.open = False
    breaker.delete()

    text = repr(repo.status())

    assert "Created" in text
    assert "Modified" in text
    assert "Deleted" in text


def test_commit_persists_created_object(write_repository) -> None:
    """Committing writes new triples so a fresh repository over the same store can see them."""
    repo, store = write_repository
    analog = repo.L.Analog(name="MW Flow", unitSymbol="W")

    repo.commit()

    assert not repo.status().has_changes
    fresh_repo = CIMRepository(store, default_namespace=CIM)
    fetched = fresh_repo.from_uri(analog.uri)
    assert fetched.name == "MW Flow"
    assert fetched.unitSymbol == "W"


def test_commit_persists_modification(write_repository) -> None:
    """Committing a field change updates the underlying triples."""
    repo, store = write_repository
    breaker = repo.from_mRID("BRK-1")
    breaker.open = False

    repo.commit()

    assert not repo.status().has_changes
    fresh_repo = CIMRepository(store, default_namespace=CIM)
    fetched = fresh_repo.from_mRID("BRK-1")
    assert fetched.open is False


def test_commit_cascades_delete_of_referenced_object(write_repository) -> None:
    """Deleting an object referenced elsewhere removes triples on both sides (cascade)."""
    repo, store = write_repository
    cn = repo.from_mRID("CN-1")
    cn.measurements.create(repo.L.Analog, name="MW Flow")
    repo.commit()

    cn_uri = cn.uri
    cn.delete()
    repo.commit()

    fresh_repo = CIMRepository(store, default_namespace=CIM)
    with pytest.raises(ValueError):
        fresh_repo.from_mRID("CN-1")
    assert not any(str(o) == cn_uri for _, _, o in store.graph)


def test_rollback_discards_pending_changes(write_repository) -> None:
    """Rollback restores modified fields, forgets created objects, and touches no triples."""
    repo, store = write_repository
    triples_before = len(store.graph)
    breaker = repo.from_mRID("BRK-1")
    breaker.open = False
    analog = repo.L.Analog(name="MW Flow")

    repo.rollback()

    assert not repo.status().has_changes
    assert repo.from_mRID("BRK-1").open is True
    assert len(store.graph) == triples_before
    with pytest.raises(ValueError):
        repo.from_mRID(analog.mRID)


def test_rollback_clears_deletion_marker(write_repository) -> None:
    """Rollback un-marks a pending deletion."""
    repo, _ = write_repository
    breaker = repo.from_mRID("BRK-1")
    breaker.delete()

    repo.rollback()

    assert not repo.status().has_changes
    assert breaker not in repo.status().deleted
