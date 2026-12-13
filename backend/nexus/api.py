"""FastAPI service: the operations the browser demo offers, for real users, over HTTP.

Run:  uvicorn nexus.api:app --reload      (from the backend/ directory)
Docs: http://localhost:8000/docs

Configuration (environment)
  NEXUS_DB          SQLite file (default nexus.db; ":memory:" for throwaway runs)
  NEXUS_TOKENS      staff/case-manager/admin tokens, see nexus/auth.py. Unset = staff endpoints locked
  NEXUS_OPEN_DEMO   "1" with no tokens: every caller is an admin (local demos only)
  NEXUS_INTAKE_LIMIT / NEXUS_TRACK_LIMIT   requests per client per 10 minutes (default 20 / 120)
  NEXUS_CORS_ORIGINS  comma-separated allowed origins (default "*": set it in production)
  NEXUS_CM_COUNT    case managers on duty (default 3)
  NEXUS_CM_CAPACITY open cases one case manager can own (default 8)
  ANTHROPIC_API_KEY optional: Claude for the Understand step, only with the student's consent
  NEXUS_AI_BRIEFS  "1" (with a key): let Claude reword case briefs; off by default, rules otherwise
  SN_*              ServiceNow connection, see nexus/servicenow.py
"""
from __future__ import annotations

import functools
import os
import threading
import time
from collections import defaultdict, deque

from typing import Literal

from fastapi import Depends, FastAPI, Header, HTTPException, Query, Request
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel, Field

from . import __version__
from .auth import Principal, current_principal, mode, require
from .ai import brief as ai_brief, insights as ai_insights
from .echo import assess, current_department, journey_path, seen, status
from .intake import understand
from .model import DEPARTMENTS as D, DETECTORS, Case, Event, dept_name
from .replay import replay as replay_case
from .orchestrate import apply_action, case_manager_queue, department_load, next_best_action
from .servicenow import ServiceNowClient, SNConfig, sync_flags
from .simulate import auto_verify
from .store import Store

from contextlib import asynccontextmanager  # noqa: E402


@asynccontextmanager
async def _lifespan(_app):
    yield
    store.close()   # release the SQLite file (on Windows an open file stays locked)


app = FastAPI(title="NEXUS with ECHO", version=__version__, lifespan=_lifespan,
              description="Support orchestration for universities, with failed-journey detection.")
_origins = [o for o in os.environ.get("NEXUS_CORS_ORIGINS", "").split(",") if o] or ["*"]
app.add_middleware(CORSMiddleware, allow_origins=_origins, allow_methods=["GET", "POST"], allow_headers=["Authorization", "Content-Type"])
store = Store(os.environ.get("NEXUS_DB", "nexus.db"))
DETECTOR_KEYS = {k for k, _, _ in DETECTORS}


# ---------------- helpers ----------------

def _assessments():
    return [assess(c, store.day, store.suppressed_for(c.id)) for c in store.cases]


def _in_scope(p: Principal, c: Case) -> bool:
    """Staff see journeys that have passed through their own department; case managers and admins see all."""
    return p.at_least("case_manager") or p.dept in journey_path(c, store.day)


def _case_or_404(p: Principal, case_id: str) -> Case:
    c = store.get(case_id)
    if not c or not _in_scope(p, c):   # same answer for "missing" and "not yours": no probing
        raise HTTPException(404, "case not found")
    return c


def _visible_text(p: Principal, c: Case, e: Event) -> str:
    """Mirror of servicenow/acls: counselling records and the student's own words need consent."""
    if p.role == "case_manager":
        return e.x
    if e.dep == "cou" and e.by != "sys" and not c.consent_couns and p.dept != "cou":
        return "Counselling record: visible to counselling staff and case managers."
    if e.by == "s" and not c.consent_words and e.t not in ("vyes", "vno"):
        return "Message withheld: student did not consent to sharing their words."
    return e.x


def _view(a, all_a):
    c = a.case
    return {"id": c.id, "student": c.name, "programme": c.prog, "category": c.cat, "urgency": c.u,
            "status": a.status, "level": a.level, "score": a.score,
            "current_department": dept_name(current_department(c, store.day)),
            "findings": [f.to_dict() for f in a.findings],
            "next_best_action": next_best_action(a, all_a, store.day)}


def _detail(p: Principal, c: Case):
    A = _assessments()
    a = next(x for x in A if x.case.id == c.id)
    return {**_view(a, A), "path": [dept_name(d) for d in journey_path(c, store.day)],
            "timeline": [{**e.to_dict(), "x": _visible_text(p, c, e)} for e in seen(c, store.day)],
            "context_passport": {"summary_and_urgency": True, "departments_and_actions": True,
                                 "student_words": c.consent_words, "counselling_note": c.consent_couns}}


# ---------------- staff API ----------------

@app.get("/health")
def health():
    return {"ok": True, "version": __version__, "day": store.day, "auth": mode()}


@app.get("/api/summary")
def summary(p: Principal = Depends(current_principal)):
    A = [a for a in _assessments() if _in_scope(p, a.case)]
    by = lambda lv: sum(1 for a in A if a.level == lv)
    closed_by_system = sum(1 for a in A if any(e.t in ("done", "sup") for e in seen(a.case, store.day)))
    return {"day": store.day, "journeys": len(A), "open": sum(1 for a in A if a.status != "resolved"),
            "failing": by("failing"), "at_risk": by("risk"), "on_track": by("ok"), "resolved": by("resolved"),
            "closed_in_referral_system": closed_by_system, "confirmed_by_student": by("resolved"),
            "detectors": {k: sum(1 for a in A if k in a.kinds()) for k in DETECTOR_KEYS}}


@app.get("/api/cases")
def list_cases(level: Literal["failing", "risk", "ok", "resolved"] | None = None, q: str | None = None,
               p: Principal = Depends(current_principal)):
    A = _assessments()
    rows = [a for a in A if _in_scope(p, a.case) and (not level or a.level == level)
            and (not q or q.lower() in f"{a.case.id} {a.case.name} {a.case.cat}".lower())]
    rows.sort(key=lambda a: (a.level == "resolved", -a.score))
    return [_view(a, A) for a in rows]


@app.get("/api/cases/{case_id}")
def get_case(case_id: str, p: Principal = Depends(current_principal)):
    return _detail(p, _case_or_404(p, case_id))


@app.get("/api/cases/{case_id}/brief")
def case_brief(case_id: str, p: Principal = Depends(current_principal)):
    """Plain-language story, evidence-linked reasons and a draft message for this journey. Rule-based by
    default; reworded by Claude only when NEXUS_AI_BRIEFS=1 and a key is set (see nexus/ai.py for the safeguards)."""
    c = _case_or_404(p, case_id)
    A = _assessments()
    a = next(x for x in A if x.case.id == c.id)
    out = ai_brief(c, a, next_best_action(a, A, store.day), store.day)
    # The model only ever saw the masked facts; the person asking sees what their own role may see.
    out["evidence"] = [{**e, "text": _visible_text(p, c, ev)} for e, ev in zip(out["evidence"], seen(c, store.day), strict=True)]
    store.audit(p.name, p.role, "brief", c.id, f"engine={out['engine']}")
    return out


@app.get("/api/cases/{case_id}/replay")
def case_replay(case_id: str, p: Principal = Depends(current_principal)):
    """What ECHO would have said on each day of this journey, with the events of that day (visible text only)."""
    c = _case_or_404(p, case_id)
    out = replay_case(c, store.day, store.suppressed_for(c.id))
    out["events"] = [{"i": i, "d": e.d, "t": e.t, "dep": dept_name(e.dep), "by": e.by, "x": _visible_text(p, c, e)}
                     for i, e in enumerate(seen(c, store.day))]
    store.audit(p.name, p.role, "replay", c.id, "")
    return out


@app.get("/api/insights")
def insights(p: Principal = Depends(current_principal)):
    """Where the system is failing students: hotspot departments, common handoffs, findings by type."""
    require(p, "case_manager")
    return ai_insights(_assessments(), store.day, store.suppressed_for)


class ActionBody(BaseModel):
    action: Literal["own", "reach", "esc", "ctx", "ver"]


@app.post("/api/cases/{case_id}/actions")
def act(case_id: str, body: ActionBody, p: Principal = Depends(current_principal)):
    c = _case_or_404(p, case_id)
    if body.action not in ("ctx", "ver"):     # staff may share context and send check-ins; the rest is case-manager work
        require(p, "case_manager")
    with store.lock:
        msg = apply_action(body.action, c, store.day)
        store.save_case(c)
        store.audit(p.name, p.role, f"action:{body.action}", c.id, msg)
    return {"message": msg, "case": _detail(p, c)}


class FeedbackBody(BaseModel):
    detector: str
    verdict: Literal["false_positive", "confirmed"]


@app.post("/api/cases/{case_id}/feedback")
def feedback(case_id: str, body: FeedbackBody, p: Principal = Depends(current_principal)):
    """A case manager's verdict on a finding. False positives are never re-raised for that case,
    and every verdict becomes training data for /api/learned-weights."""
    require(p, "case_manager")
    c = _case_or_404(p, case_id)
    if body.detector not in DETECTOR_KEYS:
        raise HTTPException(422, "unknown detector")
    with store.lock:
        store.set_verdict(c.id, body.detector, body.verdict, p.name)
        store.audit(p.name, p.role, f"verdict:{body.verdict}", c.id, body.detector)
    return _detail(p, c)


@app.get("/api/departments")
def departments(p: Principal = Depends(current_principal)):
    A = _assessments()
    return [{"code": k, "name": v["name"], "load": department_load(k, A, store.day), "capacity": v["cap"],
             "avg_first_reply_days": v["resp"],
             "flagged_here": sum(1 for a in A if a.level in ("failing", "risk") and current_department(a.case, store.day) == k)}
            for k, v in D.items()]


@app.get("/api/queue")
def queue(p: Principal = Depends(current_principal)):
    """Today's case-manager queue, limited by how many cases the team can actually hold."""
    require(p, "case_manager")
    return case_manager_queue(_assessments(), store.day, int(os.environ.get("NEXUS_CM_COUNT", 3)),
                              int(os.environ.get("NEXUS_CM_CAPACITY", 8)))


@functools.lru_cache(maxsize=1)
def _evaluation():
    from .evaluate import report
    return report()


@app.get("/api/evaluation")
def evaluation(p: Principal = Depends(current_principal)):
    """Precision, recall, fairness and learned weights on the labelled synthetic benchmark."""
    require(p, "case_manager")
    return _evaluation()


@app.get("/api/learned-weights")
def learned_weights(p: Principal = Depends(current_principal)):
    """Retrain detector weights from case managers' real verdicts (needs at least 20 judged cases)."""
    require(p, "case_manager")
    from .evaluate import learn_weights
    judged: dict[str, bool] = {}
    for cid, _det, verdict in store.verdicts():
        judged[cid] = judged.get(cid, False) or verdict == "confirmed"
    rows = []
    for cid, failed in judged.items():
        c = store.get(cid)
        if c:
            rows.append((assess(c, store.day).kinds(), c.u, failed))
    if len(rows) < 20:
        return {"ready": False, "judged_cases": len(rows), "needed": 20,
                "message": "Not enough verdicts yet. Mark flags as confirmed or false positive to build training data."}
    return {"ready": True, "judged_cases": len(rows), **learn_weights(rows)}


@app.get("/api/audit")
def audit(limit: int = Query(100, le=1000), p: Principal = Depends(current_principal)):
    require(p, "admin")
    return store.audit_log(limit)


# ---------------- student-facing ----------------

class _RateLimit:
    """Sliding-window limit per client address for the open (unauthenticated) endpoints. In-memory, so per
    process: behind several workers or a proxy, enforce it at the gateway too (and trust X-Forwarded-For there)."""
    def __init__(self):
        self.hits: dict[str, deque] = defaultdict(deque)
        self.lock = threading.Lock()

    def check(self, key: str, limit: int, window: float = 600.0):
        now = time.monotonic()
        with self.lock:
            q = self.hits[key]
            while q and now - q[0] > window:
                q.popleft()
            if len(q) >= limit:
                raise HTTPException(429, "Too many requests. Please try again in a few minutes.", headers={"Retry-After": "600"})
            q.append(now)


_limit = _RateLimit()


def _client(request: Request) -> str:
    return request.client.host if request.client else "unknown"

class IntakeBody(BaseModel):
    text: str = Field(min_length=10, max_length=4000)
    name: str = Field("Anonymous student", max_length=100)
    programme: str = Field("Programme not given", max_length=100)
    consent_words: bool = True
    consent_counselling: bool = False
    consent_ai: bool = False     # explicit opt-in before any text reaches an external model
    create: bool = False


@app.post("/api/intake")
def intake(body: IntakeBody, request: Request):
    """Open to students. Returns the structured request; with create=true also opens the case and
    returns a private tracking link token (shown once). Rate-limited per client (NEXUS_INTAKE_LIMIT per 10 min)."""
    _limit.check(f"intake:{_client(request)}", int(os.environ.get("NEXUS_INTAKE_LIMIT", 20)))
    r = understand(body.text, consent_ai=body.consent_ai)
    if not body.create:
        return {"request": r}
    with store.lock:
        first = r["route"][0]["dept"]
        cid = f"C-{store.next_id}"
        store.next_id += 1
        d = store.day
        ev = [Event(d, "sub", first, "s", body.text)]
        if len(r["route"]) > 1:
            ev.append(Event(d, "ctx", first, "sys", "Context passport shared at intake."))
        ev.append(Event(d + 1, "ack", first, "f", f"{dept_name(first)} acknowledged and booked a first contact."))
        c = Case(cid, body.name, body.programme, r["category"], first, r["urgency"], body.consent_words,
                 body.consent_counselling, "yes", ev)
        store.cases.insert(0, c)
        store.save_case(c)
        token = store.issue_track_token(cid)
        store.audit("student", "student", "intake", cid, f"engine={r['engine']}")
    return {"request": r, "case_id": cid, "tracking_token": token,
            "tracking_url": f"/api/track/{cid}?token={token}"}


def _track_or_404(case_id: str, token: str | None, header_token: str | None, request: Request) -> Case:
    _limit.check(f"track:{_client(request)}", int(os.environ.get("NEXUS_TRACK_LIMIT", 120)))
    c = store.get(case_id)
    if not c or not store.check_track_token(case_id, header_token or token or ""):
        raise HTTPException(404, "case not found")
    return c


@app.get("/api/track/{case_id}")
def track(case_id: str, request: Request, token: str | None = None, x_track_token: str | None = Header(default=None)):
    """Prefer the X-Track-Token header: a token in the query string ends up in server logs and browser history."""
    c = _track_or_404(case_id, token, x_track_token, request)
    return _track_view(c)


def _track_view(c: Case):
    """'Where is my case?' for the student: who has it and what happens next. No flags, no scores."""
    st, cur = status(c, store.day), current_department(c, store.day)
    if st == "resolved":
        stage, owner = "Resolved", dept_name(cur)
    elif st == "verifying":
        stage, owner = "Help given: please tell us if it worked", dept_name(cur)
    elif cur == "dos":
        stage, owner = "A named case manager is handling your case", "Dean of Students office"
    else:
        stage, owner = f"With {dept_name(cur)}", dept_name(cur)
    nxt = next((e for e in sorted(c.ev, key=lambda e: e.d) if e.d > store.day and e.t == "appt"), None)
    path = list(dict.fromkeys(journey_path(c, store.day)))
    opened = store.day - c.ev[0].d if c.ev else 0
    days_txt = "today" if opened <= 0 else "yesterday" if opened == 1 else f"{opened} days ago"
    if st == "resolved":
        headline = "Good news: you told us you were helped. Thank you for letting us know."
    elif st == "verifying":
        headline = f"{owner} has given you help. We would like to know if it worked."
    else:
        headline = f"Your request is with {owner}. You first contacted us {days_txt}, and we are keeping track of it."
    # Progress for the student: where they have been, and where they are now. No scores, no flags.
    steps = [{"label": dept_name(d), "state": "now" if d == cur and st != "resolved" else "reached"} for d in path]
    return {"case_id": c.id, "stage": stage, "with": owner, "days_open": opened,
            "headline": headline, "steps": steps,
            "help_now": "If you feel unsafe or in crisis right now, call 112. Tele-MANAS (India): 14416, free, 24 hours.",
            "departments_seen": [dept_name(d) for d in path],
            "next_step": (f"Appointment in {nxt.d - store.day} day(s): {nxt.x}" if nxt else
                          "You will hear from them soon. If nobody has contacted you, tell us below."),
            "can_check_in": st != "resolved"}


class CheckIn(BaseModel):
    helped: bool
    note: str = Field("", max_length=500)


@app.post("/api/track/{case_id}/checkin")
def checkin(case_id: str, body: CheckIn, request: Request, token: str | None = None,
            x_track_token: str | None = Header(default=None)):
    """The student's own verdict. 'No' always makes the journey failing, so a case manager sees it at once."""
    c = _track_or_404(case_id, token, x_track_token, request)
    with store.lock:
        cur = current_department(c, store.day)
        c.ev.append(Event(store.day, "vyes" if body.helped else "vno", cur, "s",
                          body.note or ("Yes, I got the help I needed." if body.helped else "No, I still need help.")))
        c.ev.sort(key=lambda e: e.d)
        store.save_case(c)
        store.audit("student", "student", "checkin", c.id, "helped" if body.helped else "not helped")
    return _track_view(c)


# ---------------- simulation and integration (admin) ----------------

@app.post("/api/simulate/advance")
def advance(p: Principal = Depends(current_principal)):
    require(p, "admin")
    with store.lock:
        before = {a.case.id: a.level for a in _assessments()}
        store.day += 1
        sent = auto_verify(store.cases, store.day)
        store.save_all()
        store.audit(p.name, p.role, "simulate:advance", None, f"day={store.day}")
    A = _assessments()
    return {"day": store.day, "checkins_sent": sent,
            "newly_failing": [a.case.id for a in A if a.level == "failing" and before.get(a.case.id) != "failing"],
            "newly_resolved": [a.case.id for a in A if a.level == "resolved" and before.get(a.case.id) != "resolved"]}


@app.post("/api/simulate/reset")
def reset(p: Principal = Depends(current_principal)):
    require(p, "admin")
    store.reset()
    store.audit(p.name, p.role, "simulate:reset")
    return {"day": store.day}


@app.post("/api/admin/track-token/{case_id}")
def admin_track_token(case_id: str, p: Principal = Depends(current_principal)):
    """Issue (or rotate) a student's tracking token, e.g. to resend their link. Shown once."""
    require(p, "admin")
    if not store.get(case_id):
        raise HTTPException(404, "case not found")
    token = store.issue_track_token(case_id)
    store.audit(p.name, p.role, "track-token:issue", case_id)
    return {"case_id": case_id, "tracking_token": token}


@app.get("/api/servicenow/status")
def sn_status(p: Principal = Depends(current_principal)):
    require(p, "admin")
    cfg = SNConfig.from_env()
    return {"configured": cfg.configured, "instance": cfg.instance or None, "case_table": cfg.case_table}


@app.post("/api/servicenow/sync")
def sn_sync(p: Principal = Depends(current_principal)):
    """Run ECHO over the connected ServiceNow instance and write flags back."""
    require(p, "admin")
    cfg = SNConfig.from_env()
    if not cfg.configured:
        raise HTTPException(503, "ServiceNow is not configured. Set SN_INSTANCE and SN_USER/SN_PASSWORD (or SN_TOKEN).")
    res = sync_flags(ServiceNowClient(cfg)).to_dict()     # "today" in the university's time zone
    store.audit(p.name, p.role, "servicenow:sync", None, str(res)[:500])
    return res


# ---------------- web console ----------------
# One server, one command: the browser pages in demo/ are served at /app. live.html is the console that talks to this
# API; index.html is the self-contained demo. Skipped when the folder is absent (for example a backend-only deploy).
from pathlib import Path  # noqa: E402

from fastapi.responses import RedirectResponse  # noqa: E402
from fastapi.staticfiles import StaticFiles  # noqa: E402

_WEB = Path(__file__).resolve().parents[2] / "demo"
if (_WEB / "live.html").is_file():
    app.mount("/app", StaticFiles(directory=_WEB, html=True), name="app")

    @app.get("/", include_in_schema=False)
    def _root():
        return RedirectResponse("/app/live.html")
