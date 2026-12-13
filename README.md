# NEXUS with ECHO

**No student lost. No referral forgotten.**

A university support orchestration engine for the ServiceNow platform. NEXUS gets a student to the right help the first time. ECHO then checks that help actually arrived, and tells a human when it did not.

> A student asks for help, is referred to another department, and never receives it. The referral system says the job is done. ECHO is built to catch exactly that.

| | |
|---|---|
| **Live demo** | [`demo/index.html`](demo/index.html): open it in a browser, no build step. 38 invented students, a simulated clock, click-through journeys |
| **Engine** | [`backend/`](backend): Python, FastAPI, 54 tests |
| **ServiceNow pack** | [`servicenow/`](servicenow): tables, Script Includes, scheduled job, business rule, ACLs, Flow Designer spec |
| **Docs** | [`docs/`](docs): architecture, demo script, judge Q&A |

## The problem

Every department can show it handled its part. Advising referred the student to Counselling, Counselling referred them to Financial Aid, Financial Aid referred them back to Advising, and the ticket in each system reads "complete". Nobody owns the outcome, the student has told the same story three times, and they have stopped replying.

Existing tools measure **activity** (referral sent, ticket closed). Nothing measures **outcome** (did the student get help?). That is the gap.

## What it does

| Layer | Job | Where it lives |
|---|---|---|
| **1. Understand** | Turn a student's own words into a structured request: category, urgency, needs, safety flag, who should act first. Claude when a key is set, deterministic rules otherwise | `backend/nexus/intake.py`, Flow 1 |
| **2. Connect** | Move the case between departments with a *context passport*: what is shared depends on what the student consented to | ACLs, Flow 2 |
| **3. Orchestrate** | Pick the next best action from urgency, days waiting, department load and what was already tried | `backend/nexus/orchestrate.py`, Flow 3 |
| **4. Verify (ECHO)** | Watch the whole journey, ask the student whether help arrived, flag failures to a human case manager | `echo.py`, `EchoCore.js`, Flow 4 |

### The eight ECHO detectors

Circular referral · long referral chain · marked complete but nobody helped · stalled case (limit depends on urgency) · student went quiet after handoff · student retold the same story to different departments · student says the help didn't work · help recorded but never verified.

Each one is a small, explainable rule over the event trail, not a black box. A case manager sees *why* a journey is flagged and can mark a flag as a false positive, which ECHO then respects. Details and exact thresholds: [`docs/ARCHITECTURE.md`](docs/ARCHITECTURE.md).

## Run it

```bash
# 1. The demo: just open it
open demo/index.html            # or double-click it

# 2. The engine and API
cd backend
pip install -r requirements.txt
python -m pytest -q             # 54 tests
python -m nexus.cli             # what ECHO sees in the seeded data
python -m nexus.sn_demo         # full ServiceNow round trip against an in-memory fake instance
uvicorn nexus.api:app --reload  # http://localhost:8000/docs

# 3. The ServiceNow-side engine
node --test servicenow/tests/parity.test.js
```

Optional: `export ANTHROPIC_API_KEY=...` switches the Understand layer from rules to Claude. Set `NEXUS_MODEL` to choose the model. Without a key everything still works.

Connect a real instance: set `SN_INSTANCE`, `SN_USER`, `SN_PASSWORD` (or `SN_TOKEN`), then `POST /api/servicenow/sync`. See [`servicenow/README.md`](servicenow/README.md).

## How it is verified

The same detector rules exist in three places: the browser demo, the Python engine, and the ServiceNow Script Include. They are kept honest by one shared fixture:

```
demo/index.html  ──(tools/export_parity.py)──►  38 cases + what the demo computed for them
                                                        │
                    ┌───────────────────────────────────┼──────────────────────────┐
                    ▼                                   ▼                          ▼
        Python engine (pytest)           EchoCore.js (node --test)     ServiceNow connector round trip
        same level, score, findings,     same level, score, findings   seed fake instance → scan → flags
        path and next action, day 0 + 3                                match the demo
```

* **54 Python tests**: every detector, scoring boundaries, consent, intake (including a safety override that no model output can bypass), the API, and the connector against a fake ServiceNow Table API (pagination, auth, idempotent re-runs, false-positive handling, recurrence).
* **5 Node tests** for the ServiceNow-side engine.
* Changing a threshold in one place without the others fails a test.

### What is not verified

Be straight about this when presenting:

* The ServiceNow scripts (`EchoService.js`, business rule, scheduled job, ACLs) are syntax-checked and their core logic is tested, but they have **not been run on a live instance**. `servicenow/README.md` has a 10-minute smoke test.
* The Claude intake path is tested with an injected fake client, not a live API call.
* All data is synthetic. Detector thresholds are reasonable defaults, not tuned on real cases; the false-positive feedback loop is how they would be.

## Repo map

```
demo/                 single-file interactive prototype (the pitch)
backend/nexus/        echo.py  orchestrate.py  intake.py  simulate.py  api.py
                      servicenow.py  fake_servicenow.py  sn_demo.py  cli.py
backend/tests/        54 tests + fixtures exported from the demo
servicenow/           schema, Script Includes, scheduled job, business rule, ACLs, flows
docs/                 ARCHITECTURE  DEMO_SCRIPT  JUDGES_QA
tools/                export_parity.py (regenerates the shared fixtures)
```

## Privacy by design

* Flags go to a human case manager, never to the student, and nothing is automated at the student without a person in the loop.
* The student chooses whether departments see their own words and whether counselling may share a note. Both are enforced by ACLs, not just by the UI.
* Safety language at intake forces critical urgency and shows 112 and Tele-MANAS (14416). This override is applied *after* any model runs, so a model cannot talk it down.
* The event trail is append-only, which doubles as the audit log. Designed with India's DPDP Act 2023 in mind; this is an engineering design, not legal advice.

## Roadmap

Tune thresholds from real false-positive data · Virtual Agent as the student front door · Performance Analytics dashboards · Now Assist for the Understand step where licensed · multi-language intake · a student-facing "where is my case" page that shows the owner and next step.
