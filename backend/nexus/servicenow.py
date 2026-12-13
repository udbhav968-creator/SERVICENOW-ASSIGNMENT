"""ServiceNow integration over the Table API.

ECHO reads cases and their event trail from ServiceNow, runs the detectors, and
writes the result back: a score/level on the case, one `echo_flag` record per
active finding, and (when a case newly becomes "failing") a hand-off to the
case-manager group with a work note.

Table and field names are configurable; defaults match servicenow/schema/*.json.
Only the standard library and httpx are needed. A `transport` can be injected, which is
how the tests run against an in-memory fake instance (nexus/fake_servicenow.py).
"""
from __future__ import annotations

import os
from dataclasses import dataclass, field
from datetime import date, datetime, timedelta, timezone
from typing import Any, Iterable
from zoneinfo import ZoneInfo

import httpx

from .echo import assess
from .model import Assessment, Case, Event


@dataclass
class SNConfig:
    instance: str = ""                      # e.g. https://dev12345.service-now.com
    username: str = ""
    password: str = ""
    token: str = ""                         # OAuth bearer token; wins over basic auth
    case_table: str = "x_nexus_support_case"
    event_table: str = "x_nexus_case_event"
    flag_table: str = "x_nexus_echo_flag"
    case_manager_group: str = ""            # sys_id of the group that receives failing cases
    page_size: int = 200
    timezone: str = "Asia/Kolkata"           # the university's zone: ECHO counts days on its local calendar

    @classmethod
    def from_env(cls) -> SNConfig:
        """SN_SCOPE (e.g. x_1234567_nexus on a developer instance) sets all three tables at once; the
        per-table SN_*_TABLE variables still win, for instances where tables were named differently."""
        e = os.environ.get
        scope = e("SN_SCOPE", "").strip()
        dflt = {k: (f"{scope}_{suffix}" if scope else getattr(cls, k)) for k, suffix in
                (("case_table", "support_case"), ("event_table", "case_event"), ("flag_table", "echo_flag"))}
        return cls(instance=e("SN_INSTANCE", "").rstrip("/"), username=e("SN_USER", ""), password=e("SN_PASSWORD", ""),
                   token=e("SN_TOKEN", ""), case_table=e("SN_CASE_TABLE", dflt["case_table"]),
                   event_table=e("SN_EVENT_TABLE", dflt["event_table"]), flag_table=e("SN_FLAG_TABLE", dflt["flag_table"]),
                   case_manager_group=e("SN_CASE_MANAGER_GROUP", ""), timezone=e("SN_TIMEZONE", cls.timezone))

    @property
    def tz(self) -> ZoneInfo:
        return ZoneInfo(self.timezone)

    def today(self) -> date:
        return datetime.now(self.tz).date()

    @property
    def configured(self) -> bool:
        return bool(self.instance and (self.token or (self.username and self.password)))


class ServiceNowError(RuntimeError):
    pass


class ServiceNowClient:
    def __init__(self, cfg: SNConfig, transport: httpx.BaseTransport | None = None):
        self.cfg = cfg
        headers = {"Accept": "application/json", "Content-Type": "application/json"}
        auth = None
        if cfg.token:
            headers["Authorization"] = f"Bearer {cfg.token}"
        elif cfg.username:
            auth = (cfg.username, cfg.password)
        self.http = httpx.Client(base_url=cfg.instance, headers=headers, auth=auth, transport=transport, timeout=30)

    def _call(self, method: str, path: str, **kw) -> dict:
        r = self.http.request(method, path, **kw)
        if r.status_code >= 400:
            raise ServiceNowError(f"{method} {path} -> {r.status_code}: {r.text[:200]}")
        return r.json()

    def list(self, table: str, query: str = "", fields: Iterable[str] = (), limit: int | None = None) -> list[dict]:
        """GET /api/now/table/{table}, following pagination via sysparm_offset."""
        out: list[dict] = []
        offset = 0
        while True:
            params: dict[str, Any] = {"sysparm_query": query, "sysparm_limit": self.cfg.page_size,
                                      "sysparm_offset": offset, "sysparm_display_value": "false"}
            if fields:
                params["sysparm_fields"] = ",".join(fields)
            rows = self._call("GET", f"/api/now/table/{table}", params=params).get("result", [])
            out += rows
            if len(rows) < self.cfg.page_size or (limit and len(out) >= limit):
                return out[:limit] if limit else out
            offset += self.cfg.page_size

    def create(self, table: str, body: dict) -> dict:
        return self._call("POST", f"/api/now/table/{table}", json=body)["result"]

    def patch(self, table: str, sys_id: str, body: dict) -> dict:
        return self._call("PATCH", f"/api/now/table/{table}/{sys_id}", json=body)["result"]


# ---------- mapping ServiceNow records <-> ECHO domain objects ----------

def val(v: Any) -> str:
    """Table API returns references as {"link":..., "value":...}; plain fields as strings."""
    if isinstance(v, dict):
        return str(v.get("value", ""))
    return "" if v is None else str(v)


def truthy(v: Any) -> bool:
    return val(v).lower() in ("true", "1", "yes")


def parse_ts(s: str) -> datetime:
    """Table API glide_date_time values (sysparm_display_value=false) are UTC."""
    return datetime.strptime(s[:19], "%Y-%m-%d %H:%M:%S").replace(tzinfo=timezone.utc)


def day_offset(ts: str, today: date, tz: ZoneInfo | None = None) -> int:
    """Whole local calendar days between `today` (in `tz`) and the event. An event at 00:30 IST is
    19:00 UTC the day before: it must count on the IST date, as staff and students saw it."""
    local = parse_ts(ts).astimezone(tz or timezone.utc)
    return (local.date() - today).days


def to_utc_string(local_day: date, hh: int, mm: int, ss: int, tz: ZoneInfo) -> str:
    """Local wall time in `tz` -> the UTC string the Table API stores."""
    dt = datetime(local_day.year, local_day.month, local_day.day, hh, mm, ss, tzinfo=tz)
    return dt.astimezone(timezone.utc).strftime("%Y-%m-%d %H:%M:%S")


def priority_to_urgency(priority: Any) -> int:
    """ServiceNow priority 1 (critical) .. 5 (planning)  ->  ECHO urgency 4 (critical) .. 1 (low)."""
    try:
        return min(4, max(1, 5 - int(val(priority))))
    except ValueError:
        return 2


def urgency_to_priority(u: int) -> int:
    return 5 - u


def case_from_sn(rec: dict, events: list[dict], today: date, tz: ZoneInfo | None = None) -> Case:
    ev = [Event(day_offset(val(e["occurred_at"]), today, tz), val(e["event_type"]), val(e.get("department")),
                val(e.get("actor")) or "sys", val(e.get("note"))) for e in events]
    case = Case(id=val(rec["number"]), name=val(rec.get("student_name")) or val(rec.get("student")) or "Unknown student",
                prog=val(rec.get("programme")), cat=val(rec.get("category")), need=val(rec.get("primary_department")) or "adv",
                u=priority_to_urgency(rec.get("priority")), consent_words=truthy(rec.get("consent_words")),
                consent_couns=truthy(rec.get("consent_counselling")), ev=ev)
    case.ev.sort(key=lambda e: e.d)  # stable: keeps the query's occurred_at order within a day
    return case


CASE_FIELDS = ["sys_id", "number", "student", "student_name", "programme", "category", "primary_department",
               "priority", "consent_words", "consent_counselling", "echo_score", "echo_level", "active"]
EVENT_FIELDS = ["sys_id", "support_case", "event_type", "department", "actor", "note", "occurred_at"]


@dataclass
class Loaded:
    sys_id: str
    case: Case
    prev_level: str
    prev_score: str


def load_cases(client: ServiceNowClient, today: date) -> list[Loaded]:
    """Every active case with its event trail, plus the ECHO result stored on it last time."""
    cfg = client.cfg
    cases = client.list(cfg.case_table, "active=true", CASE_FIELDS)
    ids = [val(c["sys_id"]) for c in cases]
    events: dict[str, list[dict]] = {i: [] for i in ids}
    for i in range(0, len(ids), 50):  # keep the encoded query comfortably short
        chunk = ids[i:i + 50]
        for e in client.list(cfg.event_table, f"support_caseIN{','.join(chunk)}^ORDERBYoccurred_at", EVENT_FIELDS):
            events.setdefault(val(e["support_case"]), []).append(e)
    return [Loaded(val(c["sys_id"]), case_from_sn(c, events.get(val(c["sys_id"]), []), today, cfg.tz),
                   val(c.get("echo_level")), val(c.get("echo_score"))) for c in cases]


# ---------- write-back ----------

@dataclass
class SyncResult:
    cases: int = 0
    flags_created: int = 0
    flags_updated: int = 0
    flags_resolved: int = 0
    suppressed: int = 0
    escalated: list[str] = field(default_factory=list)

    def to_dict(self) -> dict:
        return self.__dict__.copy()


def sync_flags(client: ServiceNowClient, today: date | None = None) -> SyncResult:
    """Run ECHO over ServiceNow's cases and write the findings back. Idempotent: running it twice
    in a row changes nothing the second time. Findings a human marked `false_positive` stay closed."""
    cfg, res = client.cfg, SyncResult()
    today = today or cfg.today()
    loaded = load_cases(client, today)
    res.cases = len(loaded)
    existing: dict[tuple[str, str], dict] = {}
    for i in range(0, len(loaded), 50):
        ids = ",".join(ld.sys_id for ld in loaded[i:i + 50])
        for f in client.list(cfg.flag_table, f"support_caseIN{ids}", ["sys_id", "support_case", "detector", "state", "weight"]):
            existing[(val(f["support_case"]), val(f["detector"]))] = f

    for ld in loaded:
        sid, case, prev_level = ld.sys_id, ld.case, ld.prev_level
        fp = frozenset(d for (cid, d), f in existing.items() if cid == sid and val(f["state"]) == "false_positive")
        a: Assessment = assess(case, 0, fp)
        res.suppressed += len(fp & {f.k for f in assess(case, 0).findings})
        active_kinds = set()
        for f in a.findings:
            active_kinds.add(f.k)
            body = {"support_case": sid, "detector": f.k, "weight": f.w, "headline": f.h, "detail": f.x}
            old = existing.get((sid, f.k))
            if old is None:
                client.create(cfg.flag_table, {**body, "state": "open"})
                res.flags_created += 1
            elif val(old["state"]) == "resolved":      # the problem came back: reopen
                client.patch(cfg.flag_table, val(old["sys_id"]), {**body, "state": "open"})
                res.flags_updated += 1
            elif val(old.get("weight")) != str(f.w):   # keep an acknowledged flag acknowledged
                client.patch(cfg.flag_table, val(old["sys_id"]), body)
                res.flags_updated += 1
        for (cid, det), old in existing.items():
            if cid == sid and det not in active_kinds and val(old["state"]) in ("open", "acknowledged"):
                client.patch(cfg.flag_table, val(old["sys_id"]), {"state": "resolved"})
                res.flags_resolved += 1

        case_patch: dict[str, Any] = {"echo_score": a.score, "echo_level": a.level}
        if a.level == "failing" and prev_level != "failing":
            top = a.findings[0]
            note = f"[ECHO] Journey flagged as failing (score {a.score}). {top.h}: {top.x}"
            case_patch["work_notes"] = note
            if cfg.case_manager_group:
                case_patch["assignment_group"] = cfg.case_manager_group
            res.escalated.append(case.id)
        if a.level != prev_level or str(a.score) != ld.prev_score or "work_notes" in case_patch:
            client.patch(cfg.case_table, sid, case_patch)
    return res


# ---------- seeding a (developer) instance with the demo data ----------

def seed_instance(client: ServiceNowClient, cases: list[Case], today: date) -> dict[str, int]:
    """Create the given cases and their events in ServiceNow. Meant for a fresh developer instance:
    it does not check for duplicates, so run it once."""
    cfg, n_events = client.cfg, 0
    for c in cases:
        rec = client.create(cfg.case_table, {
            "number": c.id, "student_name": c.name, "programme": c.prog, "category": c.cat,
            "primary_department": c.need, "priority": str(urgency_to_priority(c.u)),
            "short_description": f"{c.cat} ({c.name})",
            "consent_words": str(c.consent_words).lower(), "consent_counselling": str(c.consent_couns).lower()})
        sid = val(rec["sys_id"])
        for i, e in enumerate(c.ev):   # 09:00 local, seconds keep the order within a day
            ts = to_utc_string(today + timedelta(days=e.d), 9, i // 60, i % 60, cfg.tz)
            client.create(cfg.event_table, {"support_case": sid, "event_type": e.t, "department": e.dep, "actor": e.by,
                                            "note": e.x, "occurred_at": ts})
            n_events += 1
    return {"cases": len(cases), "events": n_events}
