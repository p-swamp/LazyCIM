"""Splits a full mutation run over CI jobs of roughly equal cost.

A full run costs about 90 CPU-hours, so the weekly run is a matrix of jobs. Each
job gets the modules (or, for a module dearer than one job, the functions) whose
recorded CPU adds up to at most the budget. The costs come from timings.tsv, which
tests/conftest.py writes while mutmut runs; ``costs`` turns it into a small JSON
table that is kept in the repository.

    python scripts/mutation_plan.py costs timings.tsv > scripts/mutation_cost.json
    python scripts/mutation_plan.py matrix scripts/mutation_cost.json BUDGET MODULE...

Only the standard library, so a CI job can run it before anything is installed.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from pathlib import Path
from typing import Any

# lazycim.backends._sparql.xǁSparqlRenderǁupdate__mutmut_4 -> lazycim.backends._sparql
_MODULE = re.compile(r"^(?P<module>.+?)\.x[_ǁ]")
_NUMBER = re.compile(r"__mutmut_\d+$")

# What a module missing from the table is assumed to cost, in CPU-seconds.
DEFAULT_COST = 1800.0


def module_of(mutant: str) -> str:
    """The dotted module a mutant belongs to."""
    match = _MODULE.match(mutant)
    return match["module"] if match else mutant


def function_key(mutant: str) -> str:
    """The mutant's name without its number, shared by every mutant of a function."""
    return _NUMBER.sub("", mutant)


def build_costs(timing_lines: Iterable[str], heavy: float) -> dict[str, Any]:
    """CPU-seconds per module, and per function for each module dearer than ``heavy``.

    A mutant that was run more than once counts its last run.
    """
    last: dict[str, float] = {}
    for line in timing_lines:
        mutant, _, rest = line.partition("\t")
        if rest:
            last[mutant] = float(rest.split("\t", 1)[0])
    modules: dict[str, float] = {}
    for mutant, cpu in last.items():
        modules[module_of(mutant)] = modules.get(module_of(mutant), 0.0) + cpu
    functions: dict[str, dict[str, float]] = {}
    for mutant, cpu in last.items():
        module = module_of(mutant)
        if modules[module] > heavy:
            by_function = functions.setdefault(module, {})
            by_function[function_key(mutant)] = (
                by_function.get(function_key(mutant), 0.0) + cpu
            )
    return {"modules": modules, "functions": functions}


def _units(
    costs: Mapping[str, Any], modules: Sequence[str], budget: float, default: float
) -> list[tuple[float, str]]:
    """The pieces to pack: whole modules, or the functions of a module over budget."""
    units: list[tuple[float, str]] = []
    for module in modules:
        cost = costs["modules"].get(module, default)
        by_function = costs["functions"].get(module)
        if cost > budget and by_function:
            units += [(c, f"{f}__mutmut_*") for f, c in by_function.items()]
        else:
            units.append((cost, f"{module}.x*"))
    return units


def balance(
    costs: Mapping[str, Any],
    modules: Sequence[str],
    budget: float,
    default: float = DEFAULT_COST,
) -> list[list[str]]:
    """Mutmut patterns grouped into jobs of at most ``budget`` CPU-seconds each.

    First-fit decreasing, so the heaviest pieces are placed first. A piece dearer
    than the budget gets a job of its own.
    """
    if budget <= 0:
        raise ValueError(f"the budget must be positive, not {budget}")
    bins: list[tuple[float, list[str]]] = []
    for cost, glob in sorted(
        _units(costs, modules, budget, default), key=lambda u: (-u[0], u[1])
    ):
        for index, (used, globs) in enumerate(bins):
            if used + cost <= budget:
                bins[index] = (used + cost, [*globs, glob])
                break
        else:
            bins.append((cost, [glob]))
    return [sorted(globs) for _, globs in bins]


def merge_meta(metas: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Join the ``.meta`` files several jobs wrote for one module.

    Jobs that split a module by function each know the verdicts of their own
    functions and ``None`` for the rest, so a verdict beats ``None`` and, where
    both judged a mutant, the later file wins.
    """
    merged: dict[str, Any] = {}
    for meta in metas:
        for field, value in meta.items():
            if not isinstance(value, dict):
                merged.setdefault(field, value)
                continue
            into = merged.setdefault(field, {})
            for key, item in value.items():
                if item is not None or key not in into:
                    into[key] = item
    return merged


def merge(groups: Sequence[Mapping[str, Any]]) -> dict[str, Any]:
    """Combine the results the jobs uploaded.

    A group is ``{"stats": mutmut's cicd stats, "results": the lines of
    `mutmut results`, "capped": mutants judged by a capped set of tests,
    "confirmed": capped mutants that were rerun without the cap}``.
    """
    stats: dict[str, int] = {}
    not_killed: dict[str, str] = {}
    capped: set[str] = set()
    confirmed: set[str] = set()
    for group in groups:
        for outcome, count in group["stats"].items():
            stats[outcome] = stats.get(outcome, 0) + count
        for line in group["results"]:
            name, sep, status = line.strip().partition(": ")
            if sep and status != "not checked":
                not_killed[name] = status
        capped.update(group["capped"])
        confirmed.update(group["confirmed"])
    survivors = {name for name, status in not_killed.items() if status == "survived"}
    return {
        "stats": stats,
        "not_killed": not_killed,
        "unconfirmed": survivors & capped - confirmed,
    }


def render_report(
    merged: Mapping[str, Any], *, scope: str, run_url: str, limit: int = 60_000
) -> str:
    """The pull-request comment. GitHub rejects comments over 65,536 characters."""
    out = ["<!-- mutmut-report -->", "## Mutation testing", ""]
    stats = merged["stats"]
    if not stats:
        out.append(
            "No mutated module changed in this pull request, so no mutants were run."
        )
        return "\n".join(out) + "\n"
    out += [f"Scope: {scope}.", ""]
    checked = {k: v for k, v in stats.items() if k != "total" and v}
    caught = stats.get("killed", 0) + stats.get("timeout", 0)
    tested = sum(checked.values()) - stats.get("skipped", 0)
    if tested:
        out += [
            f"**Score: {caught / tested:.1%}** ({caught} of {tested} mutants caught)",
            "",
        ]
    out += ["| Outcome | Mutants |", "| --- | ---: |"]
    out += [
        f"| {outcome.replace('_', ' ')} | {count} |"
        for outcome, count in checked.items()
    ]
    unconfirmed = merged["unconfirmed"]
    lines = [
        f"{name}: {status}"
        + (
            " (unconfirmed, judged by a capped set of tests)"
            if name in unconfirmed
            else ""
        )
        for name, status in sorted(merged["not_killed"].items())
    ]
    if lines:
        body = "\n".join(lines)
        if len(body) > limit:
            body = body[:limit].rsplit("\n", 1)[0]
            body += "\n... truncated; the full list is in the run's artifacts"
        out += ["", f"<details><summary>Not killed ({len(lines)})</summary>", ""]
        out += ["```", body, "```", "</details>"]
    out += ["", f"Inspect one locally with `mutmut show <name>`. [Run]({run_url})"]
    return "\n".join(out) + "\n"


def _main(argv: Sequence[str]) -> int:
    command, *args = argv
    if command == "costs":
        lines = Path(args[0]).read_text(encoding="utf-8").splitlines()
        heavy = float(args[1]) if len(args) > 1 else 3 * 3600.0
        costs = build_costs(lines, heavy)
        costs = {
            "modules": {m: round(c) for m, c in sorted(costs["modules"].items())},
            "functions": {
                m: {f: round(c) for f, c in sorted(fs.items())}
                for m, fs in sorted(costs["functions"].items())
            },
        }
        print(json.dumps(costs, ensure_ascii=False, indent=1))
        return 0
    if command == "matrix":
        costs = json.loads(Path(args[0]).read_text(encoding="utf-8"))
        groups = balance(costs, args[2:], float(args[1]))
        print(
            json.dumps(
                [
                    {"name": f"group-{i + 1:02d}", "globs": " ".join(g)}
                    for i, g in enumerate(groups)
                ],
                ensure_ascii=False,
            )
        )
        return 0
    if command == "report":
        scope, run_url, root = args
        groups = [
            _read_group(path) for path in sorted(Path(root).iterdir()) if path.is_dir()
        ]
        print(render_report(merge(groups), scope=scope, run_url=run_url), end="")
        return 0
    if command == "combine":
        root, out = map(Path, args)
        _combine(sorted(p for p in root.iterdir() if p.is_dir()), out)
        return 0
    print(__doc__, file=sys.stderr)
    return 2


def _combine(group_dirs: Sequence[Path], out: Path) -> None:
    """One folder holding what the next run restores: the merged ``.meta`` files,
    the stats file, and the lists of capped mutants and their killers."""
    metas: dict[Path, list[dict[str, Any]]] = {}
    for group in group_dirs:
        for file in sorted(group.glob("src/**/*.meta")):
            metas.setdefault(file.relative_to(group), []).append(
                json.loads(file.read_text(encoding="utf-8"))
            )
    for relative, found in metas.items():
        target = out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(merge_meta(found), indent=4), encoding="utf-8")
    for name in ("capped.txt", "killers.tsv"):
        lines: set[str] = set()
        for group in group_dirs:
            if (group / name).exists():
                lines.update((group / name).read_text(encoding="utf-8").splitlines())
        if lines:
            (out / name).write_text("\n".join(sorted(lines)) + "\n", encoding="utf-8")
    for group in group_dirs:
        if (group / "mutmut-stats.json").exists():
            (out / "mutmut-stats.json").write_bytes(
                (group / "mutmut-stats.json").read_bytes()
            )
            break


def _read_group(path: Path) -> dict[str, Any]:
    """One job's uploaded files; any of them may be missing if the job failed."""

    def lines(name: str) -> list[str]:
        file = path / name
        return file.read_text(encoding="utf-8").splitlines() if file.exists() else []

    stats = path / "mutmut-cicd-stats.json"
    return {
        "stats": json.loads(stats.read_text(encoding="utf-8"))
        if stats.exists()
        else {},
        "results": lines("survivors.txt"),
        "capped": lines("capped.txt"),
        "confirmed": lines("confirmed.txt"),
    }


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
