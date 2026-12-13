"""Quality gates: a rule change that makes ECHO noticeably worse fails CI."""
import pytest

from nexus.evaluate import SCENARIOS, generate, learn_weights, report


@pytest.fixture(scope="module")
def rep():
    return report(n_per_scenario=40, seed=11)   # different seed from the published report


def test_generator_is_deterministic_and_labelled():
    a, b = generate(5, seed=3), generate(5, seed=3)
    assert [x.case.to_dict() for x in a] == [x.case.to_dict() for x in b]
    assert len(a) == 5 * len(SCENARIOS)
    assert all((x.failure_day is not None) == x.failed for x in a)
    # only delayed student replies and booked appointments lie in the future
    assert all(e.d <= 0 or e.by == "s" or e.t == "appt" for x in a for e in x.case.ev)


def test_alerts_are_precise(rep):
    assert rep["alert"]["precision"] >= 0.90


def test_watchlist_misses_almost_nothing(rep):
    assert rep["watch"]["recall"] >= 0.95


def test_every_failure_scenario_is_at_least_watched(rep):
    for s in rep["per_scenario"]:
        if s["truly_failed"]:
            assert s["watch_rate"] >= 0.9, s


def test_no_fine_scenario_raises_alerts(rep):
    for s in rep["per_scenario"]:
        if not s["truly_failed"]:
            assert s["alert_rate"] <= 0.05, s


def test_fast_failures_are_caught_fast(rep):
    by = {s["scenario"]: s for s in rep["per_scenario"]}
    assert by["silent_after_handoff"]["median_days_to_alert"] <= 3
    assert by["ping_pong"]["median_days_to_alert"] <= 4


def test_no_cohort_gets_many_more_false_alarms(rep):
    assert max(f["watch_fpr_gap_vs_none"] for f in rep["fairness"]) <= 0.10


def test_learning_from_verdicts_is_deterministic_and_not_worse():
    rows = [(["loop", "stall"], 3, True), (["loop"], 1, False), (["silent"], 4, True), ([], 2, False)] * 30
    a, b = learn_weights(rows, seed=1), learn_weights(rows, seed=1)
    assert a["suggested_weights"] == b["suggested_weights"]
    assert a["current_rule_on_test"] is None          # 3-tuples: no live verdicts to compare against
    assert a["learned_rule_on_test"]["f1"] >= 0.9
    assert a["suggested_weights"]["silent"] > a["suggested_weights"]["loop"]
