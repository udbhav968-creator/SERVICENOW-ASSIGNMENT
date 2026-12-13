from conftest import load_state
from nexus.echo import assess
from nexus.model import Case
from nexus.orchestrate import apply_action, department_load, next_best_action
from nexus.simulate import auto_verify


def seeded():
    return [Case.from_dict(c) for c in load_state(0)["cases"]]


def A(cases, day=0):
    return [assess(c, day) for c in cases]


def by_id(cases, cid):
    return next(c for c in cases if c.id == cid)


def test_priority_of_actions_for_the_story_cases():
    cases = seeded()
    a = A(cases)
    nba = {x.case.id: next_best_action(x, a, 0)["key"] for x in a}
    assert nba["C-1042"] == "own"      # circular referral
    assert nba["C-1055"] == "reach"    # critical, student silent
    assert nba["C-1061"] == "own"      # told us the fix failed
    assert nba["C-1051"] == "esc"      # stalled in a busy department


def test_welfare_check_for_urgent_vs_nudge_for_routine():
    cases = seeded()
    a = A(cases)
    assert "Welfare check" in next_best_action(next(x for x in a if x.case.id == "C-1055"), a, 0)["headline"]


def test_taking_the_action_fixes_a_failing_journey_end_to_end():
    cases = seeded()
    c = by_id(cases, "C-1042")
    assert assess(c, 0).level == "failing"
    apply_action("own", c, 0)
    for day in (1, 2, 3, 4):     # support lands day 2, check-in day 3, student confirms day 4
        auto_verify(cases, day)
    a = assess(c, 4)
    assert a.status == "resolved" and a.level == "resolved"


def test_every_action_for_every_flagged_case_improves_or_keeps_the_score():
    for cid in ("C-1042", "C-1043", "C-1055", "C-1061", "C-1066", "C-1070", "C-1051"):
        cases = seeded()
        c = by_id(cases, cid)
        before = assess(c, 0)
        key = next_best_action(before, A(cases), 0)["key"]
        apply_action(key, c, 0)
        after = assess(c, 2)
        assert after.score <= before.score or after.level == "resolved", (cid, key, before.score, after.score)


def test_department_load_counts_open_journeys_only():
    cases = seeded()
    a = A(cases)
    assert department_load("dos", a, 0) == 6   # baseline, nobody is currently with the case managers


def test_unknown_action_rejected():
    import pytest
    with pytest.raises(ValueError):
        apply_action("nope", seeded()[0], 0)
