"""CIM and RDF constants and datatype mappings."""

from __future__ import annotations

from typing import Final

#: Resources fetched per round trip when loading or prefetching in bulk.
DEFAULT_BATCH_SIZE: Final[int] = 200

RDF_TYPE: Final[str] = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"
RDFS_SUBCLASS_OF: Final[str] = "http://www.w3.org/2000/01/rdf-schema#subClassOf"
RDFS_DOMAIN: Final[str] = "http://www.w3.org/2000/01/rdf-schema#domain"
RDFS_RANGE: Final[str] = "http://www.w3.org/2000/01/rdf-schema#range"
RDFS_CLASS: Final[str] = "http://www.w3.org/2000/01/rdf-schema#Class"
RDF_PROPERTY: Final[str] = "http://www.w3.org/1999/02/22-rdf-syntax-ns#Property"

# How a CGMES RDFS vocabulary names itself: an owl:Ontology node carrying the
# profile's short name and the versioned IRI instance headers conform to.
OWL_ONTOLOGY: Final[str] = "http://www.w3.org/2002/07/owl#Ontology"
OWL_VERSION_IRI: Final[str] = "http://www.w3.org/2002/07/owl#versionIRI"
DCAT_KEYWORD: Final[str] = "http://www.w3.org/ns/dcat#keyword"

# A CGMES class is instantiable in a profile only if that profile's vocabulary
# stereotypes it concrete; the same class may be abstract in another profile.
CIMS_STEREOTYPE: Final[str] = (
    "http://iec.ch/TC57/1999/rdf-schema-extensions-19990926#stereotype"
)
# An attribute names the datatype class that carries its unit or primitive; an
# association has none. This is how the RDFS tells a literal field from a link.
CIMS_DATATYPE: Final[str] = (
    "http://iec.ch/TC57/1999/rdf-schema-extensions-19990926#dataType"
)
UML_CONCRETE: Final[str] = "http://iec.ch/TC57/NonStandard/UML#concrete"
# The stereotype of a class whose values are named individuals (``LimitKind``).
UML_ENUMERATION: Final[str] = "http://iec.ch/TC57/NonStandard/UML#enumeration"

# The IEC 61970-552 model header every CIM/XML exchange file opens with.
MD_NS: Final[str] = "http://iec.ch/TC57/61970-552/ModelDescription/1#"
MD_FULL_MODEL: Final[str] = f"{MD_NS}FullModel"
MD_CREATED: Final[str] = f"{MD_NS}Model.created"
MD_DESCRIPTION: Final[str] = f"{MD_NS}Model.description"
MD_PROFILE: Final[str] = f"{MD_NS}Model.profile"
MD_VERSION: Final[str] = f"{MD_NS}Model.version"
MD_SUPERSEDES: Final[str] = f"{MD_NS}Model.Supersedes"
MD_DEPENDENT_ON: Final[str] = f"{MD_NS}Model.DependentOn"

# The W3C header a Network Code file opens with instead: a DCAT dataset,
# described in Dublin Core. ENTSO-E's header example names dcat:previousVersion
# as the replacement for md:Model.Supersedes.
DCAT_NS: Final[str] = "http://www.w3.org/ns/dcat#"
DCTERMS_NS: Final[str] = "http://purl.org/dc/terms/"
DCAT_DATASET: Final[str] = f"{DCAT_NS}Dataset"
DCAT_VERSION: Final[str] = f"{DCAT_NS}version"
DCAT_PREVIOUS_VERSION: Final[str] = f"{DCAT_NS}previousVersion"
DCTERMS_CONFORMS_TO: Final[str] = f"{DCTERMS_NS}conformsTo"
DCTERMS_ISSUED: Final[str] = f"{DCTERMS_NS}issued"
DCTERMS_DESCRIPTION: Final[str] = f"{DCTERMS_NS}description"
DCTERMS_REQUIRES: Final[str] = f"{DCTERMS_NS}requires"
DCTERMS_REFERENCES: Final[str] = f"{DCTERMS_NS}references"

# W3C DX-PROF: how a profile names the vocabulary and constraints it is made of.
PROF_NS: Final[str] = "http://www.w3.org/ns/dx/prof/"
PROF_PROFILE: Final[str] = f"{PROF_NS}Profile"
PROF_HAS_RESOURCE: Final[str] = f"{PROF_NS}hasResource"
PROF_HAS_ROLE: Final[str] = f"{PROF_NS}hasRole"
PROF_HAS_ARTIFACT: Final[str] = f"{PROF_NS}hasArtifact"
PROF_ROLE_VOCABULARY: Final[str] = f"{PROF_NS}role/vocabulary"
OWL_PRIOR_VERSION: Final[str] = "http://www.w3.org/2002/07/owl#priorVersion"

XSD_TYPE_MAP: Final[dict[str, type]] = {
    "http://www.w3.org/2001/XMLSchema#string": str,
    "http://www.w3.org/2001/XMLSchema#boolean": bool,
    "http://www.w3.org/2001/XMLSchema#float": float,
    "http://www.w3.org/2001/XMLSchema#double": float,
    "http://www.w3.org/2001/XMLSchema#decimal": float,
    "http://www.w3.org/2001/XMLSchema#integer": int,
    "http://www.w3.org/2001/XMLSchema#int": int,
}
