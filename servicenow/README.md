# ServiceNow pack

Everything needed to run ECHO inside a ServiceNow instance. Built for a free **Personal Developer Instance** (developer.servicenow.com) so you can try it without any licence.

> **Status.** `EchoCore.js` is tested (`node --test servicenow/tests/parity.test.js`, identical results to the demo on all 38 seeded cases). The other scripts are syntax-checked but **have not been run on a live instance**. Do the smoke test below first and expect to fix small things, such as column names if your Studio adds a `u_` prefix.

## What is in here

| Path | What it is | ServiceNow object |
|---|---|---|
| `schema/tables.json` | Data model: support case (extends `task`), case event, ECHO flag, roles, property, event | Tables, roles, system property, Event Registry |
| `script_includes/EchoCore.js` | The eight detectors as a pure function | Script Include `EchoCore` |
| `script_includes/EchoService.js` | GlideRecord glue: load trail, run core, upsert flags, escalate | Script Include `EchoService` |
| `scheduled_jobs/EchoDailyScan.js` | Daily scan: finds silences and stalls | Scheduled Script Execution |
| `business_rules/OnCaseEventInserted.js` | Re-assess instantly when an event is added | Business Rule (after insert, async) on `x_nexus_case_event` |
| `acls/*.js` | Consent enforcement for counselling events and the student's own words | ACL scripts |
| `flows/FLOWS.md` | The four Flow Designer flows, step by step | Flow Designer |

## Install (about 30 minutes)

1. **Get an instance.** Sign in at developer.servicenow.com, request a Personal Developer Instance, and open *Studio* (All > Studio).
2. **Create the application.** Scope `x_nexus`, name "NEXUS with ECHO".
3. **Create the tables** from `schema/tables.json`: `x_nexus_support_case` (extends *Task*), `x_nexus_case_event`, `x_nexus_echo_flag`. Add the choice lists exactly as written; the single-letter and short-code values matter because the detectors compare them.
4. **Create the roles** `x_nexus.admin`, `x_nexus.case_manager`, `x_nexus.staff`, `x_nexus.counselling`, and a group for the case managers.
5. **System property** `x_nexus.case_manager_group` = the sys_id of that group.
6. **Event Registry**: add `x_nexus.echo.failing`.
7. **Script Includes**: create `EchoCore` and `EchoService`, paste the files. Leave *Client callable* off. In `EchoCore.js` you may delete the last line (`module.exports`), it is only for Node.
8. **Business Rule** on `x_nexus_case_event`: when *after*, insert, advanced, run asynchronously. Paste `OnCaseEventInserted.js`.
9. **Scheduled Script Execution**: daily 06:00. Paste `EchoDailyScan.js`.
10. **ACLs**: two read ACLs (row-level on `x_nexus_case_event`, field-level on `x_nexus_case_event.note`), scripts from `acls/`.

## Load the demo data

From this repository:

```bash
cd backend && pip install -r requirements.txt
export SN_INSTANCE=https://devXXXXX.service-now.com SN_USER=admin SN_PASSWORD='...'
python - <<'PY'
from datetime import date
from nexus.servicenow import SNConfig, ServiceNowClient, seed_instance
from nexus.store import Store
print(seed_instance(ServiceNowClient(SNConfig.from_env()), Store.seeded().cases, date.today()))
PY
```

That creates 38 cases and 195 events. Run it once only (it does not de-duplicate).

## 10-minute smoke test

In *Scripts - Background* (scope `x_nexus`):

```javascript
var gr = new GlideRecord('x_nexus_support_case');
gr.addQuery('number', 'C-1042');           // Ananya Rao, the circular referral
gr.query();
if (gr.next()) {
    var r = new EchoService().assess(gr);   // reads only, writes nothing
    gs.info(JSON.stringify({ level: r.level, score: r.score, kinds: r.findings.map(function (f) { return f.k; }) }));
}
```

Expected: `level: failing`, `score: 100`, kinds `loop, stall, silent, close, retell`. Then run `new EchoService().scanAll()` and check that `x_nexus_echo_flag` has rows, that failing cases are assigned to the case-manager group, and that running it a second time creates nothing new.

If the expected output differs, check in this order: choice values in `event_type` / `actor` / `department`, the `occurred_at` values (the demo seeds relative to today), then column name prefixes.

## Using the Python connector instead

You do not have to run anything inside the instance. The Python service reads and writes the same tables over the Table API:

```bash
export SN_INSTANCE=... SN_USER=... SN_PASSWORD=...     # or SN_TOKEN for OAuth
export SN_CASE_MANAGER_GROUP=<group sys_id>
uvicorn nexus.api:app        # then POST /api/servicenow/sync
```

Use a dedicated integration user with read on the two source tables and write on `x_nexus_echo_flag`, plus write on `echo_score`, `echo_level`, `assignment_group` and `work_notes` of the case. Prefer an OAuth token over basic auth outside a developer instance.

## Design notes

* **Why `task`?** Extending Task gives assignment, SLA, work notes, approvals, and a place in every existing agent workspace for free. A student case then looks like any other work item to the people handling it.
* **Why a separate event table instead of journal entries?** Journal fields are free text. ECHO needs typed, timestamped, filterable events (who, which department, what kind), and an append-only audit trail.
* **Why compute inside the platform?** `EchoCore` has no outbound calls, so student data never leaves the instance for detection. Only the optional Understand step can call an LLM, and that is a Flow step you can swap for Now Assist or remove.
