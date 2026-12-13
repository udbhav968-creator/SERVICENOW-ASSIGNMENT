"""FastAPI service: the same operations the browser demo offers, over HTTP.

Run:  uvicorn nexus.api:app --reload      (from the backend/ directory)
Docs: http://localhost:8000/docs
"""
from __future__ import annotations

from datetime import date
from typing import Literal

from fastapi import FastAPI, HTTPException, Query
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import __version__
from .echo import assess, current_department, journey_path, seen
from .intake import understand
from .model import DEPARTMENTS as D, DETECTORS, Case, Event
from .orchestrate import ACTIONS, apply_action, department_load, next_best_action
from .servicenow import ServiceNowClient, SNConfig, sync_flags
from .simulate import auto_verify
from .store import Store

app = FastAPI(title="NEXUS with ECHO", version=__version__,
              description="Support orchestration for universities, with failed-journey detection.")
app.add_middleware(CORSMiddleware, allow_origins=["*"], allow_methods=["*"], allow_headers=["*"])
store = Store.seeded()


def _assessments():
    return [assess(c, store.day, store.suppressed_for(c.id)) for c in store.cases]


def _view(a, all_a):
    c = a.case
    return {"id": c.id, "student": c.name, "programme": c.prog, "category": c.cat, "urgency": c.u,
            "status": a.status, "level": a.level, "score": a.score,
            "current_department": D[current_department(c, store.day)]["name"],
            "findings": [f.to_dict() for f in a.findings],
            "next_best_action": next_best_action(a, all_a, store.day)}


@app.get("/health")
def health():
    return {"ok": True, "version": __version__, "day": store.day}


@app.get("/api/summary")
def summary():
    A = _assessments()
    by = lambda lv: sum(1 for a in A if a.level == lv)
    closed_by_system = sum(1 for a in A if any(e.t in ("done", "sup") for e in seen(a.case, store.day)))
    return {"day": store.day, "journeys": len(A), "open": sum(1 for a in A if a.status != "resolved"),
            "failing": by("failing"), "at_risk": by("risk"), "on_track": by("ok"), "resolved": by("resolved"),
            "closed_in_referral_system": closed_by_system, "confirmed_by_student": by("resolved"),
            "detectors": {k: sum(1 for a in A if k in a.kinds()) for k, _, _ in DETECTORS}}


@app.get("/api/cases")
def list_cases(level: Literal["failing", "risk", "ok", "resolved"] | None = None, q: str | None = None):
    A = _assessments()
    rows = [a for a in A if (not level or a.level == level)
            and (not q or q.lower() in f"{a.case.id} {a.case.name} {a.case.cat}".lower())]
    rows.sort(key=lambda a: (a.level == "resolved", -a.score))
    return [_view(a, A) for a in rows]


@app.get("/api/cases/{case_id}")
def get_case(case_id: str):
    c = store.get(case_id)
    if not c:
        raise HTTPException(404, "case not found")
    A = _assessments()
    a = next(x for x in A if x.case.id == case_id)
    consent = c.consent_words
    return {**_view(a, A), "path": [D[d]["name"] for d in journey_path(c, store.day)],
            "timeline": [{**e.to_dict(), "x": e.x if (e.by != "s" or consent or e.t in ("vyes", "vno"))
                          else "Message withheld: student did not consent to sharing their words."}
                         for e in seen(c, store.day)],
            "context_passport": {"summary_and_urgency": True, "departments_and_actions": True,
                                 "student_words": c.consent_words, "counselling_note": c.consent_couns}}


class ActionBody(BaseModel):
    action: Literal["own", "reach", "esc", "ctx", "ver"]


@app.post("/api/cases/{case_id}/actions")
def act(case_id: str, body: ActionBody):
    c = store.get(case_id)
    if not c:
        raise HTTPException(404, "case not found")
    msg = apply_action(body.action, c, store.day)
    return {"message": msg, "case": get_case(case_id)}


class FeedbackBody(BaseModel):
    detector: str
    verdict: Literal["false_positive", "confirmed"]


@app.post("/api/cases/{case_id}/feedback")
def feedback(case_id: str, body: FeedbackBody):
    """A case manager's verdict on a finding. False positives are never re-raised for that case."""
    if not store.get(case_id):
        raise HTTPException(404, "case not found")
    if body.detector not in {k for k, _, _ in DETECTORS}:
        raise HTTPException(422, "unknown detector")
    s = store.suppressed.setdefault(case_id, set())
    (s.add if body.verdict == "false_positive" else s.discard)(body.detector)
    return get_case(case_id)


class IntakeBody(BaseModel):
    text: str = Field(min_length=10, max_length=4000)
    name: str = "Anonymous student"
    programme: str = "Programme not given"
    consent_words: bool = True
    consent_counselling: bool = False
    create: bool = False


@app.post("/api/intake")
def intake(body: IntakeBody):
    r = understand(body.text)
    if not body.create:
        return {"request": r}
    first = r["route"][0]["dept"]
    cid = f"C-{store.next_id}"
    store.next_id += 1
    d = store.day
    ev = [Event(d, "sub", first, "s", body.text)]
    if len(r["route"]) > 1:
        ev.append(Event(d, "ctx", first, "sys", "Context passport shared at intake."))
    ev.append(Event(d + 1, "ack", first, "f", f"{D[first]['name']} acknowledged and booked a first contact."))
    store.cases.insert(0, Case(cid, body.name, body.programme, r["category"], first, r["urgency"],
                               body.consent_words, body.consent_counselling, "yes", ev))
    return {"request": r, "case": get_case(cid)}


@app.get("/api/departments")
def departments():
    A = _assessments()
    return [{"code": k, "name": v["name"], "load": department_load(k, A, store.day), "capacity": v["cap"],
             "avg_first_reply_days": v["resp"],
             "flagged_here": sum(1 for a in A if a.level in ("failing", "risk") and current_department(a.case, store.day) == k)}
            for k, v in D.items()]


@app.post("/api/simulate/advance")
def advance():
    before = {a.case.id: a.level for a in _assessments()}
    store.day += 1
    sent = auto_verify(store.cases, store.day)
    A = _assessments()
    return {"day": store.day, "checkins_sent": sent,
            "newly_failing": [a.case.id for a in A if a.level == "failing" and before.get(a.case.id) != "failing"],
            "newly_resolved": [a.case.id for a in A if a.level == "resolved" and before.get(a.case.id) != "resolved"]}


@app.post("/api/simulate/reset")
def reset():
    global store
    store = Store.seeded()
    return {"day": store.day}


@app.get("/api/servicenow/status")
def sn_status():
    cfg = SNConfig.from_env()
    return {"configured": cfg.configured, "instance": cfg.instance or None, "case_table": cfg.case_table}


@app.post("/api/servicenow/sync")
def sn_sync():
    """Run ECHO over the connected ServiceNow instance and write flags back."""
    cfg = SNConfig.from_env()
    if not cfg.configured:
        raise HTTPException(503, "ServiceNow is not configured. Set SN_INSTANCE and SN_USER/SN_PASSWORD (or SN_TOKEN).")
    return sync_flags(ServiceNowClient(cfg), date.today()).to_dict()
