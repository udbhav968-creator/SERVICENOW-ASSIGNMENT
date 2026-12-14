# NEXUS with ECHO

[![ci](https://github.com/udbhav968-creator/SERVICENOW-ASSIGNMENT/actions/workflows/ci.yml/badge.svg)](https://github.com/udbhav968-creator/SERVICENOW-ASSIGNMENT/actions/workflows/ci.yml)

**No student lost. No referral forgotten.**

A support orchestration engine for universities, built for the ServiceNow platform. NEXUS gets a student to the right help the first time. ECHO then checks that the help actually arrived, and tells a human when it did not.

> A student asks for help, is referred to another department, and never receives it. Every office closes its own ticket, so the referral system says the job is done. ECHO is built to catch exactly that.

![Command center: 6 support journeys are failing right now](docs/img/command-center.png)

| | |
|---|---|
| **Live demo** | **https://udbhav968-creator.github.io/SERVICENOW-ASSIGNMENT/** (once Pages is switched on, see [DEPLOY.md](docs/DEPLOY.md)), or open [`demo/index.html`](demo/index.html) locally. 38 invented students, a simulated clock, journeys you can click through, a student view |
| **Hosted API** | One-click Render Blueprint ([`render.yaml`](render.yaml)); interactive docs at `/docs` with an Authorize button. Setup: [docs/DEPLOY.md](docs/DEPLOY.md) |
| **Engine and API** | [`backend/`](backend): Python and FastAPI, with SQLite, role-based access, an evaluation harness and a test suite at 97% line coverage |
| **ServiceNow pack** | [`servicenow/`](servicenow): tables, Script Includes, scheduled job, business rule, ACLs, ATF, demo loader, flows and platform specs, all run in CI against a glide mock; [`servicenow/sdk-app`](servicenow/sdk-app/README.md) packages them as a ServiceNow SDK app that installs with `npm run deploy`, **installed and smoke-tested on a developer instance (7 of 7 checks)** |
| **Audit** | [`docs/AUDIT.md`](docs/AUDIT.md): what a deep audit found, what was fixed, and what is still unverified |
| **Docs** | [Architecture](docs/ARCHITECTURE.md) · [Evaluation](docs/EVALUATION.md) · [Positioning vs Process Mining](docs/POSITIONING.md) · [Demo script](docs/DEMO_SCRIPT.md) · [Judge Q&A](docs/JUDGES_QA.md) · [Problem survey](docs/SURVEY.md) |

## The problem

Advising refers the student to Counselling, Counselling refers them to Financial Aid, and Financial Aid sends them back to Advising. Every ticket reads "complete", yet nobody owns the outcome. The student has told the same story three times and has stopped replying.

Existing tools measure **activity**: a referral was sent, a ticket was closed. Nothing measures the **outcome**: whether the student got help. NEXUS fills that gap.

## How it works

![Architecture](docs/img/architecture.svg)

| Layer | Job | Where it lives |
|---|---|---|
| **1. Understand** | Turn a student's own words into a structured request: category, urgency, needs, a safety flag, and who should act first. Uses Claude only when the student consents, and only after phone numbers, emails, Aadhaar, PAN, roll and passport numbers are removed by pattern matching. Otherwise deterministic rules, which also know a small set of common romanised Hindi words | `backend/nexus/intake.py`, Flow 1, Virtual Agent |
| **2. Connect** | Move the case between departments with a **context passport**. The student decides what is shared, and ACLs enforce it | `servicenow/acls/`, the API's consent rules, Flow 2 |
| **3. Orchestrate** | Pick the next best action from urgency, days waiting, department load and what was already tried. Case managers get a queue that respects how many cases they can actually hold | `orchestrate.py`, `EchoCore.nextAction`, Flow 3 |
| **Explain** | A plain-language brief for any journey: a short story, each ECHO finding linked to the exact events that triggered it, a recommended next step and a draft message to the student (`GET /api/cases/{id}/brief`). Built from fixed templates by default. With `NEXUS_AI_BRIEFS=1` and an API key, Claude may reword the story and message only: it sees a numbered, consent-filtered, redacted fact list (never counselling notes), and its answer is thrown away in favour of the templates if it cites a number or department that is not in the facts. Critical cases are never model-written. `GET /api/insights` shows where journeys fail (hotspot departments, common handoffs), with no model involved | `backend/nexus/ai.py` |
| **Replay** | Replays any journey day by day with the same engine, so staff and judges see the first day ECHO would have flagged it and how long flagged students have been waiting (`GET /api/cases/{id}/replay`, `waiting` in `/api/insights`). Also in the offline demo page and as a 10-step guided tour in the live console | `replay.py`, `demo/live.html`, `demo/index.html` |
| **4. Verify (ECHO)** | Watch the whole journey, ask the student whether help arrived, and flag failures to a human case manager | `echo.py`, `EchoCore.js`, `EchoService.js`, Flow 4 |

### The ten ECHO detectors

| Detector | Fires when |
|---|---|
| Circular referral | A department appears twice in the journey and nobody owns the case |
| Long referral chain | 3 or more handoffs and no support delivered |
| False completion | The referral system said "complete" but no support was recorded |
| Stalled | No meaningful staff action for longer than the urgency allows (1, 2, 4 or 7 days) |
| Journey drifting | No support since the first request for 3, 7, 14 or 21 days. This catches journeys that keep moving but never arrive |
| Went quiet | No reply from the student since the last handoff |
| Possibly sorted | Went quiet, but the last message sounded resolved: check in rather than chase |
| Told the same story | Near-identical messages to different departments (keyword overlap; a small romanised-Hindi dictionary) |
| Help didn't work | The student answered "no" at check-in |
| Unverified | Support was recorded but nobody asked the student |

Each detector is a small, explainable rule, not a black box. Explanations never quote the student, because they are copied into work notes that more staff can read than the student's consent covers. A case manager sees *why* a journey is flagged and can mark a flag as a false positive, which ECHO then respects permanently. Those verdicts are also training data: `/api/learned-weights` re-fits the weights from them. The exact rules are in [ARCHITECTURE.md](docs/ARCHITECTURE.md).

<table><tr>
<td><img src="docs/img/journey.png" alt="A journey map showing a circular referral"></td>
<td><img src="docs/img/student-view.png" alt="The student's view: where is my case, did you get help"></td>
</tr></table>

## How well it works

There is no public dataset of labelled student-support journeys, so [`nexus/evaluate.py`](backend/nexus/evaluate.py) generates 960 journeys from 16 scenario types (8 that truly failed, 8 that are fine, including tricky ones like a legitimate approval round trip) and scores ECHO like a classifier. Full report: [docs/EVALUATION.md](docs/EVALUATION.md).

| | Precision | Recall | False-positive rate |
|---|---|---|---|
| Alert (failing) | 100% | 80% | 0% |
| Watchlist (failing or at risk) | 86% | 99% | 16% |

* Ping-pong referrals are alerted after a median of **3 days**, and a student going silent after a handoff after 2.
* **Learning from verdicts:** on held-out journeys, F1 rises from **88%** with the hand-set weights to **96%** with learned weights.
* **Fairness:** a simulated low-access cohort (students who reply days later) gets no more false alarms than others. The table is in the report, and CI fails if a gap above 10 points appears.
* **What the evaluation found:** circular-referral flags are only 63% precise, because legitimate approval round trips look like loops. Those journeys reach the watchlist, never an alert. This is the first threshold to tune with real data.

These numbers measure ECHO against our own definition of failure. They catch regressions and show which detectors are noisy. They are not evidence from real students.

## Run it

**Full stack in one command:** the same server also serves a web console at `/app/live.html` (opened by `/`). It uses the real API: dashboard, queue, insights, case view with the evidence-linked brief, actions, student intake and the student tracker. `demo/index.html` is the separate self-contained demo that needs no server. A step-by-step guide for non-engineers is in [`docs/guide/`](docs/guide/) (`NEXUS-ECHO-Project-Guide.html` and `.docx`).

```bash
# 1. The demo: just open it
open demo/index.html                 # macOS;  Windows: start demo\index.html

# 2. The engine and API
cd backend
pip install -r requirements.lock     # exact tested versions (Python 3.11-3.13); on 3.10 use requirements.txt
python -m pytest -q
python -m nexus.cli                  # what ECHO sees in the demo data
python -m nexus.evaluate             # precision, recall, fairness, learned weights
python -m nexus.sn_demo              # ServiceNow round trip against an in-memory fake instance
NEXUS_OPEN_DEMO=1 uvicorn nexus.api:app --reload    # console: http://localhost:8000  ·  API docs: http://localhost:8000/docs
#   Windows PowerShell:  $env:NEXUS_OPEN_DEMO="1"; uvicorn nexus.api:app --reload

# 3. The ServiceNow scripts
node --test servicenow/tests/*.test.js   # parity, EchoService on a glide mock, ACLs, ATF specs, loader
```

**API security.** The API is locked by default: with no `NEXUS_TOKENS`, every staff endpoint answers 401. `NEXUS_OPEN_DEMO=1` opens it for a local demo, with every caller an admin. For anything else, set tokens:

```bash
export NEXUS_TOKENS="cm-secret=case_manager::Priya,fin-secret=staff:fin:Ravi,admin-secret=admin"
export NEXUS_DB=nexus.db                 # SQLite file; state survives restarts
export NEXUS_CORS_ORIGINS=https://your-portal.example   # default allows any origin
export ANTHROPIC_API_KEY=...             # optional: Claude for intake, only when the student consents
export NEXUS_AI_BRIEFS=1                 # optional: let Claude reword case briefs (off by default)
```

* **Roles:** staff see only the journeys that passed through their own department. Case managers see everything and act. Admins run the simulation and the ServiceNow sync. Students use a private tracking token, sent in the `X-Track-Token` header (or `?token=`, which is less private because URLs end up in logs), to see who has their case and to answer "did you get help?".
* **Abuse limits:** intake and tracking are rate-limited per client address (`NEXUS_INTAKE_LIMIT`, `NEXUS_TRACK_LIMIT` per 10 minutes). The limiter is in-memory, so behind several workers enforce limits at the gateway too.
* **Connect a ServiceNow instance:** set `SN_INSTANCE`, `SN_USER`/`SN_PASSWORD` (or `SN_TOKEN`), `SN_SCOPE` (your app scope, e.g. `x_1234567_nexus`) and `SN_TIMEZONE` (default `Asia/Kolkata`), then `POST /api/servicenow/sync`. Alternatively, install the app inside the instance with nine commands: see [`servicenow/sdk-app/`](servicenow/sdk-app/README.md).

## How it is verified

The same detector rules live in three places, and one shared fixture keeps them honest:

```
demo/index.html ──(tools/export_parity.py)──► 38 cases + what the demo computed for them
tools/make_crafted_fixture.py ──────────────► 11 edge cases (Hinglish, drift, "thanks, sorted"...)
                                                      │
          ┌───────────────────────────────────────────┼───────────────────────────────────┐
          ▼                                           ▼                                   ▼
 Python engine and API (pytest)        EchoCore.js and EchoService.js        ATF specs and in-instance loader
 level, score, findings, path,         (node, on a glide mock)               (generated from the same fixtures,
 next action: day 0 and day 3          same results, same explanations        run on the glide mock in CI)
```

* **Python tests (97% line coverage):** every detector, scoring boundaries, consent and roles, the locked default, rate limits, the student tracker, the capacity queue, the audit log, persistence across restarts, PII redaction, prompt-injection resistance, time zones, the connector against a fake Table API (pagination, auth, idempotence, false positives, recurrence), quality gates on the evaluation, and one regression test per audit finding.
* **Differential fuzzing:** thousands of random journeys (emoji, Devanagari, empty text, unknown or hostile department codes such as `constructor`) through Python, `EchoCore.js` and the demo engine must agree exactly. It runs on every CI build.
* **Node tests:** the real `EchoService.js`, unmodified, scans the 38 demo cases on a glide mock and writes exactly the demo's results. They also cover the local-date (IST) fix, race-safe inserts, batched reads, both ACLs in every combination of role, author and consent, and the generated ATF specs (which must call `jasmine.getEnv().execute()`, as ATF requires).
* Key guarantees were checked by breaking them on purpose: thresholds, idempotence, consent masking, role limits, the timezone fix, the privacy of explanations and the ATF execute line. Each break makes a test fail.
* Lint (ruff), dependency audit (pip-audit: no known vulnerabilities at audit time), and an axe-core accessibility scan of every demo view (no WCAG A/AA violations).

### What is not verified

Be straight about this when presenting:

* **ServiceNow: smoke-tested live, not fully tested.** On 2026-12-14 the SDK app was installed on a free Personal Developer Instance with SDK 4.15.0 (`npm run setup`, `build`, `deploy`, `demo:group`, `demo:data`, `verify`, all exit 0). `npm run verify` printed **7 passed, 0 failed**: the three tables exist, the case-manager group resolves, 38 cases and 195 events loaded, all 38 journeys gave the same level on the instance as in the demo and the Python engine, the scan wrote 34 flags, 6 of 6 failing journeys were assigned to the case-manager group, and a second scan changed nothing. Not yet done on the instance: the two ATF tests, the nightly scheduled job running by itself, role-by-role access checks through the UI, the Flow Designer flows, and a screen recording. The run was one smoke test on one developer instance, not a production deployment. The CI tests still run against a mock of the platform's APIs. [`docs/AUDIT.md`](docs/AUDIT.md) lists what was confirmed and what was not.
* The Claude intake path and the Claude case brief are tested with a fake client, not a live API call. Their safeguards (consent masking, redaction, grounding check, fallback) are tested; the quality of real model wording has not been measured.
* All data is synthetic, including the evaluation benchmark. The detector thresholds are defaults, not tuned on real cases. Run the [survey](docs/SURVEY.md) to get real evidence of the problem.

## Repo map

```
demo/                  single-file interactive prototype (the pitch)
backend/nexus/         echo.py  orchestrate.py  intake.py  simulate.py  evaluate.py
                       api.py  auth.py  store.py  servicenow.py  fake_servicenow.py  sn_demo.py  cli.py
backend/tests/         tests + fixtures exported from the demo
servicenow/            schema  script_includes  scheduled_jobs  business_rules  acls  atf  seed
                       flows  platform  tests (glide mock and Node tests)
docs/                  AUDIT  ARCHITECTURE  DEPLOY  EVALUATION  POSITIONING  DEMO_SCRIPT  JUDGES_QA  SURVEY  img/
tools/                 export_parity.py  make_crafted_fixture.py  make_servicenow_assets.py
                       fuzz_engines.py  check_demo_privacy.py
```

## Privacy and safety by design

* Flags go to a human case manager, never to the student. ECHO never messages a student about a flag.
* The student chooses whether departments may read their own words, whether counselling may share a note, and whether an AI may read their message. The ACLs and the API enforce the first two; nothing goes to a model without the third.
* Personal identifiers are stripped before any model call, by pattern matching: phone, email, Aadhaar, PAN, roll and passport numbers. **Names, addresses and anything unusual are not removed**, which is why the AI also needs the student's explicit consent. The student's text is fenced as data, and model output that routes a case to a staff-only queue is rejected.
* Safety language forces critical urgency and shows 112 and Tele-MANAS (14416). This runs after the model, so no model output can lower it.
* The event trail is append-only and every staff action is audited. The design has India's DPDP Act 2023 in mind; this is an engineering design, not legal advice.

## Roadmap

Run the ATF tests and record a screen capture on the live instance · tune thresholds from real verdicts (loop first) · Virtual Agent front door and check-in · UI Builder workspace · Performance Analytics dashboards · embeddings for paraphrase and non-Latin-script matching · per-student contact preferences for low-access students.
