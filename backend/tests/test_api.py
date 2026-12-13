import pytest
from fastapi.testclient import TestClient

from nexus import api

client = TestClient(api.app)


@pytest.fixture(autouse=True)
def fresh():
    client.post("/api/simulate/reset")


def test_summary_matches_the_demo():
    from collections import Counter
    from conftest import load_expected
    want = Counter(e["level"] for e in load_expected(0).values())
    s = client.get("/api/summary").json()
    assert (s["journeys"], s["failing"], s["at_risk"], s["resolved"]) == (38, want["failing"], want["risk"], want["resolved"])
    assert s["closed_in_referral_system"] > s["confirmed_by_student"]
    assert s["detectors"]["loop"] == 3


def test_case_listing_filter_and_search():
    failing = client.get("/api/cases", params={"level": "failing"}).json()
    assert [c["id"] for c in failing][:2] == ["C-1042", "C-1043"]
    assert [c["id"] for c in client.get("/api/cases", params={"q": "thapa"}).json()] == ["C-1043"]
    assert client.get("/api/cases", params={"level": "bogus"}).status_code == 422


def test_case_detail_respects_consent():
    d = client.get("/api/cases/C-1055").json()       # student did not consent to share their words
    assert d["path"] == ["Academic Advising", "Counselling"]
    student_msgs = [e["x"] for e in d["timeline"] if e["by"] == "s"]
    assert student_msgs and all("withheld" in m for m in student_msgs)
    assert d["context_passport"]["student_words"] is False
    d2 = client.get("/api/cases/C-1042").json()
    assert any("hostel fees" in e["x"] for e in d2["timeline"] if e["by"] == "s")


def test_unknown_case_404():
    assert client.get("/api/cases/C-0").status_code == 404
    assert client.post("/api/cases/C-0/actions", json={"action": "own"}).status_code == 404


def test_act_then_advance_resolves_the_journey():
    r = client.post("/api/cases/C-1042/actions", json={"action": "own"}).json()
    assert "Case manager" in r["message"]
    resolved = set()
    for _ in range(4):   # support lands day 2, check-in day 3, student confirms day 4
        resolved |= set(client.post("/api/simulate/advance").json()["newly_resolved"])
    assert "C-1042" in resolved
    assert client.get("/api/cases/C-1042").json()["level"] == "resolved"


def test_false_positive_feedback_sticks():
    before = client.get("/api/cases/C-1042").json()
    assert any(f["kind"] == "loop" for f in before["findings"])
    after = client.post("/api/cases/C-1042/feedback", json={"detector": "loop", "verdict": "false_positive"}).json()
    assert all(f["kind"] != "loop" for f in after["findings"]) and after["score"] <= before["score"]
    assert client.post("/api/cases/C-1042/feedback", json={"detector": "nope", "verdict": "confirmed"}).status_code == 422


def test_intake_preview_and_create():
    text = "I can't pay my hostel fees this month and I'm so stressed about exams that I haven't slept."
    prev = client.post("/api/intake", json={"text": text}).json()
    assert "case" not in prev and prev["request"]["route"][0]["dept"] == "fin"
    made = client.post("/api/intake", json={"text": text, "name": "Asha", "create": True}).json()
    assert made["case_id"] == "C-1101" and made["tracking_token"] and "case" not in made   # students get a link, not staff data
    assert client.get("/api/cases/C-1101").json()["student"] == "Asha"
    assert client.get("/api/summary").json()["journeys"] == 39
    assert client.post("/api/intake", json={"text": "short"}).status_code == 422


def test_departments_and_servicenow_status(monkeypatch):
    deps = {d["code"]: d for d in client.get("/api/departments").json()}
    assert deps["fin"]["capacity"] == 30 and deps["fin"]["flagged_here"] >= 1
    for k in ("SN_INSTANCE", "SN_USER", "SN_PASSWORD", "SN_TOKEN"):
        monkeypatch.delenv(k, raising=False)
    assert client.get("/api/servicenow/status").json()["configured"] is False
    assert client.post("/api/servicenow/sync").status_code == 503


def test_web_console_is_served():
    r = client.get("/app/live.html")
    assert r.status_code == 200 and "NEXUS with ECHO" in r.text
    assert client.get("/app/index.html").status_code == 200
    root = client.get("/", follow_redirects=False)
    assert root.status_code in (302, 307) and root.headers["location"] == "/app/live.html"
