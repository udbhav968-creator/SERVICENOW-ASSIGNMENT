"""End-to-end ServiceNow demo with NO instance: seed an in-memory fake, run ECHO, show what was written back.

    python -m nexus.sn_demo
"""
from __future__ import annotations

import sys

from datetime import date

from .fake_servicenow import CASE, FLAG, FakeServiceNow
from .servicenow import ServiceNowClient, SNConfig, seed_instance, sync_flags
from .store import Store


def _utf8_stdout() -> None:
    """Windows consoles and redirected output may use cp1252, which cannot print the arrows in this report."""
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")


def main() -> int:
    _utf8_stdout()
    today = date.today()
    sn = FakeServiceNow()
    client = ServiceNowClient(SNConfig(instance="https://demo.service-now.com", username="demo", password="demo",
                                       case_manager_group="Dean of Students: case managers"), sn.transport())
    with Store.seeded() as st:
        seeded = seed_instance(client, st.cases, today)
    print(f"Seeded the fake instance with {seeded['cases']} cases and {seeded['events']} events.")
    res = sync_flags(client, today)
    print(f"ECHO scan: {res.cases} cases -> {res.flags_created} flags written, {len(res.escalated)} escalated to case managers.\n")
    for r in sorted(sn.tables[CASE], key=lambda r: -int(r["echo_score"] or 0))[:6]:
        fl = [f["headline"] for f in sn.tables[FLAG] if f["support_case"] == r["sys_id"]]
        print(f"{r['number']}  {r['echo_level']:8} {r['echo_score']:>3}  {r['student_name']:<16} -> {r['assignment_group'] or '-'}")
        for h in fl[:3]:
            print(f"            flag: {h}")
    again = sync_flags(client, today)
    print(f"\nRe-running immediately changes nothing: {again.flags_created} created, {again.flags_updated} updated, {len(again.escalated)} escalated.")
    return 0


if __name__ == "__main__":
    raise SystemExit(main())
