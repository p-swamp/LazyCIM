"""A hand-written Network Code file to sit beside the mini CGMES exchange.

One Contingency (CO) dataset laid out the way ReliCapGrid's are: a W3C
``dcat:Dataset`` header, the ``cim`` prefix bound to ``https://cim.ucaiug.io/ns#``
and the ``nc`` prefix to ``https://cim4.eu/ns/nc#``. Its ContingencyEquipment
points at the mini EQ file's line, so the two exchanges only make sense
together.

The file conforms to the *application profile* ``https://ap.cim4.eu/Contingency/2.3``,
while its vocabulary is named ``https://ap-voc.cim4.eu/Contingency/2.3``. Only
the W3C DX-PROF descriptor ties one to the other. A second descriptor, for EQ,
is laid out the way ENTSO-E's CGMES descriptors are: it names the vocabulary by
file name rather than by IRI.
"""

from __future__ import annotations

from pathlib import Path

from ..cgmes_mini import INSTANCE_FILES, VOCABULARY_FILES, urn

NC_MINI_DIR = Path(__file__).resolve().parent

CU = "https://cim.ucaiug.io/ns#"
NC = "https://cim4.eu/ns/nc#"

CO_FILE = NC_MINI_DIR / "mini_CO.xml"
CO_VOCABULARY = NC_MINI_DIR / "mini_CO.rdf"
CO_DESCRIPTOR = NC_MINI_DIR / "mini_CO-PROF.rdf"
EQ_DESCRIPTOR = NC_MINI_DIR / "mini_EQ-PROF.rdf"

#: What the CO file conforms to, and what its vocabulary calls itself.
CO_APPLICATION_PROFILE = "https://ap.cim4.eu/Contingency/2.3"
CO_PROFILE_IRI = "https://ap.cim4.eu/Contingency"
CO_PRIOR_VERSION = "http://entsoe.eu/ns/CIM/Contingency-EU/2.2"
CO_VOCABULARY_IRI = "https://ap-voc.cim4.eu/Contingency/2.3"
NC_NAMESPACE_CONFORMANCE = "https://cim4.eu/ns/nc/2.4#"

#: The application profile the EQ descriptor ties to mini_EQ.rdf by file name.
EQ_APPLICATION_PROFILE = "http://lazycim.test/mini/Equipment/3.0"

CO_HEADER = urn("0a000000-0000-4000-8000-000000000004")
CONTINGENCY = urn("6a000000-0000-4000-8000-000000000001")
CONTINGENCY_EQUIPMENT = urn("7a000000-0000-4000-8000-000000000001")


def nc_backend(
    files: tuple[Path, ...] | list[Path] = (*INSTANCE_FILES, CO_FILE),
    ontology: tuple[Path, ...] | list[Path] = (
        *VOCABULARY_FILES,
        CO_VOCABULARY,
        CO_DESCRIPTOR,
    ),
):
    """The mini CGMES exchange plus the CO file, through KGraphPyBackend."""
    from lazycim.backends.kgraphpy import KGraphPyBackend

    return KGraphPyBackend(
        "mini-nc",
        files=[str(path) for path in files],
        ontology=[str(path) for path in ontology],
    )
