"""A hand-written CGMES exchange small enough to reason about line by line.

Three instance files (EQ, SSH, TP) and a vocabulary for each, laid out the way
Nordic44 is: tab indentation, LF line endings, the root tag's namespace
declarations spread over several lines, ``rdf:ID`` in EQ and ``rdf:about`` in
SSH and TP. Profile export is judged byte for byte against these files, so
their bytes are pinned by ``.gitattributes``.

The CRLF, ``urn:uuid`` and multi-line variants are derived at test time rather
than committed, so there is one source of truth for the model.
"""

from __future__ import annotations

import re
import shutil
from pathlib import Path

MINI_DIR = Path(__file__).resolve().parent

CIM = "http://iec.ch/TC57/CIM100#"
EU = "http://iec.ch/TC57/CIM100-EuropeanExtension/1/0#"
MD = "http://iec.ch/TC57/61970-552/ModelDescription/1#"

EQ_FILE = MINI_DIR / "mini_EQ.xml"
SSH_FILE = MINI_DIR / "mini_SSH.xml"
TP_FILE = MINI_DIR / "mini_TP.xml"
INSTANCE_FILES = (EQ_FILE, SSH_FILE, TP_FILE)
VOCABULARY_FILES = (
    MINI_DIR / "mini_EQ.rdf",
    MINI_DIR / "mini_SSH.rdf",
    MINI_DIR / "mini_TP.rdf",
)

EQ_PROFILE = "http://iec.ch/TC57/ns/CIM/CoreEquipment-EU/3.0"
SSH_PROFILE = "http://iec.ch/TC57/ns/CIM/SteadyStateHypothesis-EU/3.0"
TP_PROFILE = "http://iec.ch/TC57/ns/CIM/Topology-EU/3.0"


def _uuid(prefix: str, index: int) -> str:
    return f"{prefix}000000-0000-4000-8000-{index:012d}"


def urn(uuid: str) -> str:
    """The URI kgraphpy gives an object once parsed."""
    return f"urn:uuid:{uuid}"


EQ_HEADER = urn(_uuid("0a", 1))
SSH_HEADER = urn(_uuid("0a", 2))
TP_HEADER = urn(_uuid("0a", 3))

LINE = urn(_uuid("1a", 1))
TERMINAL_1 = urn(_uuid("2a", 1))
TERMINAL_2 = urn(_uuid("2a", 2))
NODE_1 = urn(_uuid("3a", 1))
NODE_2 = urn(_uuid("3a", 2))
BREAKER = urn(_uuid("4a", 1))
TOPOLOGICAL_NODE = urn(_uuid("5a", 1))


def mini_backend(
    files: tuple[Path, ...] | list[Path] = INSTANCE_FILES,
    ontology: tuple[Path, ...] | list[Path] = VOCABULARY_FILES,
):
    """Load the mini exchange through KGraphPyBackend."""
    from lazycim.backends.kgraphpy import KGraphPyBackend

    return KGraphPyBackend(
        "mini",
        files=[str(path) for path in files],
        ontology=[str(path) for path in ontology],
    )


def mini_repository(backend=None):
    """A repository over the mini exchange, with its vocabulary."""
    from lazycim import CIMRepository

    return CIMRepository(backend or mini_backend(), default_namespace=CIM)


def copy_mini(directory: Path) -> tuple[list[Path], list[Path]]:
    """Copy the whole exchange into ``directory`` and return its instance and vocabulary files.

    Tests that export, or that alter a source to provoke an error, work on a
    copy so the committed files are never at risk.
    """
    directory.mkdir(parents=True, exist_ok=True)
    instances = [Path(shutil.copy2(path, directory)) for path in INSTANCE_FILES]
    vocabularies = [Path(shutil.copy2(path, directory)) for path in VOCABULARY_FILES]
    return instances, vocabularies


def crlf_variant(source: Path, target: Path) -> Path:
    """Write ``source`` with CRLF line endings."""
    target.write_bytes(source.read_bytes().replace(b"\n", b"\r\n"))
    return target


def urn_variant(source: Path, target: Path) -> Path:
    """Write ``source`` with ``urn:uuid:`` identifiers instead of ``_``/``#_`` ones."""
    text = source.read_text(encoding="utf-8")
    text = re.sub(r'rdf:ID="_([0-9a-f-]{36})"', r'rdf:about="urn:uuid:\1"', text)
    text = re.sub(r'"#_([0-9a-f-]{36})"', r'"urn:uuid:\1"', text)
    target.write_bytes(text.encode("utf-8"))
    return target


def multiline_variant(source: Path, target: Path) -> Path:
    """Write ``source`` with one literal broken over two lines.

    Valid CIM/XML that a line-oriented reader cannot take apart safely.
    """
    text = source.read_text(encoding="utf-8")
    text = text.replace(
        "<cim:IdentifiedObject.name>LINE-1</cim:IdentifiedObject.name>",
        "<cim:IdentifiedObject.name>LINE-1\nsecond line</cim:IdentifiedObject.name>",
        1,
    )
    target.write_bytes(text.encode("utf-8"))
    return target


#: NODE_1's identifier in :func:`non_uuid_variant`: 32 hex digits, no dashes,
#: the way Svedala writes its base voltages. Not a UUID, so kgraphpy leaves it
#: relative to the parse base instead of turning it into ``urn:uuid:``.
NON_UUID_NODE = "3a0000000000400080000000000000a1"


def non_uuid_variant(source: Path, target: Path) -> Path:
    """Write ``source`` with NODE_1 identified by a non-UUID ``_x``."""
    text = source.read_text(encoding="utf-8")
    text = text.replace("3a000000-0000-4000-8000-000000000001", NON_UUID_NODE)
    target.write_bytes(text.encode("utf-8"))
    return target
