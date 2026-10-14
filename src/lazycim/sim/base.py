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

if TYPE_CHECKING:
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
        Whether the model was converted again rather than patched, so a caller
        that keeps a live simulation knows it may need to start over.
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

    A component can also hold tables by name, as TOPS does for generators; the
    component then stands for each of them.
    """
    tables: dict[str, list[list[Any]]] = {}
    for component, value in model.items():
        if isinstance(value, dict):
            value = next(iter(value.values()), None)
        if isinstance(value, list) and value and isinstance(value[0], list):
            tables[component] = value
    return tables


def diff_models(old: SimModel, new: SimModel) -> SimDelta:
    """What differs between two models built the way :class:`SimModel` says.

    Rows are matched by name within a component, columns by the header.
    """
    delta = SimDelta()
    before, after = _tables(old.model), _tables(new.model)

    for component in [*before, *(c for c in after if c not in before)]:
        old_rows = {row[0]: row for row in before.get(component, [[]])[1:]}
        new_rows = {row[0]: row for row in after.get(component, [[]])[1:]}
        delta.removed += [(component, n) for n in old_rows if n not in new_rows]
        delta.added += [(component, n) for n in new_rows if n not in old_rows]
        header = after.get(component, before.get(component))[0]
        for name, row in new_rows.items():
            if name not in old_rows:
                continue
            mrid = new.ids.get(component, {}).get(name)
            delta.changes += [
                RowChange(component, name, mrid, column, was, now)
                for column, was, now in zip(header, old_rows[name], row, strict=False)
                if was != now
            ]

    settings = (k for k in new.model if k not in after and k not in before)
    delta.changes += [
        RowChange("model", "", None, key, old.model.get(key), new.model[key])
        for key in settings
        if old.model.get(key) != new.model[key]
    ]
    return delta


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
        self.sim = self._convert()
        return self.sim

    def refresh(self) -> SimDelta:
        """Bring the model from the last :meth:`build` up to date.

        The model is updated in place, so whatever holds :attr:`sim` sees the
        new values, and the returned :class:`SimDelta` says what moved.
        Targets override this to patch the model without converting it again;
        this version converts, compares and copies.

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
        for kept, fresh in ((self.sim.model, new.model), (self.sim.ids, new.ids)):
            kept.clear()
            kept.update(fresh)
        return delta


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
