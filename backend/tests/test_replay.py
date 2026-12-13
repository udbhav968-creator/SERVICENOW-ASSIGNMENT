"""Replay, 'flagged for how long', and the student-friendly tracker view."""
import pytest
from fastapi.testclient import TestClient

from nexus import api
from nexus.ai import insights
from nexus.echo import assess, seen
from nexus.model import Case, Event
from nexus.replay import days_flagged, replay
from nexus.store import Store

TOKENS = "cm=case_manager::Priya,fin=staff:fin:Ravi,car=staff:car:Ali,adv=staff:adv:Kiran,root=admin::Root"
H = lambda t: {"Authorization": f"Bearer {t}"}
client = TestClient(api.app)
with Store(":memory:") as _s:
    CASES = _s.cases


@pytest.fixture
def secured(monkeypatch):
    monkeypatch.setenv("NEXUS_TOKENS", TOKENS)
    client.post("/api/simulate/reset", headers=H("root"))


@pytest.mark.parametrize("day", [0, 3])
def test_every_frame_is_exactly_what_the_engine_says_that_day(day):
    for c in CASES:
        r = replay(c, day)
        for f in r["frames"]:
            a = assess(c, f["day"])
            assert (f["level"], f["score"], f["findings"]) == (a.level, a.score, sorted(a.kinds())), (c.id, f["day"])
        if r["frames"]:
            assert r["frames"][-1]["level"] == assess(c, day).level


def test_flagged_since_is_the_start_of_the_unbroken_run():
    for c in CASES:
        r = replay(c, 0)
        s = r["first_flag_day"]
        if r["final_level"] in ("failing", "risk"):
            assert s is not None and r["flagged_for_days"] == 0 - s
            before = [f for f in r["frames"] if f["day"] == s - 1]
            assert not before or before[0]["level"] not in ("failing", "risk")
            assert days_flagged(c, 0) == r["flagged_for_days"]
        else:
            assert s is None and r["flagged_for_days"] is None and days_flagged(c, 0) is None


def test_the_demo_case_is_flagged_days_before_today():
    c = next(c for c in CASES if c.id == "C-1042")
    r = replay(c, 0)
    assert r["final_level"] == "failing" and r["flagged_for_days"] >= 5
    assert any(n["detector"] == "loop" for f in r["frames"] for n in f["new_findings"])


def test_replay_event_numbers_match_the_timeline():
    c = next(c for c in CASES if c.id == "C-1042")
    ev = seen(c, 0)
    for f in replay(c, 0)["frames"]:
        assert all(ev[i].d == f["day"] for i in f["events"])


@pytest.mark.parametrize("events", [[], [Event(-2, "msg", "car", "s", "hello")], [Event(5, "sub", "fin", "s", "later")]])
def test_replay_survives_odd_cases(events):
    c = Case("C-X", "A", "P", "c", "fin", 2, True, True, "yes", events)
    r = replay(c, 0)
    assert r["final_level"] in ("ok", "risk", "failing", "resolved")
    assert days_flagged(c, 0) in (None, 0) or isinstance(days_flagged(c, 0), int)


def test_insights_report_how_long_flagged_journeys_have_waited():
    with Store(":memory:") as st:
        i = insights([assess(c, 0) for c in st.cases], 0, st.suppressed_for)
        w = i["waiting"]
        assert w["journeys"] == i["flagged"] and w["longest_days"] >= w["median_days"] >= 0
        assert w["total_days"] == sum(days_flagged(c, 0) or 0 for c in st.cases if assess(c, 0).level in ("failing", "risk"))
        assert "student-days" in i["narrative"]


def test_replay_endpoint_follows_the_same_access_and_consent_rules(secured):
    assert client.get("/api/cases/C-1042/replay").status_code == 401
    assert client.get("/api/cases/C-1042/replay", headers=H("car")).status_code == 404          # not their journey
    ok = client.get("/api/cases/C-1042/replay", headers=H("fin"))
    assert ok.status_code == 200 and ok.json()["frames"] and ok.json()["events"]
    d = client.get("/api/cases/C-1055/replay", headers=H("adv")).json()                         # shared neither words nor note
    words = [e["x"] for e in d["events"] if e["by"] == "s" and e["t"] not in ("vyes", "vno")]
    assert words and all("withheld" in t for t in words)
    audit = client.get("/api/audit", headers=H("root")).json()
    assert any(a["action"] == "replay" for a in audit)


def test_tracker_is_friendly_and_never_leaks_scores(secured):
    tok = client.post("/api/admin/track-token/C-1042", headers=H("root")).json()["tracking_token"]
    v = client.get("/api/track/C-1042", headers={"X-Track-Token": tok}).json()
    assert v["headline"] and v["steps"] and any(s["state"] == "now" for s in v["steps"])
    assert "112" in v["help_now"] and "14416" in v["help_now"]
    blob = str(v).lower()
    assert "score" not in blob and "failing" not in blob and "echo" not in blob and "loop" not in blob
