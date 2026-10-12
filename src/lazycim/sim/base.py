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
from dataclasses import dataclass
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

    def build(self) -> SimModel:
        """The model for the graph as it is now.

        Raises
        ------
        SimExportError
            When :meth:`convert` reported any problem. :attr:`sim` is then
            ``None``.
        """
        self._problems = []
        self.sim = None

        sim = self.convert()
        if self._problems:
            raise SimExportError(self.name, self._problems)

        self.sim = sim
        return sim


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
