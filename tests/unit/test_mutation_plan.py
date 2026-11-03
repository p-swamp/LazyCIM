"""How the weekly mutation run is split over CI jobs.

A full run costs about 90 CPU-hours, so scripts/mutation_plan.py packs the modules
into groups of roughly equal recorded cost, one CI job each, splitting a module
that is dearer than one job by function. The script is plain stdlib and is loaded
by path, because scripts/ is not a package.
"""

from __future__ import annotations

import importlib.util
from pathlib import Path

import pytest

_PATH = Path(__file__).resolve().parents[2] / "scripts" / "mutation_plan.py"
_spec = importlib.util.spec_from_file_location("mutation_plan", _PATH)
assert _spec is not None and _spec.loader is not None
plan = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(plan)

HOUR = 3600.0


def line(mutant: str, cpu: float) -> str:
    return f"{mutant}\t{cpu:.3f}\t{cpu:.3f}\t10"


def meta(exit_codes, hashes=None, durations=None):
    return {
        "exit_code_by_key": exit_codes,
        "hash_by_function_name": hashes or {},
        "type_check_error_by_key": {},
        "durations_by_key": durations or {},
        "estimated_durations_by_key": {},
    }


class TestFilterMeta:
    """A job's .meta files also hold what it restored, which only the owner may report."""

    def test_only_the_mutants_the_patterns_select_are_kept(self):
        filtered = plan.filter_meta(
            meta(
                {"m.x_a__mutmut_1": 1, "m.x_b__mutmut_1": 0},
                durations={"m.x_a__mutmut_1": 1.0, "m.x_b__mutmut_1": 2.0},
            ),
            ["m.x_a__mutmut_*"],
        )
        assert filtered["exit_code_by_key"] == {"m.x_a__mutmut_1": 1}
        assert filtered["durations_by_key"] == {"m.x_a__mutmut_1": 1.0}

    def test_the_function_hashes_are_kept_whole(self):
        filtered = plan.filter_meta(
            meta({"m.x_a__mutmut_1": 1}, hashes={"x_a": "aa", "x_b": "bb"}),
            ["m.x_a__mutmut_*"],
        )
        assert filtered["hash_by_function_name"] == {"x_a": "aa", "x_b": "bb"}

    def test_a_pattern_for_a_whole_module_keeps_every_mutant(self):
        only = meta({"m.x_a__mutmut_1": 1, "m.xǁCǁb__mutmut_1": 0})
        assert plan.filter_meta(only, ["m.x*"]) == only


class TestModuleOfAPattern:
    def test_a_whole_module_pattern(self):
        assert (
            plan.module_of("lazycim.viz.builder.base.x*") == "lazycim.viz.builder.base"
        )

    def test_a_function_pattern(self):
        assert plan.module_of("lazycim.big.xǁBǁone__mutmut_*") == "lazycim.big"


class TestCombine:
    """The report job merges the jobs' uploads into the folder the next run restores."""

    def write_job(self, root, name, globs, exit_codes, capped=()):
        import json

        job = root / name
        file = job / "src" / "lazycim" / "big.py.meta"
        file.parent.mkdir(parents=True)
        file.write_text(json.dumps(meta(exit_codes)), encoding="utf-8")
        (job / "globs.txt").write_text(globs, encoding="utf-8")
        (job / "capped.txt").write_text("\n".join(capped), encoding="utf-8")

    def test_each_job_owns_only_the_mutants_it_was_asked_to_run(self, tmp_path):
        import json

        # Both jobs restored the same old cache; each reran only its own function.
        self.write_job(
            tmp_path / "jobs",
            "group-01",
            "lazycim.big.x_a__mutmut_*",
            {"lazycim.big.x_a__mutmut_1": 1, "lazycim.big.x_b__mutmut_1": 0},
        )
        self.write_job(
            tmp_path / "jobs",
            "group-02",
            "lazycim.big.x_b__mutmut_*",
            {"lazycim.big.x_a__mutmut_1": 0, "lazycim.big.x_b__mutmut_1": 1},
        )
        result = TestCommandLine().run(
            "combine", str(tmp_path / "jobs"), str(tmp_path / "out")
        )
        assert result.returncode == 0, result.stderr
        merged = json.loads(
            (tmp_path / "out" / "src" / "lazycim" / "big.py.meta").read_text(
                encoding="utf-8"
            )
        )
        assert merged["exit_code_by_key"] == {
            "lazycim.big.x_a__mutmut_1": 1,
            "lazycim.big.x_b__mutmut_1": 1,
        }

    def test_a_module_no_job_was_asked_to_run_is_left_out(self, tmp_path):
        self.write_job(
            tmp_path / "jobs",
            "group-01",
            "lazycim.other.x*",
            {"lazycim.big.x_a__mutmut_1": 1},
        )
        TestCommandLine().run("combine", str(tmp_path / "jobs"), str(tmp_path / "out"))
        assert not (tmp_path / "out" / "src").exists()

    def test_the_capped_lists_are_joined_without_repeats(self, tmp_path):
        self.write_job(
            tmp_path / "jobs", "group-01", "lazycim.big.x*", {}, capped=["a", "b"]
        )
        self.write_job(
            tmp_path / "jobs", "group-02", "lazycim.big.x*", {}, capped=["b", "c"]
        )
        TestCommandLine().run("combine", str(tmp_path / "jobs"), str(tmp_path / "out"))
        lines = (
            (tmp_path / "out" / "capped.txt").read_text(encoding="utf-8").splitlines()
        )
        assert lines == ["a", "b", "c"]


class TestMergeMeta:
    """Two jobs may each judge some functions of one module; both verdicts are kept."""

    def test_a_verdict_one_job_has_and_the_other_lacks_is_kept(self):
        merged = plan.merge_meta(
            [
                meta({"m.x_a__mutmut_1": 1, "m.x_b__mutmut_1": None}),
                meta({"m.x_a__mutmut_1": None, "m.x_b__mutmut_1": 0}),
            ]
        )
        assert merged["exit_code_by_key"] == {
            "m.x_a__mutmut_1": 1,
            "m.x_b__mutmut_1": 0,
        }

    def test_a_mutant_nobody_judged_stays_unjudged(self):
        merged = plan.merge_meta(
            [meta({"m.x_a__mutmut_1": None}), meta({"m.x_a__mutmut_1": None})]
        )
        assert merged["exit_code_by_key"] == {"m.x_a__mutmut_1": None}

    def test_the_later_verdict_wins_when_both_judged_a_mutant(self):
        merged = plan.merge_meta(
            [meta({"m.x_a__mutmut_1": 0}), meta({"m.x_a__mutmut_1": 1})]
        )
        assert merged["exit_code_by_key"] == {"m.x_a__mutmut_1": 1}

    def test_the_function_hashes_and_durations_are_joined(self):
        merged = plan.merge_meta(
            [
                meta({}, hashes={"x_a": "aa"}, durations={"m.x_a__mutmut_1": 1.0}),
                meta({}, hashes={"x_b": "bb"}, durations={"m.x_b__mutmut_1": 2.0}),
            ]
        )
        assert merged["hash_by_function_name"] == {"x_a": "aa", "x_b": "bb"}
        assert merged["durations_by_key"] == {
            "m.x_a__mutmut_1": 1.0,
            "m.x_b__mutmut_1": 2.0,
        }

    def test_a_single_file_comes_back_unchanged(self):
        only = meta({"m.x_a__mutmut_1": 1}, hashes={"x_a": "aa"})
        assert plan.merge_meta([only]) == only


class TestCommandLine:
    """CI calls the script, so the entry point itself is checked."""

    def run(self, *args):
        import subprocess
        import sys

        return subprocess.run(
            [sys.executable, "-I", "-X", "utf8", str(_PATH), *args],
            capture_output=True,
            text=True,
            encoding="utf-8",
            check=False,
        )

    def test_without_a_command_it_explains_itself_and_fails(self):
        result = self.run()
        assert result.returncode == 2
        assert "mutation_plan.py matrix" in result.stderr

    def test_the_matrix_command_prints_one_json_entry_per_job(self, tmp_path):
        import json

        table = tmp_path / "cost.json"
        table.write_text(
            json.dumps(
                {"modules": {"lazycim.a": 100, "lazycim.b": 100}, "functions": {}}
            ),
            encoding="utf-8",
        )
        result = self.run("matrix", str(table), "150", "lazycim.a", "lazycim.b")
        assert result.returncode == 0
        assert json.loads(result.stdout) == [
            {"name": "group-01", "globs": "lazycim.a.x*"},
            {"name": "group-02", "globs": "lazycim.b.x*"},
        ]


class TestPending:
    """mutmut skips a cached verdict only when asked for no names, so the jobs name
    exactly the functions that still have an unjudged mutant."""

    def metas(self):
        return [
            meta(
                {
                    "lazycim.q.x_a__mutmut_1": 1,
                    "lazycim.q.x_a__mutmut_2": None,
                    "lazycim.q.xǁCǁb__mutmut_1": 0,
                    "lazycim.q.xǁCǁc__mutmut_1": None,
                    "lazycim.q.xǁCǁc__mutmut_2": None,
                    "lazycim.other.x_d__mutmut_1": None,
                }
            )
        ]

    def test_a_function_with_an_unjudged_mutant_is_named_once(self):
        assert plan.pending(self.metas(), ["lazycim.q.x*"]) == [
            "lazycim.q.x_a__mutmut_*",
            "lazycim.q.xǁCǁc__mutmut_*",
        ]

    def test_a_function_whose_mutants_are_all_judged_is_left_out(self):
        pending = plan.pending(self.metas(), ["lazycim.q.x*"])
        assert "lazycim.q.xǁCǁb__mutmut_*" not in pending

    def test_only_the_modules_in_scope_are_considered(self):
        assert plan.pending(self.metas(), ["lazycim.other.x*"]) == [
            "lazycim.other.x_d__mutmut_*"
        ]

    def test_nothing_unjudged_gives_nothing_to_run(self):
        assert (
            plan.pending([meta({"lazycim.q.x_a__mutmut_1": 1})], ["lazycim.q.x*"]) == []
        )

    def test_the_command_prints_the_patterns_one_per_line(self, tmp_path):
        import json

        file = tmp_path / "src" / "lazycim" / "q.py.meta"
        file.parent.mkdir(parents=True)
        file.write_text(json.dumps(self.metas()[0]), encoding="utf-8")
        result = TestCommandLine().run("pending", str(tmp_path), "lazycim.q.x*")
        assert result.stdout.splitlines() == [
            "lazycim.q.x_a__mutmut_*",
            "lazycim.q.xǁCǁc__mutmut_*",
        ]


class TestSummarize:
    """The outcome of a run, read from the merged .meta files rather than from mutmut."""

    def metas(self):
        return [
            meta({"lazycim.q.x_a__mutmut_1": 1, "lazycim.q.x_a__mutmut_2": 0}),
            meta({"lazycim.c.x_b__mutmut_1": 36, "lazycim.c.x_b__mutmut_2": None}),
        ]

    def test_each_exit_code_is_counted_under_its_status(self):
        stats = plan.summarize(self.metas(), ["lazycim.q.x*", "lazycim.c.x*"])["stats"]
        assert (stats["killed"], stats["survived"], stats["timeout"]) == (1, 1, 1)

    def test_a_mutant_nobody_has_judged_is_not_counted_as_tested(self):
        stats = plan.summarize(self.metas(), ["lazycim.c.x*"])["stats"]
        assert stats["total"] == 2
        assert sum(v for k, v in stats.items() if k != "total") == 1

    def test_only_the_mutants_in_scope_are_counted(self):
        summary = plan.summarize(self.metas(), ["lazycim.q.x*"])
        assert summary["stats"]["total"] == 2
        assert summary["stats"]["timeout"] == 0

    def test_the_mutants_that_were_not_killed_are_named_with_their_status(self):
        summary = plan.summarize(self.metas(), ["lazycim.q.x*", "lazycim.c.x*"])
        assert summary["not_killed"] == {
            "lazycim.q.x_a__mutmut_2": "survived",
            "lazycim.c.x_b__mutmut_1": "timeout",
        }

    def test_an_exit_code_mutmut_does_not_know_is_suspicious(self):
        summary = plan.summarize([meta({"m.x_a__mutmut_1": 77})], ["m.x*"])
        assert summary["not_killed"] == {"m.x_a__mutmut_1": "suspicious"}

    def test_a_function_pattern_selects_only_that_functions_mutants(self):
        summary = plan.summarize(
            [meta({"m.x_a__mutmut_1": 0, "m.x_b__mutmut_1": 0})], ["m.x_a__mutmut_*"]
        )
        assert summary["not_killed"] == {"m.x_a__mutmut_1": "survived"}


class TestUnconfirmed:
    def test_a_capped_survivor_nobody_confirmed_is_unconfirmed(self):
        not_killed = {
            "q.x_a__mutmut_1": "survived",
            "q.x_b__mutmut_2": "survived",
            "q.x_c__mutmut_3": "survived",
        }
        result = plan.unconfirmed(
            not_killed,
            capped=["q.x_a__mutmut_1", "q.x_b__mutmut_2"],
            confirmed=["q.x_b__mutmut_2"],
        )
        assert result == {"q.x_a__mutmut_1"}

    def test_a_capped_mutant_that_was_killed_is_not_unconfirmed(self):
        assert plan.unconfirmed({}, capped=["q.x_a__mutmut_1"], confirmed=[]) == set()

    def test_a_timeout_is_not_a_survivor(self):
        not_killed = {"q.x_a__mutmut_1": "timeout"}
        assert (
            plan.unconfirmed(not_killed, capped=["q.x_a__mutmut_1"], confirmed=[])
            == set()
        )


def summary(killed=0, survived=0, timeout=0, not_killed=(), unconfirmed=()):
    return {
        "stats": {
            "killed": killed,
            "survived": survived,
            "timeout": timeout,
            "skipped": 0,
            "total": killed + survived + timeout,
        },
        "not_killed": dict(not_killed),
        "unconfirmed": set(unconfirmed),
    }


class TestRenderReport:
    def render(self, merged, **kwargs):
        return plan.render_report(
            merged, scope="`lazycim.q.x*`", run_url="https://example/run/1", **kwargs
        )

    def test_it_starts_with_the_marker_the_comment_is_found_by(self):
        assert self.render(summary(killed=9, survived=1)).startswith(
            "<!-- mutmut-report -->"
        )

    def test_the_score_counts_timeouts_as_caught(self):
        report = self.render(summary(killed=8, survived=1, timeout=1))
        assert "**Score: 90.0%** (9 of 10 mutants caught)" in report

    def test_the_unconfirmed_survivors_are_marked(self):
        report = self.render(
            summary(
                survived=2,
                not_killed={
                    "lazycim.q.x_a__mutmut_1": "survived",
                    "lazycim.q.x_b__mutmut_2": "survived",
                },
                unconfirmed={"lazycim.q.x_a__mutmut_1"},
            )
        )
        assert (
            "lazycim.q.x_a__mutmut_1: survived (unconfirmed, judged by a capped set of tests)"
            in report
        )
        assert "lazycim.q.x_b__mutmut_2: survived\n" in report

    def test_a_long_list_is_cut_to_fit_a_github_comment(self):
        not_killed = {f"lazycim.q.x_a__mutmut_{i}": "survived" for i in range(2000)}
        report = self.render(summary(survived=2000, not_killed=not_killed), limit=5_000)
        assert len(report) < 7_000
        assert "truncated" in report

    def test_nothing_in_scope_says_nothing_was_run(self):
        report = plan.render_report(
            summary(), scope="", run_url="https://example/run/1"
        )
        assert "No mutated module changed" in report


class TestMutationTestSelection:
    """mutmut judges mutants by the unit tier, minus tests that only slow it down."""

    ROOT = Path(__file__).resolve().parents[2]
    DOCSTRING_TEST = (
        "tests/unit/viz/test_package.py::test_the_docstring_examples_are_accurate"
    )

    def selection(self) -> list[str]:
        import tomllib

        config = tomllib.loads(
            (self.ROOT / "pyproject.toml").read_text(encoding="utf-8")
        )
        return config["tool"]["mutmut"]["pytest_add_cli_args_test_selection"]

    def test_the_docstring_examples_are_not_among_the_tests_that_judge_a_mutant(self):
        assert f"--deselect={self.DOCSTRING_TEST}" in self.selection()

    def test_the_tests_of_this_file_do_not_judge_a_mutant(self):
        # They read scripts/ and pyproject.toml, which mutmut's copy of the tree
        # lacks, so they fail there and mutmut would stop at its clean run.
        assert "--ignore=tests/unit/test_mutation_plan.py" in self.selection()

    def test_the_mutation_extra_keeps_pytest_below_the_release_that_broke_mutmut(self):
        # pytest 9.2 removed Node._nodeid, which mutmut 3.8.0's stats plugin reads
        # when the first test finishes, so every job failed to "collect stats".
        import tomllib

        config = tomllib.loads(
            (self.ROOT / "pyproject.toml").read_text(encoding="utf-8")
        )
        requirements = config["project"]["optional-dependencies"]["mutation"]
        assert "pytest<9.2" in [r.replace(" ", "") for r in requirements]

    def test_the_test_it_names_still_exists(self):
        path, _, name = self.DOCSTRING_TEST.partition("::")
        assert f"def {name}(" in (self.ROOT / path).read_text(encoding="utf-8")


class TestBuildCosts:
    def test_the_cpu_of_a_modules_mutants_is_summed(self):
        costs = plan.build_costs(
            [
                line("lazycim.query.x_a__mutmut_1", 2.0),
                line("lazycim.query.xǁQǁb__mutmut_3", 3.0),
                line("lazycim.cache.x_c__mutmut_1", 5.0),
            ],
            heavy=1e9,
        )
        assert costs["modules"] == {"lazycim.query": 5.0, "lazycim.cache": 5.0}

    def test_a_mutant_run_twice_counts_its_last_run(self):
        costs = plan.build_costs(
            [
                line("lazycim.query.x_a__mutmut_1", 2.0),
                line("lazycim.query.x_a__mutmut_1", 7.0),
            ],
            heavy=1e9,
        )
        assert costs["modules"] == {"lazycim.query": 7.0}

    def test_only_a_heavy_module_gets_its_functions_costed(self):
        costs = plan.build_costs(
            [
                line("lazycim.big.x_a__mutmut_1", 60.0),
                line("lazycim.big.x_a__mutmut_2", 40.0),
                line("lazycim.big.x_b__mutmut_1", 30.0),
                line("lazycim.small.x_c__mutmut_1", 5.0),
            ],
            heavy=100.0,
        )
        assert costs["functions"] == {
            "lazycim.big": {"lazycim.big.x_a": 100.0, "lazycim.big.x_b": 30.0}
        }


COSTS = {
    "modules": {
        "lazycim.a": 1 * HOUR,
        "lazycim.b": 1 * HOUR,
        "lazycim.c": 2 * HOUR,
        "lazycim.d": 1 * HOUR,
        "lazycim.big": 5 * HOUR,
    },
    "functions": {
        "lazycim.big": {
            "lazycim.big.xǁBǁone": 2 * HOUR,
            "lazycim.big.xǁBǁtwo": 2 * HOUR,
            "lazycim.big.x_three": 1 * HOUR,
        }
    },
}


def cost_of(group: list[str], costs=COSTS) -> float:
    total = 0.0
    for glob in group:
        module = glob.removesuffix(".x*")
        if module in costs["modules"]:
            total += costs["modules"][module]
            continue
        function = glob.removesuffix("__mutmut_*")
        for functions in costs["functions"].values():
            total += functions.get(function, 0.0)
    return total


class TestBalance:
    def test_small_modules_share_a_job_up_to_the_budget(self):
        groups = plan.balance(COSTS, ["lazycim.a", "lazycim.b", "lazycim.d"], 3 * HOUR)
        assert len(groups) == 1
        assert sorted(groups[0]) == ["lazycim.a.x*", "lazycim.b.x*", "lazycim.d.x*"]

    def test_no_job_is_over_the_budget(self):
        groups = plan.balance(COSTS, list(COSTS["modules"]), 3 * HOUR)
        assert all(cost_of(g) <= 3 * HOUR for g in groups)

    def test_a_module_dearer_than_a_job_is_split_by_function(self):
        groups = plan.balance(COSTS, ["lazycim.big"], 3 * HOUR)
        assert len(groups) >= 2
        flat = sorted(glob for group in groups for glob in group)
        assert flat == sorted(
            [
                "lazycim.big.xǁBǁone__mutmut_*",
                "lazycim.big.xǁBǁtwo__mutmut_*",
                "lazycim.big.x_three__mutmut_*",
            ]
        )

    def test_every_requested_module_is_run_exactly_once(self):
        modules = ["lazycim.a", "lazycim.b", "lazycim.c", "lazycim.d"]
        groups = plan.balance(COSTS, modules, 2 * HOUR)
        flat = sorted(glob for group in groups for glob in group)
        assert flat == sorted(f"{m}.x*" for m in modules)

    def test_a_module_not_in_the_table_costs_the_default(self):
        groups = plan.balance(
            COSTS, ["lazycim.new", "lazycim.other"], 1 * HOUR, default=0.6 * HOUR
        )
        assert len(groups) == 2

    def test_a_heavy_module_without_function_costs_runs_whole_in_its_own_job(self):
        costs = {
            "modules": {"lazycim.big": 9 * HOUR, "lazycim.a": 1 * HOUR},
            "functions": {},
        }
        groups = plan.balance(costs, ["lazycim.big", "lazycim.a"], 3 * HOUR)
        assert ["lazycim.big.x*"] in groups

    def test_the_result_does_not_depend_on_the_order_given(self):
        modules = ["lazycim.a", "lazycim.b", "lazycim.c", "lazycim.d", "lazycim.big"]
        assert plan.balance(COSTS, modules, 3 * HOUR) == plan.balance(
            COSTS, modules[::-1], 3 * HOUR
        )

    def test_nothing_to_run_gives_no_jobs(self):
        assert plan.balance(COSTS, [], 3 * HOUR) == []

    @pytest.mark.parametrize("budget", [0, -1])
    def test_a_budget_that_is_not_positive_is_rejected(self, budget):
        with pytest.raises(ValueError, match=r"budget"):
            plan.balance(COSTS, ["lazycim.a"], budget)
