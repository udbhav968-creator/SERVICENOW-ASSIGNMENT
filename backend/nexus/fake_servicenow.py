"""A tiny in-memory ServiceNow Table API, for tests and for demoing the integration with no instance.

Implements just what the connector uses: GET (with sysparm_query `a=b^cINx,y^ORDERBYfield`,
sysparm_limit/offset, sysparm_fields), POST and PATCH on /api/now/table/{table}.
Use it as an httpx transport:  ServiceNowClient(cfg, transport=FakeServiceNow(...).transport()).
"""
from __future__ import annotations

import itertools
import json
import re
from datetime import date, timedelta
from zoneinfo import ZoneInfo

import httpx

from .model import Case

CASE, EVENT, FLAG = "x_nexus_support_case", "x_nexus_case_event", "x_nexus_echo_flag"


class FakeServiceNow:
    def __init__(self):
        self.tables: dict[str, list[dict]] = {CASE: [], EVENT: [], FLAG: []}
        self._ids = itertools.count(1)
        self.calls: list[tuple[str, str]] = []

    # ---- seeding ----
    def seed(self, cases: list[Case], today: date, tz: str = "Asia/Kolkata") -> None:
        from .servicenow import to_utc_string     # stored like the real instance: UTC
        for c in cases:
            sid = self._sys_id()
            self.tables[CASE].append({
                "sys_id": sid, "number": c.id, "student": {"link": "x", "value": f"user-{c.id}"}, "student_name": c.name,
                "programme": c.prog, "category": c.cat, "primary_department": c.need, "priority": str(5 - c.u),
                "consent_words": str(c.consent_words).lower(), "consent_counselling": str(c.consent_couns).lower(),
                "echo_score": "", "echo_level": "", "active": "true", "assignment_group": "", "work_notes": ""})
            for i, e in enumerate(c.ev):  # 09:00 local; seconds offset preserves order within a day
                ts = to_utc_string(today + timedelta(days=e.d), 9, i // 60, i % 60, ZoneInfo(tz))
                self.tables[EVENT].append({
                    "sys_id": self._sys_id(), "support_case": {"link": "x", "value": sid}, "event_type": e.t,
                    "department": e.dep, "actor": e.by, "note": e.x, "occurred_at": ts})

    def _sys_id(self) -> str:
        return f"{next(self._ids):032x}"

    # ---- query engine ----
    @staticmethod
    def _field(row: dict, name: str) -> str:
        v = row.get(name, "")
        return str(v.get("value", "")) if isinstance(v, dict) else str(v)

    def _filter(self, rows: list[dict], query: str) -> list[dict]:
        order = None
        for part in filter(None, query.split("^")):
            if part.startswith("ORDERBYDESC"):
                order = (part[11:], True)
            elif part.startswith("ORDERBY"):
                order = (part[7:], False)
            elif m := re.fullmatch(r"(\w+)IN(.*)", part):
                vals = set(m.group(2).split(","))
                rows = [r for r in rows if self._field(r, m.group(1)) in vals]
            elif m := re.fullmatch(r"(\w+)!=(.*)", part):
                rows = [r for r in rows if self._field(r, m.group(1)) != m.group(2)]
            elif m := re.fullmatch(r"(\w+)=(.*)", part):
                rows = [r for r in rows if self._field(r, m.group(1)) == m.group(2)]
            else:
                raise ValueError(f"unsupported query part {part!r}")
        if order:
            rows = sorted(rows, key=lambda r: self._field(r, order[0]), reverse=order[1])
        return rows

    # ---- HTTP ----
    def handle(self, req: httpx.Request) -> httpx.Response:
        m = re.fullmatch(r"/api/now/table/(\w+)(?:/(\w+))?", req.url.path)
        if not m or m.group(1) not in self.tables:
            return httpx.Response(404, json={"error": {"message": "Invalid table"}})
        table, sid = m.groups()
        self.calls.append((req.method, req.url.path))
        if req.method == "GET":
            q = dict(req.url.params)
            rows = self._filter(list(self.tables[table]), q.get("sysparm_query", ""))
            off, lim = int(q.get("sysparm_offset", 0)), int(q.get("sysparm_limit", 10000))
            rows = rows[off:off + lim]
            if q.get("sysparm_fields"):
                keep = q["sysparm_fields"].split(",")
                rows = [{k: r[k] for k in keep if k in r} for r in rows]
            return httpx.Response(200, json={"result": rows})
        body = json.loads(req.content or b"{}")
        if req.method == "POST":
            row = {"sys_id": self._sys_id(), **body}
            if table == CASE:   # defaults a real task-derived table applies on insert
                for k, v in (("active", "true"), ("echo_score", ""), ("echo_level", ""), ("assignment_group", ""), ("work_notes", "")):
                    row.setdefault(k, v)
            self.tables[table].append(row)
            return httpx.Response(201, json={"result": row})
        if req.method == "PATCH":
            row = next((r for r in self.tables[table] if r["sys_id"] == sid), None)
            if row is None:
                return httpx.Response(404, json={"error": {"message": "No Record found"}})
            row.update(body)
            return httpx.Response(200, json={"result": row})
        return httpx.Response(405, json={})

    def transport(self) -> httpx.MockTransport:
        return httpx.MockTransport(self.handle)
