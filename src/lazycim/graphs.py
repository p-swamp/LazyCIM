"""Which named graph of a store holds each CGMES profile, and each vocabulary.

A store that keeps the grid's state as a central graph often gives every
profile a graph of its own (``cgmes:model:EQ``, ``cgmes:model:SSH``…) and every
vocabulary another (``cgmes:schema:EQ``…). A :class:`GraphLayout` says so: which
graphs a query reads, and which graph a value is written to. A store with no
named graphs needs none, and works as it always did.
"""

from __future__ import annotations

from collections.abc import Iterable, Mapping
from typing import Literal

#: The names a store gives its graphs by the convention LazyCIM recognises.
MODEL_PREFIX = "cgmes:model:"
SCHEMA_PREFIX = "cgmes:schema:"

Role = Literal["data", "schema"]


class NamedGraphWarning(UserWarning):
    """A repository with no graph layout writes to a store that has named graphs.

    Its changes go to the default graph, so an edited value stays in the named
    graph that held it, beside the new one.
    """

    def __init__(self, graph: str) -> None:
        self.graph = graph
        super().__init__(
            f"This store keeps data in named graphs (such as {graph}), but this "
            "repository has no graph layout, so its changes go to the default "
            "graph and an edited value stays where it was. Pass graphs='discover' "
            "or a layout to CIMRepository to read and write the named graphs."
        )


class UnownedPredicateError(LookupError):
    """A new value whose predicate no profile's graph owns, with nowhere set for it.

    Attributes
    ----------
    predicate : str
        The predicate of the value.
    graphs : tuple[str, ...]
        The data graphs it could have been written to.
    """

    def __init__(self, predicate: str, graphs: Iterable[str]) -> None:
        self.predicate = predicate
        self.graphs = tuple(graphs)
        super().__init__(
            f"No profile's graph owns {predicate}, so there is no graph to write "
            f"it to; the store's data graphs are {', '.join(self.graphs)}. Pass "
            "unowned=<graph IRI> in the graph layout to write such values there."
        )


class GraphLayout:
    """The named graphs that hold a store's data and its vocabularies.

    Parameters
    ----------
    model : Mapping[str, str]
        Profile keyword (``"EQ"``, ``"SSH"``…) to the graph that holds its data.
    schema : Mapping[str, str] | None
        Profile keyword to the graph that holds its vocabulary. Without any, the
        vocabulary is read from the data graphs.
    unowned : str | None
        The graph a new value goes to when no profile owns its predicate;
        without one, writing such a value is an :class:`UnownedPredicateError`.

    Raises
    ------
    ValueError
        With no data graph, or when a schema graph is also a data graph or the
        unowned one: a vocabulary is never written to.
    """

    def __init__(
        self,
        model: Mapping[str, str],
        schema: Mapping[str, str] | None = None,
        unowned: str | None = None,
    ) -> None:
        if not model:
            raise ValueError("A graph layout needs at least one model (data) graph")
        self._model = dict(sorted(model.items()))
        self._schema = dict(sorted((schema or {}).items()))
        self._unowned = unowned
        schema_graphs = set(self._schema.values())
        written = (set(self._model.values()) | {unowned}) & schema_graphs
        if written:
            raise ValueError(
                f"{', '.join(sorted(written))} is a schema graph, which is never "
                "written to; it cannot also hold data"
            )

    @classmethod
    def from_graph_names(cls, names: Iterable[str]) -> GraphLayout:
        """The layout the names of a store's graphs spell, by the convention.

        ``cgmes:model:<keyword>`` holds a profile's data and
        ``cgmes:schema:<keyword>`` its vocabulary; any other name is ignored.
        """
        model: dict[str, str] = {}
        schema: dict[str, str] = {}
        for name in names:
            for prefix, found in ((MODEL_PREFIX, model), (SCHEMA_PREFIX, schema)):
                keyword = name[len(prefix) :] if name.startswith(prefix) else ""
                if keyword:
                    found[keyword] = name
        return cls(model, schema)

    @property
    def model(self) -> dict[str, str]:
        """Profile keyword to its data graph."""
        return dict(self._model)

    @property
    def schema(self) -> dict[str, str]:
        """Profile keyword to its vocabulary graph."""
        return dict(self._schema)

    @property
    def unowned(self) -> str | None:
        """The graph for values no profile owns, if any."""
        return self._unowned

    @property
    def data_graphs(self) -> tuple[str, ...]:
        """Every graph that holds data, sorted."""
        return tuple(sorted(set(self._model.values())))

    @property
    def schema_graphs(self) -> tuple[str, ...]:
        """Every graph that holds a vocabulary, sorted."""
        return tuple(sorted(set(self._schema.values())))

    def validate_reserved(self, namespace: str) -> None:
        """Refuse a layout with a graph inside a namespace LazyCIM writes itself.

        Parameters
        ----------
        namespace : str
            The history namespace.

        Raises
        ------
        ValueError
            Naming the first graph, in sorted order, of the data, schema and
            unowned graphs that starts with `namespace`.
        """
        graphs = {*self.data_graphs, *self.schema_graphs}
        if self._unowned is not None:
            graphs.add(self._unowned)
        for graph in sorted(graphs):
            if graph.startswith(namespace):
                raise ValueError(
                    f"{graph} is inside the history namespace {namespace}, which "
                    "LazyCIM reserves for its own graphs"
                )

    def dataset(self, role: Role) -> str:
        """The dataset clause a query of `role` reads: ``FROM`` and ``FROM NAMED``.

        ``FROM`` makes the graphs the query's default graph; ``FROM NAMED``
        keeps each reachable by ``GRAPH ?g``, which a query that asks where a
        value lives needs (without it the dataset has no named graph at all).
        A layout with no vocabulary graph reads the vocabulary from the data.
        """
        graphs = self.schema_graphs if role == "schema" else ()
        graphs = graphs or self.data_graphs
        return "".join(f"FROM <{g}>\n" for g in graphs) + "".join(
            f"FROM NAMED <{g}>\n" for g in graphs
        )

    def write_target(self, keyword: str | None, *, predicate: str) -> str:
        """The graph a new value of `predicate` goes to, owned by profile `keyword`.

        Raises
        ------
        UnownedPredicateError
            When no data graph is the profile's and there is no unowned graph.
        """
        graph = self._model.get(keyword) if keyword else None
        if graph is not None:
            return graph
        if self._unowned is not None:
            return self._unowned
        raise UnownedPredicateError(predicate, self.data_graphs)

    def __eq__(self, other: object) -> bool:
        if not isinstance(other, GraphLayout):
            return NotImplemented
        return (self._model, self._schema, self._unowned) == (
            other._model,
            other._schema,
            other._unowned,
        )

    def __hash__(self) -> int:
        return hash(
            (tuple(self._model.items()), tuple(self._schema.items()), self._unowned)
        )

    def __repr__(self) -> str:
        return (
            f"GraphLayout(model={self._model!r}, schema={self._schema!r}, "
            f"unowned={self._unowned!r})"
        )


__all__ = ["GraphLayout", "NamedGraphWarning", "UnownedPredicateError"]
