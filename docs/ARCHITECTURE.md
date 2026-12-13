# Architecture

## One idea

Treat a student's support journey as an **append-only event trail**, and run small, explainable rules over it. Everything else (routing, the dashboard, escalation) is a view on that trail.

```
 Student ──► Understand ──► case + first events ──► ┌──────────────────────────────┐
 (portal,     (LLM or        (ServiceNow            │  Event trail (append-only)   │
  chat, mail)  rules)         x_nexus_support_case) │  x_nexus_case_event          │
                                                    └──────────┬───────────────────┘
                     departments act ──► new events ───────────┤
                                                               ▼
                                          ┌───────────────────────────────────────┐
                    on every insert  ───► │  ECHO (EchoCore): 10 detectors, score │ ◄─── daily scan
                    (business rule)       └──────────┬────────────────────────────┘      (time-based: silence,
                                                     ▼                                    stalls)
                                     x_nexus_echo_flag  +  echo_score / echo_level on the case
                                                     ▼
                      Orchestrate: next best action  ──►  case manager (human)  ──►  verdict on the flag
                                                     ▲                                       │
                      Verify: check-in to the student ◄───────────────────────────────────────┘ (false positives
                      "Did you get the help you needed?"                                        are never re-raised)
```

## Why a daily scan *and* a business rule

Most failures are events that **did not happen**: no reply, no appointment, no follow-up. A trigger on insert can never see those. The business rule catches fast signals (a student answering "no"). The scheduled scan catches slow ones (silence, stalls). Both call the same `EchoService.reassess`.

## Data model (ServiceNow)

| Table | Purpose | Notes |
|---|---|---|
| `x_nexus_support_case` (extends `task`) | One per student request | Inherits number, assignment group, SLA, work notes, `active`. `priority` carries urgency (`ECHO urgency = 5 - priority`). Adds `echo_score`, `echo_level`, consent flags |
| `x_nexus_case_event` | The journey | `event_type`, `department`, `actor`, `note`, `occurred_at`. Append-only |
| `x_nexus_echo_flag` | One row per (case, detector) | `state`: open, acknowledged, resolved, false_positive |

Full column list: [`servicenow/schema/tables.json`](../servicenow/schema/tables.json).

## The detectors, exactly

`day` is "today". `owned` means a case manager was assigned after the last referral; owned journeys do not raise loop, chain or false-completion flags, because the problem they describe has been fixed.

| Key | Weight | Fires when |
|---|---|---|
| `loop` | 35 | A department appears twice in the journey path and the case is not owned |
| `chain` | 25 | 3+ referrals, no support delivered, no loop, not owned |
| `close` | 25 | The referral system recorded "complete" and no support event is at or after it; not owned |
| `vno` | 45 | The student's latest verdict is "not helped", at or after the last support, and no owner assigned since |
| `stall` | 15 + 2 per day since the last action (max 35) | Days since the last meaningful event (ack, outreach, appointment, support, owner, context, referral, request) exceeds the limit: critical 1, high 2, medium 4, low 7. Not evaluated while waiting for the student's check-in |
| `unver` | 12 / 10 | Support recorded and no check-in sent after 2 days / check-in sent and unanswered for 4 days |
| `silent` | 30 high or critical, 20 otherwise | The student's last message is older than the last handoff, and there has been no handoff or staff outreach for 3 days (2 if critical) |
| `retell` | 10 + 5 per repeat | Student messages to *different* departments share ≥ 30% of their keywords (cosine on stemmed, stop-worded tokens, with romanised Hindi normalised: *neend* → sleep, *pareshan* → stress), and neither context was shared nor an owner assigned afterwards |
| `drift` | 20 + 1 per day late (max 35) | No support at all since the first request for longer than 3 days (critical), 7 (high), 14 (medium) or 21 (low), and not owned. Catches journeys that keep moving (so never "stall") but never arrive |
| `quiet` | 8 | Same condition as `silent`, but the student's last message sounded resolved ("thanks", "sorted", "ho gaya"). The next best action is a check-in, not a chase |

**Status.** *Resolved* when the student's latest verdict after the last support is "yes", or, if no support was ever recorded, when the student said "yes" anyway (they sorted it themselves). *Verifying* when support was recorded and the student has not answered. Otherwise *open*.

**Score** = sum of weights × urgency multiplier (low 0.8, medium 1.0, high 1.2, critical 1.4), capped at 100. **Level**: 60+ failing, 25-59 at risk, below 25 on track. One override: a student's own "no" at check-in (`vno`) always makes the journey *failing*, whatever the score, so it always reaches a case manager. A case manager can still overrule it by marking the flag a false positive. A journey the student confirmed is *resolved* and carries no flags.

### Why keyword cosine for "told the same story"

It is fast, explainable ("these two messages share *hostel, fees, sleep*"), needs no model call, and has no privacy cost. The upgrade path is embeddings behind the same interface (`similarity(a, b) -> 0..1`), and the false-positive loop will say whether it is needed.

## Orchestrate: next best action

A fixed priority order, so the recommendation is predictable and auditable:

1. `vno` → reopen with one named case manager
2. `loop`, `chain`, `close` → one owner and a joint meeting with every department involved
3. `silent` → welfare call/SMS if urgency is high or critical, otherwise a nudge with a booked slot
4. `quiet` → a check-in: "did that sort it?"
5. `stall`, `drift` → escalate to the department lead with a 24-hour deadline, citing that department's load and usual reply time
6. `retell` → share the context passport
7. verifying → ask the student whether it worked

**Capacity.** Case managers can only own so many journeys. `case_manager_queue` ranks flagged journeys (failing first, then score, urgency, age) and fills the free slots. Failing journeys that do not fit are reported as **overflow** (a staffing problem a human must see), and at-risk journeys that do not fit are **deferred** to the department lead for a day. Nothing is silently dropped.

## Verify: closing the loop

Support being *recorded* is not the same as the student being *helped*. One day after support is recorded, the student is asked. A "yes" closes the case. A "no" raises the strongest flag. Silence raises `unver` after four days. This is what turns "ticket closed" into "outcome confirmed".

## Replay: how long has a student been waiting?

`replay.py` runs the same `assess` once for every past day of a journey, so a replay frame is by construction what ECHO would have said that day (a test compares every frame of every demo case with a direct `assess` call). A journey's "flagged for N days" is the length of the unbroken run of failing or at-risk days that ends today. If a journey was flagged, recovered and flagged again, only the latest run counts, so the figure never overstates a wait. `/api/insights` adds the total and the longest wait, and `/api/cases/{id}/replay` gives staff the frames with the events of each day, under the same scope and consent rules as the case itself (and it is audit-logged). The offline demo page does the same by moving its own clock back for each call and restoring it; the end-to-end test checks that the page and the API print the same numbers.

## The API as a real service

| Concern | How |
|---|---|
| Persistence | SQLite (`NEXUS_DB`): cases as JSON documents, verdicts, tracking-token hashes, audit log. State survives restarts |
| Access | Locked by default: with no tokens configured, staff endpoints answer 401 (`NEXUS_OPEN_DEMO=1` opens them for a local demo). Bearer tokens per role (`NEXUS_TOKENS`). **Staff** see only journeys that passed through their department, and get the same 404 for "missing" and "not yours". **Case managers** see and act on everything. **Admins** run simulation and sync |
| Students | A private tracking token per case, issued once at intake and stored only as a hash, sent in the `X-Track-Token` header. Intake and tracking are rate-limited per client. `/api/track` shows stage, owner, next step and departments seen; never scores or flags. `/checkin` records yes/no |
| Audit | Every action, verdict, intake, check-in, sync and reset, with actor and role |
| Explain | `ai.py`: `/api/cases/{id}/brief` builds a story, evidence-linked reasons (each finding points at event numbers) and a draft message from fixed templates. Optional Claude rewording (`NEXUS_AI_BRIEFS=1` + key) sees only numbered facts with counselling notes and unconsented student words masked and identifiers redacted; the answer is accepted only if every number and department it mentions appears in the facts, else the templates are used. Critical (urgency 4) cases are never model-written. `/api/insights` is deterministic cohort analytics. Every brief is audit-logged with the engine used |
| Web console | `demo/live.html`, served by the API at `/app`: a plain-JavaScript page that calls the endpoints above. Student-supplied text is only ever set as text (never HTML); `tools/e2e_console.py` checks this with a hostile name and message |
| Learning | Verdicts on flags (`confirmed` / `false_positive`) become training rows; `/api/learned-weights` re-fits weights once 20 cases are judged |

## Days and time zones

ECHO counts **calendar days on the local date**. In ServiceNow, `EchoService` uses `GlideDateTime.getLocalDate()` in the time zone of the user the job runs as, so run the scheduled job as a user set to the university's zone. Without this, an event at 00:30 IST (19:00 UTC the day before) would count on the wrong day: the test suite checks exactly that case.

## Consent and safety

* **Explanations never quote the student.** They are copied into ServiceNow work notes and flag records, which more staff can read than the student's consent covers. The student's own words stay in the event trail, behind the consent rules.
* **Context passport**: structured summary and urgency, plus the departments seen and actions taken, always travel with the case. The student's own words travel only with `consent_words`. A counselling note travels only with `consent_counselling`.
* Enforced twice: the API returns "message withheld" text, and the ServiceNow ACLs (`servicenow/acls/`) hide the same fields from staff.
* **Safety override**: any self-harm language sets urgency to critical, puts Counselling first and shows 112 and Tele-MANAS 14416. It runs after the model, so no model output can lower it.
* **Before any model call**: the student must have opted in (`consent_ai`); phone, email, Aadhaar, PAN, roll and passport numbers are replaced with placeholders; the text is fenced as data and the prompt says to ignore instructions inside it; output is validated, and a route to a staff-only queue (`dos`) is rejected.
* ECHO never contacts the student about a flag. Only humans act on flags.

## Three implementations, one behaviour

| | File | Used for |
|---|---|---|
| Browser | `demo/index.html` | The live demo and reference behaviour |
| Python | `backend/nexus/echo.py` | API, tests, connector to ServiceNow from outside |
| ES5 | `servicenow/script_includes/EchoCore.js` | Runs inside the instance, no outbound calls needed |

`tools/export_parity.py` regenerates the shared fixtures from the demo. Both other implementations are tested against them.

## Known limits

* Thresholds are defaults, tuned only on a synthetic benchmark ([EVALUATION.md](EVALUATION.md)). The evaluation shows the loop detector is the noisiest (legitimate approval round trips); real verdicts should tune it first.
* Keyword similarity misses paraphrase, and handles romanised Hindi only through a small dictionary; Devanagari and other scripts are not matched.
* Day granularity: a critical case waiting 20 hours is not yet "1 day late". Fine for a university; a hospital would want hours.
* The simulated "would the student say yes?" flag (`out`) exists only in the demo and the fake instance. In production the student answers.
