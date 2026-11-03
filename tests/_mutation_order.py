"""Choosing and ordering the tests a mutant is judged by.

mutmut passes pytest the tests that reach a mutated function, as an unordered
set, and stops at the first failure. A mutant the tests miss runs all of them.
The hooks in conftest.py use this module, and only while a mutant is under test:

- the tests that killed other mutants of the same function run first (each kill
  is recorded in ``killers.tsv``), then the tests named after the mutated
  module, then the quickest, so a mutant that is caught is caught early;
- LAZYCIM_MUTATION_CAP=N keeps only the first N of them, which bounds what a
  survivor costs. A mutant only a distant test would catch then looks like a
  survivor, so those mutants are listed in ``capped.txt`` to be run again
  without the cap;
- a test that runs for HANG_SECONDS is interrupted, so a mutant that loops
  forever, or makes every call slow, is caught within seconds rather than at
  mutmut's timeout.
"""

from __future__ import annotations

import contextlib
import json
import re
import signal
from collections import Counter
from collections.abc import Iterator, Mapping, Sequence
from pathlib import Path
from typing import Any, Protocol

# The slowest test the mutants reach takes under two seconds. A mutant that makes
# every call expensive, rather than endless, would otherwise run each test for
# seconds before one fails.
HANG_SECONDS = 10

# mutmut's own phases also set MUTANT_UNDER_TEST, to values that are not names.
_MUTANT = re.compile(r"__mutmut_\d+$")
# lazycim.backends._sparql.xǁSparqlRenderǁupdate__mutmut_4 -> lazycim.backends._sparql
_MODULE = re.compile(r"^(?P<module>.+?)\.x[_ǁ]")
_NUMBER = re.compile(r"__mutmut_\d+$")


class _HasNodeId(Protocol):
    nodeid: str


class MutantHang(BaseException):
    """A test ran for HANG_SECONDS. Not an Exception, so a loop cannot swallow it."""


def mutant_under_test(environ: Mapping[str, str]) -> str | None:
    """The mutant being tested, or None when this is not a mutant run."""
    name = environ.get("MUTANT_UNDER_TEST", "")
    return name if _MUTANT.search(name) else None


def read_cap(environ: Mapping[str, str]) -> int:
    """LAZYCIM_MUTATION_CAP as a test count; 0 when unset, not a number or not positive."""
    value = environ.get("LAZYCIM_MUTATION_CAP", "")
    return int(value) if value.isdecimal() and int(value) > 0 else 0


def target_module(mutant: str) -> str:
    """The dotted module a mutant belongs to."""
    match = _MODULE.match(mutant)
    return match["module"] if match else mutant


def function_key(mutant: str) -> str:
    """The mutant's name without its number, shared by every mutant of a function."""
    return _NUMBER.sub("", mutant)


def _function_parts(mutant: str) -> list[str]:
    """The words of the mutated function's name, without a plural ending."""
    tail = function_key(mutant).removeprefix(target_module(mutant) + ".")
    name = tail.rsplit("ǁ", 1)[-1] if "ǁ" in tail else tail.removeprefix("x_")
    # Without a plural ending: validate_aliases is tested in test_alias_*.py.
    return [w.rstrip("es") for w in name.split("_") if len(w) >= 4]


def _affinity(nodeid: str, mutant: str) -> int:
    """How closely the test's file path is named after the mutant.

    A part of the module's name counts twice, a word of the function's name once.
    """
    path = nodeid.split("::", 1)[0].lower()
    # Without a plural s: lazycim._namespaces is tested in test_namespace_*.py.
    parts = [
        p.lstrip("_").lower().rstrip("s") for p in target_module(mutant).split(".")[1:]
    ]
    in_module = sum(1 for part in parts if part and part in path)
    in_function = sum(1 for word in _function_parts(mutant) if word.lower() in path)
    return 2 * in_module + in_function


def plan(
    nodeids: Sequence[str],
    mutant: str,
    durations: Mapping[str, float],
    cap: int,
    killers: Sequence[str] = (),
) -> tuple[list[str], bool]:
    """The tests to run, in order, and whether the cap cut any of them.

    ``killers`` are the tests that killed other mutants of the same function,
    best first. They run before everything else.
    """
    rank = {nodeid: n for n, nodeid in enumerate(killers)}
    unranked = len(rank)
    ordered = sorted(
        nodeids,
        key=lambda i: (
            rank.get(i, unranked),
            -_affinity(i, mutant),
            durations.get(i, 0.0),
            i,
        ),
    )
    truncated = 0 < cap < len(ordered)
    return (ordered[:cap] if truncated else ordered), truncated


def select[T: _HasNodeId](
    items: Sequence[T],
    mutant: str,
    durations: Mapping[str, float],
    cap: int,
    killers: Sequence[str] = (),
) -> tuple[list[T], list[T], bool]:
    """``plan`` over pytest items: the ones to run, the ones dropped, and whether any were."""
    by_id = {item.nodeid: item for item in items}
    kept_ids, truncated = plan(list(by_id), mutant, durations, cap, killers)
    kept = [by_id[i] for i in kept_ids]
    dropped = [item for item in items if item.nodeid not in set(kept_ids)]
    return kept, dropped, truncated


def load_durations(stats_file: Path) -> dict[str, float]:
    """Test durations from mutmut's stats file; empty when it is missing or unreadable."""
    try:
        stats: Any = json.loads(stats_file.read_text(encoding="utf-8"))
        durations = stats["duration_by_test"]
    except (OSError, ValueError, KeyError, TypeError):
        return {}
    return durations if isinstance(durations, dict) else {}


def record_capped(path: Path, mutant: str) -> None:
    """Note that a mutant was judged by a capped set of tests.

    One short appended line per call, so parallel workers do not interleave.
    """
    with path.open("a", encoding="utf-8") as file:
        file.write(mutant + "\n")


def record_killer(path: Path, mutant: str, nodeid: str) -> None:
    """Note which test failed on a mutant, so its siblings can run it first.

    One short appended line per call, so parallel workers do not interleave.
    """
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{mutant}\t{nodeid}\n")


def load_killers(path: Path) -> dict[str, list[str]]:
    """The recorded killers by function, the most frequent first.

    Empty when the file is missing; a line cut short by a concurrent write is skipped.
    """
    try:
        lines = path.read_text(encoding="utf-8").splitlines()
    except OSError:
        return {}
    counts: dict[str, Counter[str]] = {}
    for line in lines:
        mutant, tab, nodeid = line.partition("\t")
        if tab and nodeid:
            counts.setdefault(function_key(mutant), Counter())[nodeid] += 1
    return {
        function: [nodeid for nodeid, _ in counter.most_common()]
        for function, counter in counts.items()
    }


def record_timing(
    path: Path, mutant: str, *, cpu: float, wall: float, tests: int
) -> None:
    """Note what judging a mutant cost.

    mutmut's fork server records every duration as 0.0, so this is the only
    account of the CPU a run used. One short appended line per call.
    """
    with path.open("a", encoding="utf-8") as file:
        file.write(f"{mutant}\t{cpu:.3f}\t{wall:.3f}\t{tests}\n")


@contextlib.contextmanager
def hang_guard(seconds: float) -> Iterator[None]:
    """Raise MutantHang in the running test if it takes longer than ``seconds``."""

    def interrupt(signum: int, frame: object) -> None:
        raise MutantHang(f"the test ran for more than {seconds} s")

    previous = signal.signal(signal.SIGALRM, interrupt)
    signal.setitimer(signal.ITIMER_REAL, seconds)
    try:
        yield
    finally:
        signal.setitimer(signal.ITIMER_REAL, 0)
        signal.signal(signal.SIGALRM, previous)
