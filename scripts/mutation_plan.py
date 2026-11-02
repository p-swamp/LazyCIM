"""Splits a full mutation run over CI jobs of roughly equal cost.

A full run costs about 90 CPU-hours, so the weekly run is a matrix of jobs. Each
job gets the modules (or, for a module dearer than one job, the functions) whose
recorded CPU adds up to at most the budget. The costs come from timings.tsv, which
tests/conftest.py writes while mutmut runs; ``costs`` turns it into a small JSON
table that is kept in the repository.

    python scripts/mutation_plan.py costs timings.tsv > scripts/mutation_cost.json
    python scripts/mutation_plan.py matrix scripts/mutation_cost.json BUDGET MODULE...
    python scripts/mutation_plan.py pending MUTANTS_DIR GLOB...
    python scripts/mutation_plan.py combine JOBS_DIR OUT_DIR
    python scripts/mutation_plan.py report SCOPE RUN_URL OUT_DIR GLOB...

``matrix`` prints the jobs as JSON, in CPU-seconds of budget. ``pending`` prints
the functions in scope that still have an unjudged mutant. ``combine`` merges
what each job uploaded into the folder the next run restores. ``report`` writes
the pull-request comment for the mutants the globs select.

Only the standard library, so a CI job can run it before anything is installed.
"""

from __future__ import annotations

import json
import re
import sys
from collections.abc import Iterable, Mapping, Sequence
from fnmatch import fnmatchcase
from pathlib import Path
from typing import Any

# lazycim.backends._sparql.xǁSparqlRenderǁupdate__mutmut_4 -> lazycim.backends._sparql
_MODULE = re.compile(r"^(?P<module>.+?)\.x[_ǁ*]")
_NUMBER = re.compile(r"__mutmut_\d+$")

# What a module missing from the table is assumed to cost, in CPU-seconds.
DEFAULT_COST = 1800.0


def module_of(mutant: str) -> str:
    """The dotted module a mutant, or a pattern that selects mutants, belongs to."""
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


def filter_meta(meta: Mapping[str, Any], globs: Sequence[str]) -> dict[str, Any]:
    """The part of a ``.meta`` file that the patterns select.

    A job restores the whole cache but reruns only some mutants, so only those are
    its to report; the rest would overwrite another job's newer verdicts.
    """

    def selected(name: str) -> bool:
        return any(fnmatchcase(name, glob) for glob in globs)

    return {
        field: {k: v for k, v in value.items() if selected(k)}
        if isinstance(value, dict) and field != "hash_by_function_name"
        else value
        for field, value in meta.items()
    }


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


# mutmut 3.8.0's status_by_exit_code (mutmut/stats.py); any other code is "suspicious".
STATUS_BY_EXIT_CODE: dict[int | None, str] = {
    1: "killed",
    3: "killed",
    0: "survived",
    5: "no_tests",
    2: "check_was_interrupted_by_user",
    None: "not_checked",
    33: "no_tests",
    34: "skipped",
    35: "suspicious",
    36: "timeout",
    37: "caught_by_type_check",
    -24: "timeout",
    24: "timeout",
    152: "timeout",
    255: "timeout",
    -11: "segfault",
    -9: "segfault",
}


# The order the outcomes appear in the report.
_REPORTED = (
    "killed",
    "survived",
    "timeout",
    "no_tests",
    "skipped",
    "suspicious",
    "segfault",
    "check_was_interrupted_by_user",
    "caught_by_type_check",
)


def summarize(
    metas: Iterable[Mapping[str, Any]], globs: Sequence[str]
) -> dict[str, Any]:
    """What the ``.meta`` files say about the mutants the patterns select.

    Counted here, not by ``mutmut export-cicd-stats``, because the restored cache
    holds every module and a pattern selects only some of them.
    """
    stats = dict.fromkeys(_REPORTED, 0)
    stats["total"] = 0
    not_killed: dict[str, str] = {}
    for meta in metas:
        for name, code in meta["exit_code_by_key"].items():
            if not any(fnmatchcase(name, glob) for glob in globs):
                continue
            stats["total"] += 1
            status = STATUS_BY_EXIT_CODE.get(code, "suspicious")
            if status == "not_checked":
                continue
            stats[status] += 1
            if status != "killed":
                not_killed[name] = status
    return {"stats": stats, "not_killed": not_killed}


def pending(metas: Iterable[Mapping[str, Any]], globs: Sequence[str]) -> list[str]:
    """Patterns for the functions in scope that still have an unjudged mutant.

    ``mutmut run`` skips a cached verdict only when given no names, and then it runs
    every module; given names it reruns them all. So a job names exactly the
    functions that need work, after the mutants were regenerated and the verdicts of
    changed functions reset.
    """
    functions: set[str] = set()
    for meta in metas:
        for name, code in meta["exit_code_by_key"].items():
            if code is None and any(fnmatchcase(name, glob) for glob in globs):
                functions.add(f"{function_key(name)}__mutmut_*")
    return sorted(functions)


def unconfirmed(
    not_killed: Mapping[str, str], capped: Iterable[str], confirmed: Iterable[str]
) -> set[str]:
    """Survivors judged by a capped set of tests that no uncapped rerun has confirmed."""
    survivors = {name for name, status in not_killed.items() if status == "survived"}
    return survivors & set(capped) - set(confirmed)


def render_report(
    merged: Mapping[str, Any], *, scope: str, run_url: str, limit: int = 60_000
) -> str:
    """The pull-request comment. GitHub rejects comments over 65,536 characters."""
    out = ["<!-- mutmut-report -->", "## Mutation testing", ""]
    stats = merged["stats"]
    if not stats.get("total"):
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
    command, *args = argv or ["help"]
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
        scope, run_url, root, *globs = args
        root_path = Path(root)
        metas = [
            json.loads(f.read_text(encoding="utf-8"))
            for f in sorted(root_path.glob("src/**/*.meta"))
        ]
        found = summarize(metas, globs)
        found["unconfirmed"] = unconfirmed(
            found["not_killed"],
            _lines(root_path / "capped.txt"),
            _lines(root_path / "confirmed.txt"),
        )
        print(render_report(found, scope=scope, run_url=run_url), end="")
        return 0
    if command == "pending":
        root, *globs = args
        metas = [
            json.loads(f.read_text(encoding="utf-8"))
            for f in sorted(Path(root).glob("src/**/*.meta"))
        ]
        print("\n".join(pending(metas, globs)))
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
        globs = _lines(group / "globs.txt")
        globs = " ".join(globs).split()
        modules = {module_of(glob) for glob in globs}
        for file in sorted(group.glob("src/**/*.meta")):
            module = ".".join(
                file.relative_to(group / "src").with_suffix("").with_suffix("").parts
            )
            if module.removesuffix(".__init__") not in modules:
                continue
            found = json.loads(file.read_text(encoding="utf-8"))
            metas.setdefault(file.relative_to(group), []).append(
                filter_meta(found, globs)
            )
    for relative, found in metas.items():
        target = out / relative
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(json.dumps(merge_meta(found), indent=4), encoding="utf-8")
    for name in ("capped.txt", "killers.tsv", "confirmed.txt"):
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


def _lines(path: Path) -> list[str]:
    """The lines of a file the jobs may not have written."""
    return path.read_text(encoding="utf-8").splitlines() if path.exists() else []


if __name__ == "__main__":
    raise SystemExit(_main(sys.argv[1:]))
