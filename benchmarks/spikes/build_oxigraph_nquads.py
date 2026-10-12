"""Write the Nordic44 grid-state store as N-Quads, for ``oxigraph load`` in a container.

One named graph per CGMES profile (``cgmes:model:EQ`` and so on), Nordic44 repeated
``copies`` times under fresh instance IRIs, and each CGMES 3.0 RDFS vocabulary in
its own schema graph (``cgmes:schema:<keyword>``). Only rdflib is needed, so no
Oxigraph binary or Python package has to be installed. Run from the repo root::

    uv run --no-sync python benchmarks/spikes/build_oxigraph_nquads.py 20 <dir>/out.nq

then load and serve it with the official image (tag 0.5.11, linux/amd64 digest
sha256:858bd397956078d99e4c8ab045004007cc9fbb30f79c952044b8df9dfb4cf4e5)::

    podman run --rm -v <dir>:/data ghcr.io/oxigraph/oxigraph:0.5.11 \\
        load --location /data/store --file /data/out.nq
    podman run --rm -p 127.0.0.1:7878:7878 -v <dir>:/data ghcr.io/oxigraph/oxigraph:0.5.11 \\
        serve --location /data/store --bind 0.0.0.0:7878 [--union-default-graph]
"""

import sys
from pathlib import Path

from rdflib import Dataset, Graph, URIRef

from lazycim._corpora import cgmes_rdfs_files
from lazycim._rdf import parse_into
from lazycim.demo import nordic44_files
from lazycim.export import vocabulary_source

INSTANCE_PREFIX = "urn:cim#_"
PROFILES = ("EQ", "TP", "SSH", "SV", "GL")


def model_graph(keyword: str) -> str:
    return f"cgmes:model:{keyword}"


def schema_graph(keyword: str) -> str:
    return f"cgmes:schema:{keyword}"


def renamed(term, k: int):
    """`term`, with an instance IRI moved into copy `k`."""
    if isinstance(term, URIRef) and str(term).startswith(INSTANCE_PREFIX):
        return URIRef(f"{INSTANCE_PREFIX}c{k}-{str(term)[len(INSTANCE_PREFIX) :]}")
    return term


def add_model(dataset: Dataset, copies: int) -> None:
    files = {path.stem.rsplit("_", 1)[-1]: path for path in nordic44_files()}
    for keyword in PROFILES:
        source = parse_into(Graph(), [files[keyword]], format="xml")
        target = dataset.graph(URIRef(model_graph(keyword)))
        for k in range(copies):
            for s, p, o in source:
                target.add((renamed(s, k), p, renamed(o, k)))


def add_schema(dataset: Dataset) -> None:
    for path in cgmes_rdfs_files():
        source = vocabulary_source(path)
        target = dataset.graph(URIRef(schema_graph(source.keyword or path.stem)))
        for triple in source.triples:
            target.add(triple)


def main() -> None:
    copies = int(sys.argv[1]) if len(sys.argv) > 1 else 20
    target = Path(sys.argv[2]) if len(sys.argv) > 2 else Path(f"nordic44x{copies}.nq")
    target.parent.mkdir(parents=True, exist_ok=True)
    dataset = Dataset()
    add_model(dataset, copies)
    add_schema(dataset)
    dataset.serialize(destination=target, format="nquads", encoding="utf-8")
    for graph in sorted(dataset.graphs(), key=lambda g: str(g.identifier)):
        if len(graph):
            print(f"  {graph.identifier:<24}{len(graph):>9,} quads")
    print(f"{copies}x Nordic44: {len(dataset):,} quads in all, written to {target}")


if __name__ == "__main__":
    main()
