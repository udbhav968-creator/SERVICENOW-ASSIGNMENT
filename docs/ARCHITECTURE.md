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
                    on every insert  ───► │  ECHO (EchoCore): 8 detectors + score │ ◄─── daily scan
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
| `stall` | 15 + 2×days late (max 35) | Days since the last meaningful event (ack, outreach, appointment, support, owner, context, referral, request) exceeds the limit: critical 1, high 2, medium 4, low 7. Not evaluated while waiting for the student's check-in |
| `unver` | 12 / 10 | Support recorded and no check-in sent after 2 days / check-in sent and unanswered for 4 days |
| `silent` | 30 high or critical, 20 otherwise | The student's last message is older than the last handoff, and there has been no handoff or staff outreach for 3 days (2 if critical) |
| `retell` | 10 + 5 per repeat | Student messages to *different* departments share ≥ 30% of their keywords (cosine on stemmed, stop-worded tokens), and context was not shared afterwards |

**Score** = sum of weights × urgency multiplier (low 0.8, medium 1.0, high 1.2, critical 1.4), capped at 100. **Level**: 60+ failing, 25-59 at risk, below 25 on track. A journey the student confirmed is *resolved* and carries no flags.

### Why keyword cosine for "told the same story"

It is fast, explainable ("these two messages share *hostel, fees, sleep*"), needs no model call, and has no privacy cost. The upgrade path is embeddings behind the same interface (`similarity(a, b) -> 0..1`), and the false-positive loop will say whether it is needed.

## Orchestrate: next best action

A fixed priority order, so the recommendation is predictable and auditable:

1. `vno` → reopen with one named case manager
2. `loop`, `chain`, `close` → one owner and a joint meeting with every department involved
3. `silent` → welfare call/SMS if urgency is high or critical, otherwise a nudge with a booked slot
4. `stall` → escalate to the department lead with a 24-hour deadline, citing that department's load and usual reply time
5. `retell` → share the context passport
6. verifying → ask the student whether it worked

## Verify: closing the loop

Support being *recorded* is not the same as the student being *helped*. One day after support is recorded, the student is asked. A "yes" closes the case. A "no" raises the strongest flag. Silence raises `unver` after four days. This is what turns "ticket closed" into "outcome confirmed".

## Consent and safety

* **Context passport**: structured summary and urgency, plus the departments seen and actions taken, always travel with the case. The student's own words travel only with `consent_words`. A counselling note travels only with `consent_counselling`.
* Enforced twice: the API returns "message withheld" text, and the ServiceNow ACLs (`servicenow/acls/`) hide the same fields from staff.
* **Safety override**: any self-harm language sets urgency to critical, puts Counselling first and shows 112 and Tele-MANAS 14416. It runs after the model, so no model output can lower it.
* ECHO never contacts the student about a flag. Only humans act on flags.

## Three implementations, one behaviour

| | File | Used for |
|---|---|---|
| Browser | `demo/index.html` | The live demo and reference behaviour |
| Python | `backend/nexus/echo.py` | API, tests, connector to ServiceNow from outside |
| ES5 | `servicenow/script_includes/EchoCore.js` | Runs inside the instance, no outbound calls needed |

`tools/export_parity.py` regenerates the shared fixtures from the demo. Both other implementations are tested against them.

## Known limits

* Thresholds are defaults, not tuned. The flag verdicts (`false_positive` vs resolved) are the data to tune them.
* Keyword similarity misses paraphrase and non-English text.
* Day granularity: a critical case waiting 20 hours is not yet "1 day late". Fine for a university; a hospital would want hours.
* The simulated "would the student say yes?" flag (`out`) exists only in the demo and the fake instance. In production the student answers.
