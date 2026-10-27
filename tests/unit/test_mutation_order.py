"""Which tests a mutant is judged by, and in what order.

mutmut hands pytest the tests that reach a mutated function as an unordered set,
and a survivor runs every one of them. Running the likely killers first, and
bounding the set, is what keeps a full run affordable; none of it may apply to an
ordinary pytest run.
"""

from __future__ import annotations

import json
import signal

import pytest

from .._mutation_order import (
    HANG_SECONDS,
    MutantHang,
    hang_guard,
    load_durations,
    mutant_under_test,
    plan,
    read_cap,
    record_capped,
    record_timing,
    select,
    target_module,
)

MUTANT = "lazycim.backends._sparql.xǁSparqlRenderǁupdate__mutmut_4"


class TestMutantUnderTest:
    def test_a_mutant_name_is_returned_whole(self):
        assert mutant_under_test({"MUTANT_UNDER_TEST": MUTANT}) == MUTANT

    @pytest.mark.parametrize("value", ["", "stats", "fail", "mutant_generation"])
    def test_mutmuts_own_phases_are_not_a_mutant(self, value):
        assert mutant_under_test({"MUTANT_UNDER_TEST": value}) is None

    def test_an_ordinary_run_has_no_mutant(self):
        assert mutant_under_test({}) is None


class TestTargetModule:
    @pytest.mark.parametrize(
        ("mutant", "module"),
        [
            (MUTANT, "lazycim.backends._sparql"),
            ("lazycim.query.x_run__mutmut_12", "lazycim.query"),
            (
                "lazycim.viz.builder.base.xǁBuilderǁ__init____mutmut_1",
                "lazycim.viz.builder.base",
            ),
        ],
    )
    def test_the_module_comes_before_the_mangled_function(self, mutant, module):
        assert target_module(mutant) == module


IDS = [
    "tests/unit/test_zeta.py::test_slow",
    "tests/unit/test_backends_sparql.py::test_b",
    "tests/unit/test_backends_oxigraph.py::test_c",
    "tests/unit/test_sparql.py::test_a",
    "tests/unit/test_zeta.py::test_quick",
]


class TestPlan:
    def test_tests_named_after_the_module_come_first(self):
        kept, _ = plan(IDS, MUTANT, {}, 0)
        assert kept[0] == "tests/unit/test_backends_sparql.py::test_b"

    def test_a_plural_module_name_matches_a_singular_file_name(self):
        mutant = "lazycim._namespaces.xǁNamespaceRegistryǁinvalidate__mutmut_2"
        ids = [
            "tests/unit/test_alpha.py::t",
            "tests/unit/test_namespace_registry.py::t",
        ]
        kept, _ = plan(ids, mutant, {}, 0)
        assert kept[0] == "tests/unit/test_namespace_registry.py::t"

    def test_a_closer_match_comes_before_a_partial_one(self):
        kept, _ = plan(IDS, MUTANT, {}, 0)
        assert kept[:3] == [
            "tests/unit/test_backends_sparql.py::test_b",
            "tests/unit/test_backends_oxigraph.py::test_c",
            "tests/unit/test_sparql.py::test_a",
        ]

    def test_faster_tests_come_first_among_equals(self):
        durations = {
            "tests/unit/test_zeta.py::test_slow": 2.0,
            "tests/unit/test_zeta.py::test_quick": 0.01,
        }
        kept, _ = plan(IDS, MUTANT, durations, 0)
        assert kept[-2:] == [
            "tests/unit/test_zeta.py::test_quick",
            "tests/unit/test_zeta.py::test_slow",
        ]

    def test_nothing_is_dropped_without_a_cap(self):
        kept, truncated = plan(IDS, MUTANT, {}, 0)
        assert sorted(kept) == sorted(IDS)
        assert truncated is False

    def test_a_cap_keeps_the_first_tests_in_order(self):
        kept, truncated = plan(IDS, MUTANT, {}, 2)
        assert kept == [
            "tests/unit/test_backends_sparql.py::test_b",
            "tests/unit/test_backends_oxigraph.py::test_c",
        ]
        assert truncated is True

    def test_a_cap_as_large_as_the_set_truncates_nothing(self):
        kept, truncated = plan(IDS, MUTANT, {}, len(IDS))
        assert len(kept) == len(IDS)
        assert truncated is False

    def test_the_order_does_not_depend_on_the_order_given(self):
        assert plan(IDS, MUTANT, {}, 0) == plan(IDS[::-1], MUTANT, {}, 0)


class TestReadCap:
    @pytest.mark.parametrize(
        ("value", "cap"), [("250", 250), ("0", 0), ("", 0), ("many", 0), ("-3", 0)]
    )
    def test_only_a_positive_number_is_a_cap(self, value, cap):
        assert read_cap({"LAZYCIM_MUTATION_CAP": value}) == cap

    def test_no_variable_means_no_cap(self):
        assert read_cap({}) == 0


class TestLoadDurations:
    def test_durations_come_from_the_stats_file(self, tmp_path):
        stats = tmp_path / "mutmut-stats.json"
        stats.write_text(
            json.dumps({"duration_by_test": {"a::b": 1.5}}), encoding="utf-8"
        )
        assert load_durations(stats) == {"a::b": 1.5}

    @pytest.mark.parametrize(
        "content", [None, "", "{half a file", "[]", '{"other": 1}']
    )
    def test_a_missing_or_unreadable_file_gives_no_durations(self, tmp_path, content):
        stats = tmp_path / "mutmut-stats.json"
        if content is not None:
            stats.write_text(content, encoding="utf-8")
        assert load_durations(stats) == {}


class Item:
    def __init__(self, nodeid):
        self.nodeid = nodeid


class TestSelect:
    def test_items_come_back_in_plan_order_with_the_dropped_ones_apart(self):
        items = [Item(i) for i in IDS]
        kept, dropped, truncated = select(items, MUTANT, {}, 2)
        assert [i.nodeid for i in kept] == [
            "tests/unit/test_backends_sparql.py::test_b",
            "tests/unit/test_backends_oxigraph.py::test_c",
        ]
        assert sorted(i.nodeid for i in dropped) == sorted(IDS[0:1] + IDS[3:])
        assert truncated is True

    def test_without_a_cap_nothing_is_dropped(self):
        items = [Item(i) for i in IDS]
        kept, dropped, truncated = select(items, MUTANT, {}, 0)
        assert len(kept) == len(items)
        assert dropped == []
        assert truncated is False


class TestRecordCapped:
    def test_a_capped_mutant_is_appended_to_the_file(self, tmp_path):
        path = tmp_path / "capped.txt"
        record_capped(path, MUTANT)
        record_capped(path, "lazycim.query.x_run__mutmut_1")
        assert path.read_text(encoding="utf-8").splitlines() == [
            MUTANT,
            "lazycim.query.x_run__mutmut_1",
        ]


class TestRecordTiming:
    def test_a_mutant_run_is_one_tab_separated_line(self, tmp_path):
        path = tmp_path / "timings.tsv"
        record_timing(path, MUTANT, cpu=1.23456, wall=2.5, tests=17)
        record_timing(path, "lazycim.query.x_run__mutmut_1", cpu=0.1, wall=0.2, tests=3)
        assert path.read_text(encoding="utf-8").splitlines() == [
            f"{MUTANT}\t1.235\t2.500\t17",
            "lazycim.query.x_run__mutmut_1\t0.100\t0.200\t3",
        ]


@pytest.mark.skipif(not hasattr(signal, "SIGALRM"), reason="needs SIGALRM")
class TestHangGuard:
    def test_a_test_that_never_returns_is_interrupted(self):
        with pytest.raises(MutantHang), hang_guard(0.05):
            while True:
                pass

    def test_it_is_not_an_exception_a_loop_could_swallow(self):
        assert not issubclass(MutantHang, Exception)

    def test_a_test_that_finishes_in_time_is_left_alone(self):
        with hang_guard(5):
            pass
        assert signal.getitimer(signal.ITIMER_REAL)[0] == 0

    def test_the_timer_is_cancelled_when_the_test_raises(self):
        with pytest.raises(ValueError, match=r"^boom$"), hang_guard(5):
            raise ValueError("boom")
        assert signal.getitimer(signal.ITIMER_REAL)[0] == 0


def test_a_hung_test_is_cut_off_well_above_the_slowest_real_one():
    assert 30 <= HANG_SECONDS <= 120
