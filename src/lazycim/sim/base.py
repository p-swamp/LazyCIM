"""The contract every simulator target implements.

A target subclasses :class:`Exporter`, implements :meth:`~Exporter.convert`
and registers under a name::

    @register("tops")
    class TopsExporter(Exporter):
        def convert(self):
            ...
            return SimModel(model, ids)

    sim = get_exporter("tops", repo).build()

Anything in the graph that cannot be mapped is reported with :meth:`~Exporter.fail`
rather than raised on the spot, so one :meth:`~Exporter.build` names every
offender at once.
"""

# SPDX-FileCopyrightText: 2026 Louis Pauchet <louis.pauchet@sintef.no>
# SPDX-License-Identifier: Apache-2.0

from __future__ import annotations

from collections import Counter
from collections.abc import Callable, Iterable
from dataclasses import dataclass, field
from typing import TYPE_CHECKING, Any, ClassVar

from lazycim.frame import refresh_frames

if TYPE_CHECKING:
    import pandas as pd

    from lazycim.frame import LiveFrame
    from lazycim.repository import CIMRepository

#: The registered exporters, by name.
_REGISTRY: dict[str, type[Exporter]] = {}


@dataclass(frozen=True)
class SimModel:
    """A simulator model and where each of its rows came from.

    Attributes
    ----------
    model : dict[str, Any]
        What the simulator reads. Plain data only, so it serialises.
    ids : dict[str, dict[str, str]]
        Per component, the row name to the CIM mRID it was built from.
    """

    model: dict[str, Any]
    ids: dict[str, dict[str, str]]


@dataclass(frozen=True)
class RowChange:
    """One value of a model that differs after a refresh.

    ``component`` is ``"model"`` for a setting of the model itself, such as the
    slack bus, and then ``name`` is empty and ``mrid`` is ``None``.
    """

    component: str
    name: str
    mrid: str | None
    column: str
    old: Any
    new: Any


@dataclass
class SimDelta:
    """What a refresh changed in a :class:`SimModel`.

    Attributes
    ----------
    changes : list[RowChange]
        Values that moved in rows the model already had.
    added, removed : list[tuple[str, str]]
        The ``(component, row name)`` of rows that appeared or went.
    rebuilt : bool
        Whether the structure of the model changed rather than only values, so
        a caller that keeps a live simulation knows it has to start over.
    reason : str | None
        Why it was rebuilt.
    """

    changes: list[RowChange] = field(default_factory=list)
    added: list[tuple[str, str]] = field(default_factory=list)
    removed: list[tuple[str, str]] = field(default_factory=list)
    rebuilt: bool = False
    reason: str | None = None

    def __bool__(self) -> bool:
        return bool(self.changes or self.added or self.removed)


def _tables(model: dict[str, Any]) -> dict[str, list[list[Any]]]:
    """The tables of a model: a header row, then rows that start with their name.

    A component can also hold a table per model, as TOPS does for generators
    and controllers; each is keyed ``component/Model``, so models of one
    component never share a header. Row names are unique across the component,
    which is why :attr:`SimModel.ids` keys them by the component alone.
    """
    tables: dict[str, list[list[Any]]] = {}
    for component, value in model.items():
        if isinstance(value, dict):
            for kind, table in value.items():
                if _is_table(table):
                    tables[f"{component}/{kind}"] = table
        elif _is_table(value):
            tables[component] = value
    return tables


def _is_table(value: Any) -> bool:
    return isinstance(value, list) and bool(value) and isinstance(value[0], list)


def diff_models(old: SimModel, new: SimModel) -> SimDelta:
    """What differs between two models built the way :class:`SimModel` says.

    Rows are matched by name within a table, columns by the header. A table of
    a component that holds one per model is reported as ``component/Model``.
    """
    delta = SimDelta()
    before, after = _tables(old.model), _tables(new.model)
    # A setting is whatever no table stands for, whole components included.
    held = {key.partition("/")[0] for key in (*before, *after)}

    for component in [*before, *(c for c in after if c not in before)]:
        old_rows = {row[0]: row for row in before.get(component, [[]])[1:]}
        new_rows = {row[0]: row for row in after.get(component, [[]])[1:]}
        delta.removed += [(component, n) for n in old_rows if n not in new_rows]
        delta.added += [(component, n) for n in new_rows if n not in old_rows]
        header = after.get(component, before.get(component))[0]
        for name, row in new_rows.items():
            if name not in old_rows:
                continue
            mrid = new.ids.get(component.partition("/")[0], {}).get(name)
            delta.changes += [
                RowChange(component, name, mrid, column, was, now)
                for column, was, now in zip(header, old_rows[name], row, strict=False)
                if was != now
            ]

    settings = (k for k in new.model if k not in held)
    delta.changes += [
        RowChange("model", "", None, key, old.model.get(key), new.model[key])
        for key in settings
        if old.model.get(key) != new.model[key]
    ]
    return delta


class _TableQuery:
    """What ``repo.query(token)`` offers an exporter, answered from a frame."""

    def __init__(self, tables: Tables, token: Any, polymorphic: bool):
        self.tables = tables
        self.token = token
        self.polymorphic = polymorphic

    def to_dataframe(self, **columns: Any) -> pd.DataFrame:
        return self.tables.read(self.token, polymorphic=self.polymorphic, **columns)


class Tables:
    """The tables an exporter reads, each kept as a refreshable frame.

    It stands in for the repository: ``tables.query(token).to_dataframe(...)``
    answers like the repository's, so the helpers that take a repository take
    this too. The first read of a table queries; a later one is answered by the
    frame that holds it, and :meth:`refresh` brings every frame up to date at
    the cost of what the repository's cache policy has expired.
    """

    def __init__(self, repo: CIMRepository):
        self.repo = repo
        self.frames: dict[tuple, LiveFrame] = {}
        self._answers: dict[str, list[dict[str, Any]]] = {}

    def query(self, token: Any, *, polymorphic: bool = True) -> _TableQuery:
        """A query over ``token`` that can only be projected to a table."""
        return _TableQuery(self, token, polymorphic)

    def read(
        self, token: Any, *, polymorphic: bool = True, **columns: Any
    ) -> pd.DataFrame:
        """The table of ``token`` with ``columns``, as ``to_dataframe`` builds it."""
        key = (
            repr(token),
            polymorphic,
            tuple((n, repr(c)) for n, c in columns.items()),
        )
        frame = self.frames.get(key)
        if frame is None:
            query = self.repo.query(token, polymorphic=polymorphic)
            frame = self.frames[key] = query.frame(**columns)
        return frame.df.reset_index(drop=True)

    def _query(self, sparql: str) -> list[dict[str, Any]]:
        """A raw SPARQL query, asked once: only a refresh that looks for members asks again."""
        if sparql not in self._answers:
            self._answers[sparql] = self.repo._query(sparql)
        return self._answers[sparql]

    def refresh(self, *, members: bool = False) -> bool:
        """Refresh every frame; whether any table now differs."""
        if members:
            self._answers.clear()
        deltas = refresh_frames(list(self.frames.values()), members=members)
        return any(bool(delta) for delta in deltas)


class SimExportError(ValueError):
    """The graph holds something the target cannot represent.

    Attributes
    ----------
    problems : list[tuple[str, str]]
        Each offending mRID with what is wrong with it.
    """

    def __init__(self, target: str, problems: list[tuple[str, str]]):
        count = len(problems)
        lines = "".join(f"\n  {mrid}: {why}" for mrid, why in problems)
        noun = "problem" if count == 1 else "problems"
        super().__init__(f"{count} {noun} building the {target} model:{lines}")
        self.problems = problems


class UnexportedEquipmentWarning(UserWarning):
    """The graph holds equipment the target has no row for, and leaves it out.

    The model is still built; turn the warning into an error with
    ``warnings.simplefilter("error", UnexportedEquipmentWarning)``.
    """


class UnknownDefaultWarning(UserWarning):
    """``defaults`` gives a model a parameter the target does not have.

    The parameter is left out and the model is still built; a misspelt one
    keeps its built-in value. Turn the warning into an error with
    ``warnings.simplefilter("error", UnknownDefaultWarning)``.
    """


class Exporter:
    """Reads a :class:`~lazycim.repository.CIMRepository` into a simulator model.

    Parameters
    ----------
    repo : CIMRepository
        The graph to read. Any backend will do.
    **options : Any
        Target-specific settings, kept in :attr:`options`.
    """

    #: Set by :func:`register`.
    name: ClassVar[str] = "exporter"

    def __init__(self, repo: CIMRepository, **options: Any):
        self.repo = repo
        self.options = options
        self.sim: SimModel | None = None
        self.tables = Tables(repo)
        self._problems: list[tuple[str, str]] = []

    def convert(self) -> SimModel:
        """Read the graph into the target's model. Targets implement this."""
        raise NotImplementedError("Exporter.convert")

    def fail(self, mrid: str, why: str) -> None:
        """Record that ``mrid`` cannot be exported; :meth:`build` will raise."""
        self._problems.append((mrid, why))

    def _convert(self) -> SimModel:
        """:meth:`convert`, raising what it reported."""
        self._problems = []
        sim = self.convert()
        if self._problems:
            raise SimExportError(self.name, self._problems)
        return sim

    def build(self) -> SimModel:
        """The model for the graph as it is now.

        Raises
        ------
        SimExportError
            When :meth:`convert` reported any problem. :attr:`sim` is then
            ``None``.
        """
        self.sim = None
        self.tables = Tables(self.repo)
        self.sim = self._convert()
        return self.sim

    def refresh(self, *, members: bool = False) -> SimDelta:
        """Bring the model from the last :meth:`build` up to date.

        The model is updated in place, so whatever holds :attr:`sim` sees the
        new values, and the returned :class:`SimDelta` says what moved.
        Targets override this to patch the model without converting it again;
        this version converts, compares and copies.

        Parameters
        ----------
        members : bool
            Also look for equipment the store gained or lost. Targets that
            read through :attr:`tables` pay one query per table for it; this
            version converts anyway and ignores it.

        Raises
        ------
        RuntimeError
            Before :meth:`build`.
        SimExportError
            When the graph now holds something the target cannot represent.
            The model is left as it was.
        """
        if self.sim is None:
            raise RuntimeError("call build() before refresh()")

        new = self._convert()
        delta = diff_models(self.sim, new)
        delta.rebuilt = True
        delta.reason = "the exporter rebuilds the model to refresh it"
        self._adopt(new)
        return delta

    def _adopt(self, new: SimModel) -> None:
        """Copy ``new`` over :attr:`sim`, so whatever holds it sees the change."""
        assert self.sim is not None
        for kept, fresh in ((self.sim.model, new.model), (self.sim.ids, new.ids)):
            kept.clear()
            kept.update(fresh)


def register(name: str) -> Callable[[type[Exporter]], type[Exporter]]:
    """Class decorator that makes an exporter available as ``name``."""

    def decorate(cls: type[Exporter]) -> type[Exporter]:
        if name in _REGISTRY:
            raise ValueError(f"An exporter named {name!r} already exists")
        cls.name = name
        _REGISTRY[name] = cls
        return cls

    return decorate


def get_exporter(name: str, repo: CIMRepository, **options: Any) -> Exporter:
    """An exporter for ``repo``, by registered name.

    Raises
    ------
    KeyError
        When no exporter has that name.
    """
    try:
        cls = _REGISTRY[name]
    except KeyError:
        known = ", ".join(sorted(_REGISTRY))
        raise KeyError(f'No exporter named "{name}"; known: {known}') from None

    return cls(repo, **options)


def unique_names(mrids: Iterable[str], names: Iterable[str | None]) -> dict[str, str]:
    """A distinct row name for each object: its own name, else its mRID.

    Objects that share a name get a short mRID suffix, so the name still reads.
    """
    named = [(m, str(n).strip() if n else m) for m, n in zip(mrids, names, strict=True)]
    count = Counter(name for _, name in named)

    return {
        mrid: name if count[name] == 1 else f"{name} [{mrid[:8]}]"
        for mrid, name in named
    }


def missing(value: Any) -> bool:
    """Whether a value read from the graph is absent: ``None`` or NaN."""
    return value is None or value != value  # noqa: PLR0124 -- NaN is not equal to itself
