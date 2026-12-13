"""The Python engine must agree with the browser demo on every seeded case.

Fixtures are produced by tools/export_parity.py from demo/index.html, so this
guards against the demo and the backend drifting apart.
"""
import copy

import pytest

from conftest import load_expected, load_state
from nexus.echo import assess, current_department, journey_path
from nexus.model import Case
from nexus.orchestrate import next_best_action
from nexus.simulate import auto_verify


def cases_of(state):
    return [Case.from_dict(c) for c in state["cases"]]


@pytest.mark.parametrize("day", [0, 3])
def test_levels_scores_and_findings_match_demo(day):
    state, exp = load_state(day), load_expected(day)
    cases = cases_of(state)
    all_a = [assess(c, state["day"]) for c in cases]
    assert len(all_a) == len(exp) == 38
    for a in all_a:
        e = exp[a.case.id]
        got = (a.status, a.level, a.score, a.kinds(),
               journey_path(a.case, state["day"]), current_department(a.case, state["day"]))
        want = (e["status"], e["level"], e["score"], e["kinds"], e["path"], e["current"])
        assert got == want, a.case.id
        assert next_best_action(a, all_a, state["day"])["key"] == e["action"], a.case.id


def test_simulation_reproduces_the_demo_after_three_days():
    """Advancing day 0 -> 3 with auto_verify yields exactly the events the demo produced."""
    start, end = load_state(0), load_state(3)
    cases = cases_of(start)
    for day in (1, 2, 3):
        auto_verify(cases, day)
    got = {c.id: [e.to_dict() for e in c.ev] for c in cases}
    want = {c["id"]: sorted(c["ev"], key=lambda e: e["d"]) for c in end["cases"]}
    assert got == {k: [{**e, "x": e["x"]} for e in v] for k, v in want.items()}
