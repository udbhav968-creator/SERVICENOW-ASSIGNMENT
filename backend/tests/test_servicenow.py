"""The connector against an in-memory ServiceNow: read cases, run ECHO, write flags back."""
from datetime import date

import httpx
import pytest

from conftest import load_expected, load_state
from nexus.echo import assess
from nexus.fake_servicenow import CASE, EVENT, FLAG, FakeServiceNow
from nexus.model import Case
from nexus.servicenow import (ServiceNowClient, ServiceNowError, SNConfig, day_offset, load_cases,
                              priority_to_urgency, sync_flags, urgency_to_priority)

TODAY = date(2026, 12, 13)


def instance(page_size=200, group="grp-case-managers"):
    sn = FakeServiceNow()
    sn.seed([Case.from_dict(c) for c in load_state(0)["cases"]], TODAY)
    cfg = SNConfig(instance="https://dev.service-now.com", username="u", password="p", page_size=page_size, case_manager_group=group)
    return sn, ServiceNowClient(cfg, transport=sn.transport())


def case_row(sn, number):
    return next(r for r in sn.tables[CASE] if r["number"] == number)


def flags(sn, number=None):
    sid = case_row(sn, number)["sys_id"] if number else None
    return [f for f in sn.tables[FLAG] if sid is None or f["support_case"] == sid]


def test_priority_mapping_roundtrip():
    assert [priority_to_urgency(p) for p in (1, 2, 3, 4, 5)] == [4, 3, 2, 1, 1]
    assert all(priority_to_urgency(urgency_to_priority(u)) == u for u in (1, 2, 3, 4))
    assert priority_to_urgency("") == 2


def test_day_offset_uses_calendar_days_not_hours():
    assert day_offset("2026-12-13 23:59:59", TODAY) == 0 and day_offset("2026-12-12 00:00:01", TODAY) == -1


def test_cases_read_from_servicenow_are_assessed_exactly_like_the_demo():
    _, client = instance()
    exp = load_expected(0)
    loaded = load_cases(client, TODAY)
    assert len(loaded) == 38
    for ld in loaded:
        a = assess(ld.case, 0)
        assert (a.level, a.score, a.kinds()) == (exp[ld.case.id]["level"], exp[ld.case.id]["score"], exp[ld.case.id]["kinds"]), ld.case.id


def test_pagination_returns_everything():
    _, client = instance(page_size=5)
    assert len(load_cases(client, TODAY)) == 38


def test_first_sync_writes_flags_scores_and_escalates_failing_cases():
    sn, client = instance()
    res = sync_flags(client, TODAY)
    exp = load_expected(0)
    assert res.cases == 38
    assert sorted(res.escalated) == sorted(k for k, v in exp.items() if v["level"] == "failing")
    want_flags = sum(len(v["kinds"]) for v in exp.values() if v["level"] != "resolved")
    assert res.flags_created == want_flags == len([f for f in sn.tables[FLAG]])
    r = case_row(sn, "C-1042")
    assert (r["echo_level"], r["echo_score"]) == ("failing", 100)
    assert r["assignment_group"] == "grp-case-managers" and r["work_notes"].startswith("[ECHO]")
    assert {f["detector"] for f in flags(sn, "C-1042")} == set(exp["C-1042"]["kinds"])
    assert case_row(sn, "C-1060")["echo_level"] == "resolved" and not flags(sn, "C-1060")


def test_sync_is_idempotent():
    sn, client = instance()
    sync_flags(client, TODAY)
    writes_before = [c for c in sn.calls if c[0] != "GET"]
    again = sync_flags(client, TODAY)
    assert (again.flags_created, again.flags_updated, again.flags_resolved, again.escalated) == (0, 0, 0, [])
    assert [c for c in sn.calls if c[0] != "GET"] == writes_before   # not a single extra write


def test_flags_resolve_when_the_journey_is_fixed():
    sn, client = instance()
    sync_flags(client, TODAY)
    sid = case_row(sn, "C-1042")["sys_id"]
    for i, (t, dep, by, note) in enumerate([("esc", "dos", "f", "Owner assigned"), ("sup", "fin", "f", "Fee deferral approved"),
                                            ("vsent", "fin", "sys", "check-in"), ("vyes", "fin", "s", "Yes")]):
        sn.tables[EVENT].append({"sys_id": f"new{i}", "support_case": {"link": "x", "value": sid}, "event_type": t, "department": dep,
                                 "actor": by, "note": note, "occurred_at": f"2026-12-13 10:0{i}:00"})
    res = sync_flags(client, TODAY)
    assert res.flags_resolved == len(load_expected(0)["C-1042"]["kinds"]) and res.escalated == []
    assert all(f["state"] == "resolved" for f in flags(sn, "C-1042"))
    assert case_row(sn, "C-1042")["echo_level"] == "resolved"


def test_human_false_positive_is_never_reopened():
    sn, client = instance()
    sync_flags(client, TODAY)
    loop = next(f for f in flags(sn, "C-1042") if f["detector"] == "loop")
    loop["state"] = "false_positive"                      # case manager's verdict in ServiceNow
    res = sync_flags(client, TODAY)
    assert loop["state"] == "false_positive" and res.suppressed >= 1
    assert sum(1 for f in flags(sn, "C-1042") if f["detector"] == "loop") == 1   # no duplicate raised


def test_false_positive_verdict_changes_the_case_outcome():
    sn, client = instance()
    sync_flags(client, TODAY)
    assert case_row(sn, "C-1070")["echo_level"] == "risk"          # Dev Patel: a loop, nothing else serious
    next(f for f in flags(sn, "C-1070") if f["detector"] == "loop")["state"] = "false_positive"
    sync_flags(client, TODAY)
    r = case_row(sn, "C-1070")
    assert r["echo_level"] == "ok" and int(r["echo_score"]) < 25


def test_acknowledged_flag_stays_acknowledged_when_its_weight_changes():
    sn, client = instance()
    sync_flags(client, TODAY)
    stall = next(f for f in flags(sn, "C-1042") if f["detector"] == "stall")
    stall["state"], stall["weight"] = "acknowledged", 1  # stale weight forces an update
    sync_flags(client, TODAY)
    assert stall["state"] == "acknowledged" and stall["weight"] != 1


def test_recurrence_reopens_a_resolved_flag():
    sn, client = instance()
    sync_flags(client, TODAY)
    stall = next(f for f in flags(sn, "C-1042") if f["detector"] == "stall")
    stall["state"] = "resolved"                          # someone closed it, but the problem persists
    sync_flags(client, TODAY)
    assert stall["state"] == "open"


def test_auth_headers():
    seen = []
    t = httpx.MockTransport(lambda r: (seen.append(r.headers.get("authorization")), httpx.Response(200, json={"result": []}))[1])
    ServiceNowClient(SNConfig(instance="https://x.service-now.com", token="tok"), t).list("incident")
    ServiceNowClient(SNConfig(instance="https://x.service-now.com", username="a", password="b"), t).list("incident")
    assert seen[0] == "Bearer tok" and seen[1].startswith("Basic ")


def test_http_errors_surface_clearly():
    t = httpx.MockTransport(lambda r: httpx.Response(401, json={"error": {"message": "User Not Authenticated"}}))
    with pytest.raises(ServiceNowError, match="401"):
        ServiceNowClient(SNConfig(instance="https://x.service-now.com", token="bad"), t).list("incident")


def test_config_from_env(monkeypatch):
    monkeypatch.setenv("SN_INSTANCE", "https://dev1.service-now.com/")
    monkeypatch.setenv("SN_TOKEN", "t")
    cfg = SNConfig.from_env()
    assert cfg.instance == "https://dev1.service-now.com" and cfg.configured


def test_seeding_an_empty_instance_then_syncing_reproduces_the_demo():
    from nexus.servicenow import seed_instance
    sn = FakeServiceNow()
    client = ServiceNowClient(SNConfig(instance="https://dev.service-now.com", username="u", password="p"), sn.transport())
    out = seed_instance(client, [Case.from_dict(c) for c in load_state(0)["cases"]], TODAY)
    assert out["cases"] == 38 and out["events"] == sum(len(c["ev"]) for c in load_state(0)["cases"])
    res = sync_flags(client, TODAY)
    exp = load_expected(0)
    assert sorted(res.escalated) == sorted(k for k, v in exp.items() if v["level"] == "failing")
    for r in sn.tables[CASE]:
        assert r["echo_level"] == exp[r["number"]]["level"] and int(r["echo_score"]) == exp[r["number"]]["score"]


def test_sn_scope_sets_all_three_tables(monkeypatch):
    monkeypatch.setenv("SN_SCOPE", "x_1234567_nexus")
    monkeypatch.setenv("SN_EVENT_TABLE", "u_custom_events")
    cfg = SNConfig.from_env()
    assert cfg.case_table == "x_1234567_nexus_support_case"
    assert cfg.flag_table == "x_1234567_nexus_echo_flag"
    assert cfg.event_table == "u_custom_events"          # an explicit table still wins


def test_without_sn_scope_tables_keep_defaults(monkeypatch):
    for k in ("SN_SCOPE", "SN_CASE_TABLE", "SN_EVENT_TABLE", "SN_FLAG_TABLE"):
        monkeypatch.delenv(k, raising=False)
    assert SNConfig.from_env().case_table == "x_nexus_support_case"
