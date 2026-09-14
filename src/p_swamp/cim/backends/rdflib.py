from __future__ import annotations

from typing import ClassVar, Self

from rdflib import BNode, Graph, Literal, URIRef

from p_swamp.core.datagateway.config import (
    EnvSetting,
    env_list,
    env_required,
)

from ..backend import GraphBackendModel, SparqlJsonResult


class RdflibGraphBackend(GraphBackendModel):
    env_settings: ClassVar[tuple[EnvSetting]] = (
        EnvSetting(
            "CIM_FILES",
            "Comma separated list of CIM files to load, such as file1.rdf,file2.rdf",
            required=True,
        ),
        EnvSetting(
            "CIM_FORMAT",
            "Format of the CIM files, such as xml or turtle",
            required=False,
            default="xml",
        ),
        EnvSetting(
            "CIM_PUBLIC_ID",
            "Public ID to use for CIM instances",
            required=False,
            default="urn:cim",
        ),
    )

    def __init__(self, name: str = "CIM", files=None, format=None, public_id="urn:cim"):
        self.name = name
        self.graph = Graph()
        self.public_id = public_id.rstrip("#")

        if files is None:
            files = []

        for file in files:
            self.graph.parse(
                file,
                format=format,
                publicID=self.public_id,
            )

        self._normalise_instance_uris()

    def execute(self, query: str) -> SparqlJsonResult:
        raw_result = self.graph.query(query)

        vars_ = [str(v) for v in raw_result.vars]

        bindings = []
        for row in raw_result:
            binding = {}

            for var, value in zip(vars_, row):
                if value is not None:
                    binding[var] = self._convert_term(value)

            bindings.append(binding)

        return {"head": {"vars": vars_}, "results": {"bindings": bindings}}

    def to_CIMGraph_backend(self):
        from cimgraph.databases.rdflib import RDFlibConnection

        db = RDFlibConnection()
        db.connection_obj = self.graph  # self.connection_obj = Graph()
        return db

    @classmethod
    def from_env(cls, name: str, **overrides) -> Self:
        """
        Build a client from ``{NAME}_`` environment variables.

        Reads ``{NAME}_BOOTSTRAP_SERVERS`` (required, comma separated),
        ``{NAME}_RETENTION_SECONDS``, ``{NAME}_PRIORITY`` and
        ``{NAME}_CAPABILITIES``.

        Args:
            name: Client name, also the variable prefix.
            models: Model class or classes this client serves.
            **overrides: Constructor arguments taking precedence over the
                environment.

        Returns:
            The configured client.

        Raises:
            MissingSettingError: When a required setting is absent or malformed.
        """
        env_required(name, "CIM_FILES")

        return cls(
            name,
            files=env_list(name, "CIM_FILES"),
            format=overrides.get("format"),
            public_id=overrides.get("public_id", "urn:cim"),
        )

    def _normalise_instance_uris(self):
        replacements = []
        for subject, predicate, obj in self.graph:
            new_subject = self._canonical_instance_uri(subject)
            new_obj = self._canonical_instance_uri(obj)

            if (new_subject, new_obj) != (subject, obj):
                replacements.append(
                    (
                        (subject, predicate, obj),
                        (new_subject, predicate, new_obj),
                    )
                )

        for old_triple, new_triple in replacements:
            self.graph.remove(old_triple)
            self.graph.add(new_triple)

    def _canonical_instance_uri(self, term):
        if not isinstance(term, URIRef):
            return term

        value = str(term)
        fragment = None
        if value.startswith("#"):
            fragment = value[1:]
        elif "#" in value:
            fragment = value.rsplit("#", 1)[-1]

        if fragment and fragment.startswith("_"):
            return URIRef(f"{self.public_id}#{fragment}")

        return term

    def _convert_term(self, term):
        if isinstance(term, URIRef):
            return {"type": "uri", "value": str(term)}
        elif isinstance(term, Literal):
            return {"type": "literal", "value": str(term)}
        elif isinstance(term, BNode):
            return {"type": "bnode", "value": str(term)}
