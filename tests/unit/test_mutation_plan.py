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


def group(killed=0, survived=0, timeout=0, results=(), capped=(), confirmed=()):
    return {
        "stats": {
            "killed": killed,
            "survived": survived,
            "timeout": timeout,
            "skipped": 0,
            "total": 999,
        },
        "results": [f"    {name}: {status}" for name, status in results],
        "capped": list(capped),
        "confirmed": list(confirmed),
    }


def meta(exit_codes, hashes=None, durations=None):
    return {
        "exit_code_by_key": exit_codes,
        "hash_by_function_name": hashes or {},
        "type_check_error_by_key": {},
        "durations_by_key": durations or {},
        "estimated_durations_by_key": {},
    }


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


class TestMerge:
    def test_the_outcomes_of_every_group_are_added(self):
        merged = plan.merge([group(killed=8, survived=2), group(killed=5, timeout=1)])
        assert merged["stats"]["killed"] == 13
        assert merged["stats"]["survived"] == 2
        assert merged["stats"]["timeout"] == 1

    def test_the_survivors_come_from_the_results_lines(self):
        merged = plan.merge(
            [
                group(
                    results=[
                        ("lazycim.q.x_a__mutmut_1", "survived"),
                        ("lazycim.q.x_b__mutmut_2", "timeout"),
                    ]
                )
            ]
        )
        assert merged["not_killed"] == {
            "lazycim.q.x_a__mutmut_1": "survived",
            "lazycim.q.x_b__mutmut_2": "timeout",
        }

    def test_a_capped_survivor_nobody_confirmed_is_unconfirmed(self):
        merged = plan.merge(
            [
                group(
                    results=[
                        ("lazycim.q.x_a__mutmut_1", "survived"),
                        ("lazycim.q.x_b__mutmut_2", "survived"),
                        ("lazycim.q.x_c__mutmut_3", "survived"),
                    ],
                    capped=["lazycim.q.x_a__mutmut_1", "lazycim.q.x_b__mutmut_2"],
                    confirmed=["lazycim.q.x_b__mutmut_2"],
                )
            ]
        )
        assert merged["unconfirmed"] == {"lazycim.q.x_a__mutmut_1"}

    def test_a_capped_mutant_that_was_killed_is_not_unconfirmed(self):
        merged = plan.merge([group(capped=["lazycim.q.x_a__mutmut_1"])])
        assert merged["unconfirmed"] == set()


class TestRenderReport:
    def render(self, groups, **kwargs):
        return plan.render_report(
            plan.merge(groups),
            scope="`lazycim.q.x*`",
            run_url="https://example/run/1",
            **kwargs,
        )

    def test_it_starts_with_the_marker_the_comment_is_found_by(self):
        assert self.render([group(killed=9, survived=1)]).startswith(
            "<!-- mutmut-report -->"
        )

    def test_the_score_counts_timeouts_as_caught(self):
        report = self.render([group(killed=8, survived=1, timeout=1)])
        assert "**Score: 90.0%** (9 of 10 mutants caught)" in report

    def test_the_survivors_are_listed_by_module_with_the_unconfirmed_marked(self):
        report = self.render(
            [
                group(
                    survived=2,
                    results=[
                        ("lazycim.q.x_a__mutmut_1", "survived"),
                        ("lazycim.q.x_b__mutmut_2", "survived"),
                    ],
                    capped=["lazycim.q.x_a__mutmut_1"],
                )
            ]
        )
        assert (
            "lazycim.q.x_a__mutmut_1: survived (unconfirmed, judged by a capped set of tests)"
            in report
        )
        assert "lazycim.q.x_b__mutmut_2: survived\n" in report

    def test_a_long_list_is_cut_to_fit_a_github_comment(self):
        results = [(f"lazycim.q.x_a__mutmut_{i}", "survived") for i in range(2000)]
        report = self.render([group(survived=2000, results=results)], limit=5_000)
        assert len(report) < 7_000
        assert "truncated" in report

    def test_no_groups_says_nothing_was_run(self):
        report = plan.render_report(
            plan.merge([]), scope="", run_url="https://example/run/1"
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
