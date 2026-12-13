"""Regression tests for findings of the deep audit (docs/AUDIT.md). Each test names its finding."""
import random

import pytest

from fastapi.testclient import TestClient

from conftest import load_state
from nexus import api
from nexus.echo import assess
from nexus.model import Case

client = TestClient(api.app)


def _student_texts(c: Case):
    return [e.x for e in c.ev if e.by == "s" and len(e.x) >= 8]


# A-1: explanations quoted the student's words, which flow into ServiceNow work notes and flags
def test_A1_explanations_never_quote_the_student():
    cases = [Case.from_dict(c) for c in load_state(0)["cases"]]
    import sys
    import pathlib
    sys.path.insert(0, str(pathlib.Path(__file__).resolve().parents[2] / "tools"))
    import fuzz_engines as fz
    r = random.Random(5)
    cases += [Case.from_dict(fz.random_case(r, i)) for i in range(1500)]
    for c in cases:
        for f in assess(c, 0).findings:
            for t in _student_texts(c):
                assert t not in f.x and t[:20] not in f.x, (c.id, f.k)


def test_A1_servicenow_work_note_has_no_student_words():
    from datetime import date
    from nexus.fake_servicenow import CASE, FakeServiceNow
    from nexus.servicenow import ServiceNowClient, SNConfig, sync_flags
    sn = FakeServiceNow()
    c = Case.from_dict({"id": "C-9", "name": "T", "u": 1, "ev": [
        {"d": -2, "t": "sub", "dep": "car", "by": "s", "x": "My private family situation is complicated"},
        {"d": 0, "t": "vno", "dep": "car", "by": "s", "x": "No. My father is in hospital and I cannot pay"}]})
    sn.seed([c], date(2026, 12, 13))
    sync_flags(ServiceNowClient(SNConfig(instance="https://x.service-now.com", token="t"), sn.transport()), date(2026, 12, 13))
    note = sn.tables[CASE][0]["work_notes"]
    assert note.startswith("[ECHO]") and "hospital" not in note and "father" not in note


# A-2: an unknown department code crashed the Python engine (and a whole ServiceNow sync)
def test_A2_unknown_department_codes_do_not_crash():
    c = Case.from_dict({"id": "C-8", "name": "T", "u": 3, "ev": [
        {"d": -9, "t": "sub", "dep": "xyz", "by": "s", "x": "help"}, {"d": -8, "t": "ref", "dep": "", "by": "f", "x": ""},
        {"d": -7, "t": "ref", "dep": "constructor", "by": "f", "x": ""}, {"d": -6, "t": "ref", "dep": "xyz", "by": "f", "x": ""}]})
    a = assess(c, 0)
    assert "loop" in a.kinds() and "Sent back to xyz" in a.findings[0].x
    from nexus.orchestrate import next_best_action
    assert next_best_action(a, [a], 0)["key"] == "own"


# A-5: with no tokens configured the API used to make every caller an admin
def test_A5_api_is_locked_without_tokens(monkeypatch):
    monkeypatch.delenv("NEXUS_TOKENS", raising=False)
    monkeypatch.delenv("NEXUS_OPEN_DEMO", raising=False)
    assert client.get("/health").json()["auth"] == "locked"
    for path in ("/api/cases", "/api/summary", "/api/audit", "/api/queue"):
        assert client.get(path).status_code == 401, path
    assert client.post("/api/simulate/reset").status_code == 401
    # the student side still works
    assert client.post("/api/intake", json={"text": "I need a transcript for a job application"}).status_code == 200
    monkeypatch.setenv("NEXUS_OPEN_DEMO", "1")
    assert client.get("/health").json()["auth"] == "open-demo" and client.get("/api/cases").status_code == 200


# A-6: the open intake had no abuse protection
def test_A6_intake_is_rate_limited(monkeypatch):
    monkeypatch.setenv("NEXUS_INTAKE_LIMIT", "3")
    api._limit.hits.clear()
    codes = [client.post("/api/intake", json={"text": "I need a transcript for a job application"}).status_code for _ in range(5)]
    assert codes == [200, 200, 200, 429, 429]
    api._limit.hits.clear()


# A-7: the tracking token only travelled in the URL (logs, history, referrers)
def test_A7_tracking_token_accepted_in_a_header():
    api._limit.hits.clear()
    client.post("/api/simulate/reset")
    made = client.post("/api/intake", json={"text": "My hostel room ceiling leaks badly every night", "create": True}).json()
    h = {"X-Track-Token": made["tracking_token"]}
    assert client.get(f"/api/track/{made['case_id']}", headers=h).status_code == 200
    assert client.post(f"/api/track/{made['case_id']}/checkin", headers=h, json={"helped": True}).json()["stage"] == "Resolved"
    assert client.get(f"/api/track/{made['case_id']}", headers={"X-Track-Token": "nope"}).status_code == 404


# A-8: the Python connector compared UTC timestamps with the server's local date
def test_A8_connector_counts_days_on_the_university_calendar():
    from datetime import date
    from zoneinfo import ZoneInfo
    from nexus.servicenow import day_offset, to_utc_string
    today = date(2026, 12, 13)
    assert day_offset("2026-12-12 19:00:00", today, ZoneInfo("Asia/Kolkata")) == 0     # 00:30 IST on the 13th
    assert day_offset("2026-12-12 19:00:00", today, ZoneInfo("UTC")) == -1
    assert day_offset("2026-12-13 18:29:59", today, ZoneInfo("Asia/Kolkata")) == 0     # 23:59:59 IST
    assert day_offset("2026-12-13 18:30:00", today, ZoneInfo("Asia/Kolkata")) == 1     # midnight IST
    assert to_utc_string(today, 0, 30, 0, ZoneInfo("Asia/Kolkata")) == "2026-12-12 19:00:00"


# ---- A-17: a case with no events yet, or none that are actions, must never crash the engine ----

def _bare(events):
    from nexus.model import Case
    return Case.from_dict({"id": "X", "name": "Edge", "need": "fin", "u": 2, "consent": {"words": True, "couns": True},
                           "ev": events})


@pytest.mark.parametrize("events", [
    [],                                                                                    # row created, no events yet
    [{"d": -3, "t": "smsg", "dep": "fin", "by": "s", "x": "hello"}],                        # only a student message
    [{"d": -3, "t": "done", "dep": "fin", "by": "sys", "x": ""}],                           # only a system close
    [{"d": 4, "t": "sub", "dep": "fin", "by": "s", "x": "from the future"}],                # all events after "today"
])
def test_a17_cases_without_actions_do_not_crash(events):
    from nexus import ai
    from nexus.echo import assess, current_department
    from nexus.orchestrate import next_best_action
    c = _bare(events)
    a = assess(c, 0)
    assert a.level in ("ok", "risk", "failing", "resolved")
    assert current_department(c, 0) == "fin"                  # falls back to the department the case was opened for
    b = ai.brief(c, a, next_best_action(a, [a], 0), 0)
    assert b["story"] and b["draft_message"]
    assert ai.insights([a], 0)["journeys"] == 1


def test_a17_a_bad_case_does_not_stop_the_servicenow_sync():
    """One event-less case in a real instance must not abort the scan of every other case."""
    from nexus.echo import assess_all
    good = _bare([{"d": -9, "t": "sub", "dep": "fin", "by": "s", "x": "fees"}])
    out = assess_all([_bare([]), good], 0)
    assert [x.level for x in out][1] in ("risk", "failing")
