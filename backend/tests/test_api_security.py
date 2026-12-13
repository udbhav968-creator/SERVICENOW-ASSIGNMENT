"""Roles, scoping, consent, the student tracker, the queue, audit and persistence."""
import pytest
from fastapi.testclient import TestClient

from nexus import api

TOKENS = "cm=case_manager::Priya,fin=staff:fin:Ravi,cou=staff:cou:Meena,car=staff:car:Ali,root=admin::Root"
H = lambda t: {"Authorization": f"Bearer {t}"}
client = TestClient(api.app)


@pytest.fixture(autouse=True)
def secured(monkeypatch):
    monkeypatch.setenv("NEXUS_TOKENS", TOKENS)
    client.post("/api/simulate/reset", headers=H("root"))


def test_tokens_are_required_when_configured():
    assert client.get("/api/cases").status_code == 401
    assert client.get("/api/cases", headers=H("wrong")).status_code == 401
    assert client.get("/health").json()["auth"] == "tokens"


def test_staff_only_see_journeys_through_their_department():
    ids = {c["id"] for c in client.get("/api/cases", headers=H("car")).json()}
    assert "C-1064" in ids and "C-1042" not in ids                 # careers sees Zoya, not Ananya
    assert client.get("/api/cases/C-1042", headers=H("car")).status_code == 404   # no probing
    assert client.get("/api/cases/C-1042", headers=H("fin")).status_code == 200
    assert client.get("/api/summary", headers=H("car")).json()["journeys"] < 38


def test_role_limits_on_actions_and_verdicts():
    assert client.post("/api/cases/C-1042/actions", json={"action": "own"}, headers=H("fin")).status_code == 403
    assert client.post("/api/cases/C-1042/actions", json={"action": "ctx"}, headers=H("fin")).status_code == 200
    assert client.post("/api/cases/C-1042/feedback", json={"detector": "loop", "verdict": "confirmed"}, headers=H("fin")).status_code == 403
    assert client.post("/api/cases/C-1042/actions", json={"action": "own"}, headers=H("cm")).status_code == 200
    assert client.post("/api/simulate/advance", headers=H("cm")).status_code == 403
    assert client.get("/api/audit", headers=H("cm")).status_code == 403


def test_counselling_records_and_student_words_follow_consent():
    # Ananya consented to share her words but not counselling notes
    t_fin = client.get("/api/cases/C-1042", headers=H("fin")).json()["timeline"]
    cou_student = [e for e in t_fin if e["dep"] == "cou" and e["by"] == "s"]
    assert cou_student and all("Counselling record" in e["x"] for e in cou_student)
    assert any("hostel fees" in e["x"] for e in t_fin if e["dep"] == "fin" and e["by"] == "s")
    t_cou = client.get("/api/cases/C-1042", headers=H("cou")).json()["timeline"]
    assert any("can't sleep" in e["x"] for e in t_cou if e["dep"] == "cou" and e["by"] == "s")
    t_cm = client.get("/api/cases/C-1055", headers=H("cm")).json()["timeline"]   # case managers see everything
    assert all("withheld" not in e["x"] and "Counselling record" not in e["x"] for e in t_cm)


def test_student_intake_tracking_and_checkin_close_the_loop():
    made = client.post("/api/intake", json={"text": "My hostel room ceiling leaks and floods every time it rains.", "name": "Asha",
                                            "create": True}).json()   # students need no staff token
    cid, tok = made["case_id"], made["tracking_token"]
    tr = client.get(f"/api/track/{cid}", params={"token": tok}).json()
    assert tr["with"] == "Housing" and "score" not in tr and "findings" not in tr
    assert client.get(f"/api/track/{cid}", params={"token": "guess"}).status_code == 404
    assert client.get("/api/track/C-1042", params={"token": tok}).status_code == 404     # token is per case
    client.post(f"/api/track/{cid}/checkin", params={"token": tok}, json={"helped": False, "note": "Nobody has come"})
    case = client.get(f"/api/cases/{cid}", headers=H("cm")).json()
    assert any(f["kind"] == "vno" for f in case["findings"])
    done = client.post(f"/api/track/{cid}/checkin", params={"token": tok}, json={"helped": True}).json()
    assert done["stage"] == "Resolved" and done["can_check_in"] is False


def test_admin_can_issue_a_tracking_link_for_a_seeded_case():
    tok = client.post("/api/admin/track-token/C-1060", headers=H("root")).json()["tracking_token"]
    assert client.get("/api/track/C-1060", params={"token": tok}).json()["stage"] == "Resolved"


def test_case_manager_queue_respects_capacity(monkeypatch):
    monkeypatch.setenv("NEXUS_CM_COUNT", "1")
    monkeypatch.setenv("NEXUS_CM_CAPACITY", "2")
    q = client.get("/api/queue", headers=H("cm")).json()
    assert q["free_slots"] == 2 and len(q["take_now"]) == 2
    assert all(x["level"] == "failing" for x in q["take_now"])
    assert q["overflow"] and all(x["level"] == "failing" for x in q["overflow"]) and "exceed" in q["note"]
    assert all(x["level"] == "risk" for x in q["deferred"])
    ranked = q["take_now"] + q["overflow"]
    assert [x["score"] for x in ranked] == sorted((x["score"] for x in ranked), reverse=True)


def test_every_change_is_audited():
    client.post("/api/cases/C-1042/actions", json={"action": "own"}, headers=H("cm"))
    client.post("/api/cases/C-1070/feedback", json={"detector": "loop", "verdict": "false_positive"}, headers=H("cm"))
    log = client.get("/api/audit", headers=H("root")).json()
    acts = [(r["actor"], r["action"], r["case_id"]) for r in log]
    assert ("Priya", "action:own", "C-1042") in acts and ("Priya", "verdict:false_positive", "C-1070") in acts


def test_learned_weights_wait_for_enough_verdicts():
    r = client.get("/api/learned-weights", headers=H("cm")).json()
    assert r["ready"] is False and r["needed"] == 20
    ids = [c["id"] for c in client.get("/api/cases", headers=H("cm")).json()][:24]
    for i, cid in enumerate(ids):
        client.post(f"/api/cases/{cid}/feedback", json={"detector": "stall", "verdict": "confirmed" if i % 3 else "false_positive"}, headers=H("cm"))
    r = client.get("/api/learned-weights", headers=H("cm")).json()
    assert r["ready"] is True and r["judged_cases"] == 24 and "suggested_weights" in r


def test_evaluation_endpoint():
    r = client.get("/api/evaluation", headers=H("cm")).json()
    assert r["n"] == 960 and r["alert"]["precision"] >= 0.9


def test_state_survives_a_restart(tmp_path):
    from nexus.store import Store
    db = str(tmp_path / "nexus.db")
    from nexus.orchestrate import apply_action
    with Store(db) as s1:
        c = s1.get("C-1042")
        apply_action("own", c, s1.day); s1.save_case(c)
        s1.set_verdict("C-1070", "loop", "false_positive", "Priya")
        tok = s1.issue_track_token("C-1042")
        s1.day = 2; s1.save_all()
    with Store(db) as s2:
        assert s2.day == 2 and any(e.t == "esc" for e in s2.get("C-1042").ev)
        assert s2.suppressed_for("C-1070") == {"loop"} and s2.check_track_token("C-1042", tok)
        assert not s2.check_track_token("C-1042", "nope")


def test_brief_and_insights_follow_the_same_access_rules():
    assert client.get("/api/cases/C-1042/brief").status_code == 401                       # no token
    assert client.get("/api/cases/C-1042/brief", headers=H("car")).status_code == 404     # not their journey: no probing
    assert client.get("/api/cases/C-1042/brief", headers=H("fin")).status_code == 200
    assert client.get("/api/insights", headers=H("fin")).status_code == 403               # cohort view is for case managers
    assert client.get("/api/insights").status_code == 401
    assert client.get("/api/insights", headers=H("cm")).status_code == 200


def test_brief_evidence_hides_what_the_role_may_not_read(monkeypatch):
    monkeypatch.setenv("NEXUS_TOKENS", TOKENS + ",adv=staff:adv:Kiran")
    client.post("/api/simulate/reset", headers=H("root"))
    d = client.get("/api/cases/C-1055/brief", headers=H("adv")).json()    # student shared neither words nor counselling note
    couns = [e["text"] for e in d["evidence"] if e["dept"] == "Counselling" and e["by"] != "sys"]
    words = [e["text"] for e in d["evidence"] if e["by"] == "s" and e["type"] not in ("vyes", "vno")]
    assert all(t.startswith("Counselling record:") for t in couns)
    assert words and all("withheld" in t for t in words)
