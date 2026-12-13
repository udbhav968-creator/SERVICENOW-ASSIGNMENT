# Using the Now Platform's own features

The code in this repo covers what ServiceNow cannot do out of the box: the eight-plus journey detectors, verification, and the context passport. Everything else should use the platform's own features rather than custom code. This page specifies each one, so a team can build it in a Personal Developer Instance.

Licensing varies: SLAs, notifications, Flow Designer, ATF, UI Builder and Virtual Agent (basic) come with a PDI. Predictive Intelligence, Now Assist and Process Mining may need additional licensing on a production instance; each section says what to fall back to.

## 1. SLA definitions instead of hand-written timers

Two of ECHO's thresholds are really SLAs. Define them on `x_nexus_support_case` (*Service Level Management > SLA Definitions*), so they get pause rules, business calendars, breach notifications and reporting for free.

| SLA definition | Start | Stop | Duration by priority (1 / 2 / 3 / 4) | Same rule in ECHO |
|---|---|---|---|---|
| **Time to confirmed help** | case created | `active` becomes false (the student confirmed help) | 3 / 7 / 14 / 21 days | `drift` (journey drifting) |
| **First meaningful response** | case created, or `assignment_group` changes | `x_nexus_first_action` is true (set by a business rule on the first `ack`, `stf`, `appt` or `sup` event after the handoff, reset on each handoff) | 1 / 2 / 4 / 7 days | `stall` (no progress) |

* **Schedule:** use the university's working calendar (*Schedules*) so weekends and holidays do not count. ECHO's own counters use calendar days; once the SLAs exist, a natural next step is for the `stall` and `drift` detectors to read the SLA's `has_breached` instead of counting days themselves.
* **Pause:** pause *First meaningful response* while the case is waiting on the student (state *Awaiting student*), so departments are not blamed for a student's silence. The `silent` detector covers that side.
* **Breach:** let a breach notify people and show in reports, but do not reassign the case automatically. Reassignment on breach alone just makes loops move faster; the next step comes from ECHO's next best action and a human.

**What SLAs cannot express**, and the reason ECHO exists: loops (the same department twice), a referral marked complete with no help, a student retelling their story, a "no" at check-in, and journeys that keep meeting every individual SLA while the student is passed around.

## 2. Virtual Agent: intake and the check-in

Two topics (*Virtual Agent Designer*):

**Topic: "I need help"** (student front door)
1. Greeting, then a free-text question: "Tell us what is going on, in your own words."
2. Consent controls: two boolean inputs matching `consent_words` and `consent_counselling`, plus "May an AI read your message to route it faster?" (maps to the API's `consent_ai`).
3. Script action: call the NEXUS intake (REST, `POST /api/intake` with `create: false`) or Now Assist where licensed. Show the routing back in plain words: "This looks like *fees and wellbeing*. Financial Aid will contact you within 2 days."
4. **Safety branch**: if the result has `safety: true`, show the 112 and Tele-MANAS 14416 card immediately and hand off to a live agent in the duty counsellor queue. This branch must not depend on the model: the safety override runs after the model, in code.
5. Create the case record (Flow 1 in `../flows/FLOWS.md` does the rest), then show the case number and a "Where is my case?" link.

**Topic: "Did you get the help you needed?"** (Verify)
* Triggered by Flow 4 one day after a `sup` event, as a proactive message (or by notification link if proactive VA is not enabled).
* Two buttons: *Yes, sorted* → `vyes` event and `active = false`. *No, I still need help* → `vno` event, which fires the business rule and raises ECHO's strongest flag within seconds. Optional free text goes in the event note.
* Never mention scores or flags to the student.

## 3. Case-manager workspace (UI Builder)

A configurable workspace, *NEXUS Case Manager*, built in *UI Builder* from the standard record and list page templates.

| Page | Components | Data |
|---|---|---|
| **Today** (landing) | Single-score reports for failing / at risk / confirmed this week; list "Take now" | `x_nexus_support_case` where `echo_level IN failing,risk` and current owner is not the case-manager group, ordered by `echo_score` desc. Capacity rule as in `case_manager_queue` (backend/nexus/orchestrate.py): only as many rows as free slots, the rest in "Overflow" and "Deferred" tabs |
| **Journey** (record page) | Record header with `echo_level` badge; a **timeline** of `x_nexus_case_event` (Activity stream or a list styled as a timeline); **What ECHO found**: related list of `x_nexus_echo_flag` with declarative actions *Confirm* and *False positive* (set `state`); **Next best action** card | Card data from a scripted *data broker* that calls `EchoCore.nextAction(new EchoService().assess(current), urgency)`. The action button runs a server-side UI action that writes the same events as `apply_action` in the Python service |
| **Departments** | Bar list of open load vs capacity per assignment group; count of flagged journeys per group | Reports on `x_nexus_support_case` grouped by `assignment_group` |

Fall back without UI Builder: the same views as lists and a form with related lists in the Core UI, with the Next best action as a UI Macro or form annotation.

## 4. Notifications and events

| Event | Recipients | Content |
|---|---|---|
| `x_nexus.echo.failing` (fired by EchoService) | Case-manager group | Student name, top finding, score, link to the journey. Never the student's own words unless `consent_words` is true |
| Flow 4 check-in | The student | "Did you get the help you needed?" with Yes / No links (or VA proactive topic) |
| SLA breach, *Time to confirmed help* | Department lead and case-manager group | Plain-English summary; ECHO's next best action |

## 5. Understand: Predictive Intelligence or Now Assist

* **Predictive Intelligence** (classification solution on `x_nexus_support_case`): train on past cases' `short_description` + `description` to predict `category` and `primary_department`. Needs a few hundred labelled historic cases. Use the prediction's confidence: below a threshold, fall back to the rules engine and mark the case for triage.
* **Now Assist** (generative): a custom skill with the prompt in `backend/nexus/intake.py` (`PROMPT`), returning the same JSON shape. Keep the validation and the safety override in a Script Include after the skill runs, exactly as the Python intake does.
* **Neither licensed:** the REST call to the NEXUS API, or the keyword rules ported to a Script Include.

## 6. Automated Test Framework

Two generated specs in `../atf/` (from `tools/make_servicenow_assets.py`):

1. Create test **"ECHO core"**: one step, *Run Server Side Script*, Jasmine 3.1, paste `ATF_EchoCore_spec.js`. 19 checks: every crafted edge case and the 8 demo story cases.
2. Create test **"ECHO service"**: one step, *Run Server Side Script*, paste `ATF_EchoService_spec.js`. It creates a case and its events, runs `EchoService.reassess`, and checks the flags, score, idempotency and false-positive handling. ATF rolls back all records.
3. Add both to a suite and schedule it nightly. Run it after any change to the Script Includes.

Both specs also run locally against the glide mock (`node --test servicenow/tests/*.test.js`), which is how this repo checks them in CI.

## 7. Performance Analytics

Indicators (daily collection job on `x_nexus_support_case` and `x_nexus_echo_flag`):

* Journeys failing / at risk (by department, by category)
* **Median days to student-confirmed help** (the headline outcome)
* Share of closed cases confirmed by the student
* Journeys with three or more referrals
* **Flag precision** per detector: `confirmed / (confirmed + false_positive)`. This is the number that tells you which thresholds to tune, and it feeds `/api/learned-weights`.

## 8. Process Mining, and why ECHO is still needed

See [`../../docs/POSITIONING.md`](../../docs/POSITIONING.md). In short: Process Mining shows *the process* is looping, after the fact, across thousands of cases. ECHO shows *this student* is in a loop today and tells a named person what to do. They work well together: Process Mining finds the department pairs that ping-pong most, and those pairs become the first place to fix the process itself.
