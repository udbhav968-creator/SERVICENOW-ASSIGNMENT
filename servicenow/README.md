# ServiceNow pack

Everything needed to run ECHO inside a ServiceNow instance. Built for a free **Personal Developer Instance** (developer.servicenow.com) so you can try it without any licence.

> **Status.** Every script here runs in CI against an in-memory imitation of the ServiceNow server APIs (`servicenow/tests/glide_mock.js`): `EchoCore`, the real `EchoService.js`, both ATF specs and the demo-data loader. All reproduce the browser demo on its 38 cases. A mock is not ServiceNow, so do the 10-minute smoke test below on a real instance before you rely on it, and expect small fixes such as column name prefixes.

## What is in here

| Path | What it is | ServiceNow object |
|---|---|---|
| `schema/tables.json` | Data model: support case (extends `task`), case event, ECHO flag, roles, property, event | Tables, roles, system property, Event Registry |
| `script_includes/EchoCore.js` | The detectors, scoring and next best action as pure functions | Script Include `EchoCore` |
| `script_includes/EchoService.js` | GlideRecord layer: batched reads, upsert flags (race-safe), escalate | Script Include `EchoService` |
| `scheduled_jobs/EchoDailyScan.js` | Daily scan: finds silences, stalls and drifting journeys | Scheduled Script Execution |
| `business_rules/OnCaseEventInserted.js` | Re-assess instantly when an event is added | Business Rule (after insert, async) on `x_nexus_case_event` |
| `acls/*.js` | Consent enforcement for counselling events and the student's own words | ACL scripts |
| `atf/*.js` | Generated ATF specs: engine edge cases, and a record-level service test | ATF *Run Server Side Script* steps |
| `seed/seed_demo_data.js` | Generated loader for the 38 demo cases, dated relative to today | Scripts - Background |
| `flows/FLOWS.md` | The four Flow Designer flows, step by step | Flow Designer |
| `platform/PLATFORM_FEATURES.md` | SLAs, Virtual Agent topics, UI Builder workspace, notifications, Predictive Intelligence / Now Assist, ATF, Performance Analytics | Configuration specs |
| `sdk-app/` | The whole app as a ServiceNow SDK (Fluent) project: install, demo data and a live check with `npm` commands | Scoped application |
| `RUNBOOK.md` | Generated, click-by-click install with checkboxes and a results table (the manual alternative) | — |
| `tests/` | Node tests: parity with the demo, the glide mock, the service, the generated assets | CI only |

## Install

**Recommended, about 10 minutes: [`sdk-app/`](sdk-app/README.md).** Nine commands install the complete app with the official ServiceNow SDK, load the demo data and run a live check that prints PASS or FAIL per item. It finds your scope by itself.

**By hand, about 40 minutes: [`RUNBOOK.md`](RUNBOOK.md)**: every table, column, choice, role and script in order, with checkboxes and a results table to fill in. It is generated from `schema/tables.json`. The summary below is for orientation.

> **Your scope will not be `x_nexus`.** On a developer instance Studio gives the app a scope with your company code, like `x_1234567_nexus`. Below, read `x_nexus` as that scope. Set it once in `EchoService.js` (`SCOPE: '...'`) and, for the Python connector, as `SN_SCOPE`. Run `new EchoService().checkInstall()` to confirm the two agree.

1. **Get an instance.** Sign in at developer.servicenow.com, request a Personal Developer Instance, and open *Studio* (All > Studio).
2. **Create the application.** Scope `x_nexus`, name "NEXUS with ECHO".
3. **Create the tables** from `schema/tables.json`: `x_nexus_support_case` (extends *Task*), `x_nexus_case_event`, `x_nexus_echo_flag`. Add the choice lists exactly as written; the single-letter and short-code values matter because the detectors compare them.
4. **Create the roles** `x_nexus.admin`, `x_nexus.case_manager`, `x_nexus.staff`, `x_nexus.counselling`, and a group for the case managers.
5. **System property** `x_nexus.case_manager_group` = the sys_id of that group.
6. **Event Registry**: add `x_nexus.echo.failing`.
7. **Script Includes**: create `EchoCore` and `EchoService`, paste the files. Leave *Client callable* off. In `EchoCore.js` you may delete the last line (`module.exports`), it is only for Node.
8. **Business Rule** on `x_nexus_case_event`: Advanced ✔, When = *async*, Insert ✔. Paste `OnCaseEventInserted.js`.
9. **Scheduled Script Execution**: daily 06:00. Paste `EchoDailyScan.js`. Set **Run as** to a user whose time zone is the university's (for example Asia/Kolkata): ECHO counts days on that user's local calendar.
10. **ACLs**: two read ACLs (row-level on `x_nexus_case_event`, field-level on `x_nexus_case_event.note`), scripts from `acls/`.
11. **Unique index** on `x_nexus_echo_flag` (`support_case`, `detector`). EchoService relies on it to stay correct when the business rule and the daily scan assess the same case at the same moment.
12. **ATF**: two tests, each one *Run Server Side Script* step, from `atf/` (see `platform/PLATFORM_FEATURES.md` §6).

## Load the demo data

**Inside the instance (no Python needed):** open *Scripts - Background*, choose scope `x_nexus`, paste `seed/seed_demo_data.js` and run it. It creates 38 cases and their events, dated relative to today. Then run `new EchoService().scanAll()`.

**From outside, over the Table API:**

```bash
cd backend && pip install -r requirements.txt
export SN_INSTANCE=https://devXXXXX.service-now.com SN_USER=admin SN_PASSWORD='...' SN_SCOPE=x_1234567_nexus
python - <<'PY'
from datetime import date
from nexus.servicenow import SNConfig, ServiceNowClient, seed_instance
from nexus.store import Store
print(seed_instance(ServiceNowClient(SNConfig.from_env()), Store(":memory:").cases, date.today()))
PY
```

Either way, run it once only: neither checks for duplicates.

## 10-minute smoke test

In *Scripts - Background* (scope `x_nexus`):

```javascript
var svc = new EchoService();
var gr = new GlideRecord(svc.CASE);
gr.addQuery('number', 'C-1042');           // Ananya Rao, the circular referral
gr.query();
if (gr.next()) {
    var r = svc.assess(gr);                 // reads only, writes nothing
    gs.info(JSON.stringify({ level: r.level, score: r.score, kinds: r.findings.map(function (f) { return f.k; }) }));
}
```

Expected: `level: failing`, `score: 100`, kinds `loop, stall, silent, drift, close, retell`. Then run `new EchoService().scanAll()` and check that `x_nexus_echo_flag` has rows, that failing cases are assigned to the case-manager group, and that running it a second time creates nothing new.

If the expected output differs, check in this order: choice values in `event_type` / `actor` / `department`, the `occurred_at` values (the demo seeds relative to today), then column name prefixes.

## Using the Python connector instead

You do not have to run anything inside the instance. The Python service reads and writes the same tables over the Table API:

```bash
export SN_INSTANCE=... SN_USER=... SN_PASSWORD=...     # or SN_TOKEN for OAuth
export SN_SCOPE=x_1234567_nexus                         # your app's scope, as Studio shows it
export SN_CASE_MANAGER_GROUP=<group sys_id>
uvicorn nexus.api:app        # then POST /api/servicenow/sync
```

Use a dedicated integration user with read on the two source tables and write on `x_nexus_echo_flag`, plus write on `echo_score`, `echo_level`, `assignment_group` and `work_notes` of the case. Prefer an OAuth token over basic auth outside a developer instance.

## Design notes

* **Why `task`?** Extending Task gives assignment, SLA, work notes, approvals, and a place in every existing agent workspace for free. A student case then looks like any other work item to the people handling it.
* **Why a separate event table instead of journal entries?** Journal fields are free text. ECHO needs typed, timestamped, filterable events (who, which department, what kind), and an append-only audit trail.
* **Why compute inside the platform?** `EchoCore` has no outbound calls, so student data never leaves the instance for detection. Only the optional Understand step can call an LLM, and that is a Flow step you can swap for Now Assist or remove.
