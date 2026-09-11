from __future__ import annotations

from typing import Any, Dict, List, Optional, Type

from pydantic import BaseModel, ConfigDict, create_model

RDF_TYPE = "http://www.w3.org/1999/02/22-rdf-syntax-ns#type"

XSD_TYPE_MAP = {
    "http://www.w3.org/2001/XMLSchema#string": str,
    "http://www.w3.org/2001/XMLSchema#boolean": bool,
    "http://www.w3.org/2001/XMLSchema#float": float,
    "http://www.w3.org/2001/XMLSchema#double": float,
    "http://www.w3.org/2001/XMLSchema#decimal": float,
    "http://www.w3.org/2001/XMLSchema#integer": int,
    "http://www.w3.org/2001/XMLSchema#int": int,
}


# ==========================================================
# Lazy Objects
# ==========================================================


class LazyObject:
    def __init__(self, repo, target_uri):
        self.repo = repo
        self.target_uri = target_uri
        self._cached = None

    def load(self):
        if self._cached is None:
            self._cached = self.repo.from_uri(self.target_uri)
        return self._cached

    def __getattr__(self, item):
        return getattr(self.load(), item)

    def __call__(self):
        return self.load()

    def __repr__(self):
        return f"<LazyObject uri={self.target_uri}>"


class LazyList:
    def __init__(self, repo, uris):
        self.repo = repo
        self.uris = uris
        self._cached = None

    def _load(self):

        if self._cached is None:
            self._cached = [self.repo.from_uri(uri) for uri in self.uris]

        return self._cached

    def __getitem__(self, item):
        return self._load()[item]

    def __iter__(self):
        return iter(self._load())

    def __len__(self):
        return len(self.uris)

    def __repr__(self):
        return f"<LazyList count={len(self.uris)}>"


# ==========================================================
# Base Model
# ==========================================================


class DynamicCIMObject(BaseModel):
    model_config = ConfigDict(
        extra="allow",
        arbitrary_types_allowed=True,
    )

    mRID: Optional[str] = None

    _repo: Any = None
    _uri: Optional[str] = None

    def refresh(self):
        return self._repo.from_mRID(self.mRID)

    def __repr__(self):

        identifier = getattr(self, "mRID", None)

        return f"{self.__class__.__name__}(mRID={identifier})"


# ==========================================================
# Model Factory
# ==========================================================


class DynamicModelFactory:
    def __init__(self):
        self.cache: Dict[str, Type] = {}

    def get_or_create(
        self,
        class_name: str,
        fields: Dict[str, type],
    ):

        if class_name in self.cache:
            return self.cache[class_name]

        model_fields = {}

        for field_name, field_type in fields.items():
            model_fields[field_name] = (
                Optional[field_type],
                None,
            )

        model = create_model(
            class_name,
            __base__=DynamicCIMObject,
            **model_fields,
        )

        self.cache[class_name] = model

        return model


# ==========================================================
# Repository
# ==========================================================


class CIMRepository:
    def __init__(self, cim_db):

        self.db = cim_db

        self.models = DynamicModelFactory()

        self.schema_cache = {}
        self.object_cache = {}

    # ======================================================
    # Public API
    # ======================================================

    def from_mRID(self, mrid: str):

        if mrid in self.object_cache:
            return self.object_cache[mrid]

        uri = self._uri_from_mrid(mrid)

        if uri is None:
            raise ValueError(f"Could not find object with mRID={mrid}")

        return self.from_uri(uri)

    def from_uri(self, uri: str):

        if uri in self.object_cache:
            return self.object_cache[uri]

        rdf_type = self._get_rdf_type(uri)

        class_name = rdf_type.split("#")[-1]

        schema = self._get_schema(rdf_type)

        print(schema)

        values = self._load_instance(uri)

        Model = self.models.get_or_create(class_name, schema)

        obj = Model.model_validate(values)

        obj._repo = self
        obj._uri = uri

        self.object_cache[uri] = obj

        if getattr(obj, "mRID", None):
            self.object_cache[obj.mRID] = obj

        return obj

    # ======================================================
    # Query wrapper
    # ======================================================

    def _query(self, sparql: str):

        result = self.db.execute(sparql)

        if isinstance(result, list):
            return result

        bindings = result.get("results", {}).get("bindings", [])

        rows = []

        for row in bindings:
            normalized = {}

            for key, value in row.items():
                normalized[key] = value["value"]

            rows.append(normalized)

        return rows

    # ======================================================
    # Helpers
    # ======================================================

    @staticmethod
    def _cim_property_name(uri: str):

        name = uri.split("#")[-1]

        if "." in name:
            name = name.split(".")[-1]

        return name

    @staticmethod
    def _looks_like_uri(value):

        if not isinstance(value, str):
            return False

        return (
            value.startswith("http:")
            or value.startswith("https:")
            or value.startswith("urn:")
        )

    @staticmethod
    def _coerce_literal(value):

        if not isinstance(value, str):
            return value

        lower = value.lower()

        if lower == "true":
            return True

        if lower == "false":
            return False

        try:
            if "." in value:
                return float(value)

            return int(value)

        except Exception:
            return value

    def _python_type(self, range_uri):

        if range_uri is None:
            return Any

        return XSD_TYPE_MAP.get(
            range_uri,
            Any,
        )

    # ======================================================
    # Lookup by MRID
    # ======================================================

    def _uri_from_mrid(self, mrid):

        query = f"""
        SELECT ?s
        WHERE {{
            ?s ?p "{mrid}" .
        }}
        LIMIT 1
        """

        rows = self._query(query)

        if not rows:
            return None

        return rows[0]["s"]

    # ======================================================
    # RDF Type
    # ======================================================

    def _get_rdf_type(self, uri):

        query = f"""
        SELECT ?type
        WHERE {{
            <{uri}> rdf:type ?type .
        }}
        LIMIT 1
        """

        rows = self._query(query)

        if not rows:
            raise ValueError(f"No rdf:type found for {uri}")

        return rows[0]["type"]

    # ======================================================
    # Schema Discovery
    # ======================================================

    def _get_schema(self, rdf_type):

        if rdf_type in self.schema_cache:
            return self.schema_cache[rdf_type]

        schema = {"mRID": str}

        for cls in self._inheritance_chain(rdf_type):
            query = f"""
            SELECT ?property ?range
            WHERE {{

                ?property
                    <http://www.w3.org/2000/01/rdf-schema#domain>
                    <{cls}> .

                OPTIONAL {{
                    ?property
                        <http://www.w3.org/2000/01/rdf-schema#range>
                        ?range .
                }}
            }}
            """

            rows = self._query(query)

            for row in rows:
                property_uri = row["property"]

                field_name = self._cim_property_name(property_uri)

                field_type = self._python_type(row.get("range"))

                schema[field_name] = field_type

        self.schema_cache[rdf_type] = schema

        return schema

    # ======================================================
    # Inheritance Discovery
    # ======================================================

    def _inheritance_chain(self, rdf_type):

        query = f"""
        SELECT ?parent
        WHERE {{
             <{rdf_type}>
                 <http://www.w3.org/2000/01/rdf-schema#subClassOf>
                 ?parent .
        }}
        """

        rows = self._query(query)

        chain = [rdf_type]

        for row in rows:
            chain.extend(self._inheritance_chain(row["parent"]))

        return list(dict.fromkeys(chain))

    # ======================================================
    # Instance Loading
    # ======================================================

    def _load_instance(self, uri):

        query = f"""
        SELECT ?p ?o
        WHERE {{
            <{uri}> ?p ?o .
        }}
        """

        rows = self._query(query)

        result = {}

        references = {}

        for row in rows:
            p = row["p"]
            o = row["o"]

            if p == RDF_TYPE:
                continue

            field_name = self._cim_property_name(p)

            if self._looks_like_uri(o):
                references.setdefault(field_name, []).append(o)

            else:
                result[field_name] = self._coerce_literal(o)

        for field_name, values in references.items():
            if len(values) == 1:
                result[field_name] = LazyObject(self, values[0])

            else:
                result[field_name] = LazyList(self, values)

        return result


def debug_object(obj):

    print(f"\n{obj.__class__.__name__}")

    for k, v in obj.__dict__.items():
        if isinstance(v, LazyObject):
            state = "LAZY"

        elif isinstance(v, LazyList):
            state = "LAZY_LIST"

        else:
            state = "LOADED"

        print(f"{k:30} {state:12} {v}")
