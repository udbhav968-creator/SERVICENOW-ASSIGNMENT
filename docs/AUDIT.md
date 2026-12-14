# Deep audit and QA

**Date:** 13 December 2026 · **Scope:** the whole repository: demo, Python engine and API, ServiceNow pack, tools and docs · **Auditor:** the same assistant that wrote the code.

That last point matters. This is a self-audit, not an independent review. To compensate, the audit leaned on methods that do not depend on the author's judgement: differential fuzzing between three independent implementations, mutation checks (breaking a guarantee on purpose to see whether a test notices), checking platform assumptions against ServiceNow's documentation, and automated tools (ruff, pip-audit, axe-core, coverage). An independent review by someone who has not seen the code is still recommended before relying on it.

## Summary

| | |
|---|---|
| Findings | **18**: 6 privacy and security issues (A-1, A-3 to A-7), 7 correctness bugs (A-2, A-8 to A-10, A-14, A-16, A-17), 5 quality issues (A-11 to A-13, A-15, A-18). IDs match the regression test names and the audit commit messages. A-14 to A-16 came from a second pass on the install path; A-17 and A-18 from a third pass over the code added afterwards (AI brief, insights, web console) |
| Fixed | All 18; all but A-4 with a regression test or an automated check in CI |
| Still unverified | The ATF tests, role-by-role access and the nightly job on a live ServiceNow instance (the install and smoke test did pass live); ECHO's accuracy on real students. See [What is still unverified](#what-is-still-unverified) |
| Test state at audit end | 136 Python tests (97% line coverage, which now includes the AI brief and replay), 36 Node tests, differential fuzzing of the three engines on every build (3,000 journeys, including empty and odd ones), the live console's end-to-end test with an axe-core WCAG 2.1 A/AA scan, lint clean, and no known dependency vulnerabilities (pip-audit re-run on the locked requirements) |

## Method

| Technique | What it does | What it found |
|---|---|---|
| Differential fuzzing (`tools/fuzz_engines.py`) | The same random journeys run through the Python engine, `EchoCore.js` and the demo's engine; any difference or crash fails the run. Inputs include emoji, Devanagari, empty text, 300-character messages, events in the future, and unknown or hostile department codes (`""`, `xyz`, `constructor`, `__proto__`) | A-1, A-2 (plus a bug introduced during the fix, caught before it shipped). After the third pass the generator also produces cases with no events, only non-action events and future-dated events, which found A-17 |
| Fuzzer self-check | A one-point change was planted in `EchoCore` to confirm the fuzzer can see differences | 532 differences out of 3,000 journeys: the fuzzer works |
| Privacy trace | Followed the student's own words from intake to every place they could be stored, shown or sent: findings, work notes, flags, API responses, AI prompts, audit log | A-1, A-3, A-4 |
| Security review | Authentication defaults, abuse of public endpoints, token handling, injection, XSS, dependency vulnerabilities | A-5, A-6, A-7 |
| Documentation check | Every ServiceNow behaviour the scripts depend on, checked against ServiceNow documentation and community answers | A-8, A-9, A-10 |
| Mutation checks | Broke thresholds, idempotence, consent masking, role limits, the timezone fix, explanation privacy and the ATF execute line, one at a time | Each break made a test fail. One test was too weak and was tightened |
| Tooling | ruff, coverage, pip-audit, axe-core, and runs on Python 3.10 and on a Windows-style cp1252 console | A-11, A-12, A-13 |
| Claims check | Every number and promise in the README, docs and demo checked against the code and the generated reports | Overstated claims rewritten (see below) |

## Findings

Severity is judged for a real deployment with real students. *High* means student harm, a privacy breach, or a silent failure of the core promise.

| ID | Severity | Finding | Fix | Guarded by |
|---|---|---|---|---|
| A-1 | **High** (privacy) | "Help didn't work" and "possibly sorted" explanations quoted the student's own words. Explanations are copied into ServiceNow work notes and flag records, which staff can read even when the student refused consent to share their words. In JavaScript the shortened quote could also cut an emoji in half (UTF-16), producing corrupt text. | Explanations never quote the student, in all three engines | `test_A1_*`; the fuzzer compares explanation text across engines |
| A-2 | **High** (reliability) | An unknown department code raised `KeyError` in Python. In the ServiceNow connector, one badly coded record in a real instance would abort the sync for **every** case. In `EchoCore`, a code such as `constructor` resolved to JavaScript's built-in `Object` members. | All engines fall back to the raw code, or "Unknown department"; own-property checks in JavaScript | `test_A2_*`; the fuzzer feeds bad and hostile codes |
| A-3 | **High** (privacy) | The demo's AI intake sent the student's **raw** message to Claude, with no consent checkbox and no redaction. The README said neither could happen. | Consent checkbox (off by default); redaction identical to the Python intake; Counselling first on a safety signal, as in the API | `tools/check_demo_privacy.py` in CI |
| A-4 | Medium (privacy) | The demo's handoff brief sent the student's own messages to Claude. | The brief never includes student-written text; staff notes are redacted | Manual check (the brief needs a live model) |
| A-5 | **High** (security) | With `NEXUS_TOKENS` unset, the API made **every caller an admin**. One missed environment variable on a real server would expose every student's case. | Locked by default; open demo mode needs `NEXUS_OPEN_DEMO=1` | `test_A5_*` |
| A-6 | Medium (security) | The public intake had no abuse protection: anyone could create unlimited cases. | Per-client rate limits on intake and tracking (in-memory, per process; documented) | `test_A6_*` |
| A-7 | Low (privacy) | The student's tracking token only travelled in the URL, which ends up in server logs, browser history and referrers. | `X-Track-Token` header accepted and preferred | `test_A7_*` |
| A-8 | Medium | The Python connector compared UTC timestamps from the Table API with the server's local date, so events just after midnight IST counted on the wrong day (the same bug fixed earlier in `EchoService`). Its seeding wrote local times as if they were UTC. | Days counted on the university's calendar (`SN_TIMEZONE`, default Asia/Kolkata); seeding writes UTC; `tzdata` added for Windows | `test_A8_*` |
| A-9 | **High** (correctness) | The ATF specs lacked `jasmine.getEnv().execute();`. ATF only runs Jasmine suites when that line is present, so **the ATF tests would have run nothing** and could never fail. The local test shim hid this by running tests immediately. | Line added by the generator; the shim now behaves like ATF and runs nothing without it | `assets.test.js` fails if the line is missing (checked by deleting it) |
| A-10 | Medium | The business rule and both ACLs compared booleans to the string `'1'`. `getValue()` returns a string, but we could not confirm whether booleans come back as `"1"` or `"true"`. If `"true"`, consent would always read as *refused*, and the business rule would never run. | Both forms accepted | `acl.test.js`: every role, author and consent combination under both forms |
| A-11 | Medium (test integrity) | Fuzz and parity comparisons paired results with `zip()`, which silently stops at the shorter list. If Node had returned fewer results, the fuzzer would have reported "no differences". | `zip(strict=True)` wherever results are paired | Lint rule B905 in CI |
| A-12 | Low | SQLite connections were never closed. On Windows, an open file stays locked. | `Store.close()`, API shutdown hook | `ResourceWarning` is now a test failure |
| A-13 | Low | `nexus.cli`, `nexus.sn_demo` and `nexus.evaluate` crashed with `UnicodeEncodeError` on Windows when output was redirected (cp1252 cannot encode "→"). | stdout reconfigured to UTF-8 | Reproduced with `PYTHONIOENCODING=cp1252`; entry-point smoke tests |
| A-14 | **High** (install) | Every ServiceNow script hard-coded the scope `x_nexus`. On a Personal Developer Instance a scope **must** carry the instance's company code (for example `x_1234567_nexus`; it comes from `glide.appcreator.company.code` and cannot be removed), so every table name, role, property and event name would have been wrong and nothing would have run. | One `SCOPE` value in `EchoService`; tables, roles, property and event derive from it, including in the ACLs, ATF specs and the demo loader. `SN_SCOPE` does the same for the Python connector. `checkInstall()` reports a mismatch without writing anything | `service.test.js` and `acl.test.js` run the whole scan under `x_1234567_nexus`; `test_sn_scope_*` |
| A-15 | Medium (install) | The event and flag tables linked to their case through a column named `case`. That is a reserved word in JavaScript (`current.case` fails in older Rhino modes) and in SQL. We could not confirm that ServiceNow accepts it as a column name, and finding out halfway through an install would mean rebuilding two tables. | Column renamed `support_case` in the schema, every script, the Python connector and the tests | All Node and Python tests use the new name; `grep` finds no `'case'` field access |
| A-16 | Low | The `echo_flag.detector` choice list lacked `drift` and `quiet`, two detectors that write flags, so those flags would have been stored with a value missing from the choice list. | Choices added; the runbook is generated from the schema | `make check-generated` |
| A-17 | **High** (reliability) | A case with **no events yet**, with only non-action events (for example one student message), or with events dated after "today" crashed ECHO: the Python engine and the demo page raised on `ev[0]` / `[-1]` of an empty list, and `EchoCore.js` did on the "last real action". In the Python connector one such case in a real instance would have aborted the sync for **every** case (the same failure class as A-2). The fuzzer never found it because its generator always began a journey with a request. | All three engines now treat "no events" as nothing to judge and skip the stall check when no action exists; `current_department` falls back to the department the case was opened for; the brief and insights cope with the same shapes. The fuzzer now generates these shapes | `test_a17_*` in `test_audit_regressions.py`, `test_ai_fuzz.py`, and the three-engine fuzz on every build (checked: the tests fail with the fix removed) |
| A-18 | Medium | The live console (added after the first audit) failed WCAG 2.1 AA in axe-core: the navigation bar was marked `role=tablist` but its children were plain buttons (critical, every page); in dark mode white text sat on the light-blue buttons (contrast 2.4 to 1) and the evidence links used the browser's default dark-blue (1.7 to 1); in light mode the amber "at risk" chip was 3.3 to 1. The earlier "no WCAG violations" statement covered only the demo page, not the console. | Navigation is a labelled `nav` with `aria-current`; dark-mode buttons use dark text; links use the theme colour; the amber is darkened | The end-to-end console test now runs axe-core on every tab in light and dark mode (CI sets `NEXUS_AXE_JS`; checked: the test fails with the amber colour restored) |

Also found and fixed during the audit:
* **Lock file vs Python 3.10.** The new lock file did not install on Python 3.10 (one pinned package has no 3.10 build). This was caught by actually running 3.10 rather than assuming. CI now tests 3.10 from the version ranges and 3.12/3.13 from the lock.
* **A product rule.** A student's own "No, I still need help" left a fresh, low-urgency case only "at risk". Now a student's "no" always makes the journey *failing*, so it always reaches a case manager (a human can still overrule it).
* **A documentation error.** The positioning doc said Process Mining became part of Process Optimization. It is the other way round: Process Optimization was renamed Process Mining in the Vancouver release.

## Claims that were rewritten

| Before | Why it was wrong or overstated | Now |
|---|---|---|
| "Personal identifiers are stripped before any model call" | Pattern matching catches phone, email, Aadhaar, PAN, roll and passport numbers, not names or addresses | Says exactly what is caught and what is not, and that AI also needs consent |
| "Hinglish-aware" | It is a 15-word dictionary of romanised Hindi plus stopwords; Devanagari is not matched | "A small romanised-Hindi dictionary" |
| "Without `NEXUS_TOKENS` the API runs in open demo mode" | True, and unsafe (A-6) | Locked by default |
| Test counts in several places | Counts went stale within hours | Counts appear once, here, with a date |

## What was confirmed against ServiceNow documentation

| Assumption | Status |
|---|---|
| `GlideRecord.insert()` returns null when a unique index rejects the row (the race guard depends on this) | Confirmed by ServiceNow community answers |
| `GlideDateTime` stores UTC; the user's time zone only affects display; `getLocalDate()` exists in scoped scripts | Confirmed (API docs and community) |
| ATF *Run Server Side Script* supports Jasmine, needs `jasmine.getEnv().execute()`, and rolls back data the test creates | Confirmed (community answers and the ATF docs). This is what exposed A-9 |
| `getValue()` returns a string for booleans | Confirmed. Whether the string is `"1"` or `"true"`: **not confirmed**, handled both ways (A-10) |
| Scoped `GlideDateTime.setDisplayValueInternal()` and `getLocalDate()`, scoped `GlideRecord.isValid()` | Confirmed in ServiceNow's published scoped type definitions (`@servicenow/glide` 27.0.5) |
| A scope on a developer instance is `x_<company code>_<app id>`, 18 characters at most, and the company code cannot be removed | Confirmed (ServiceNow docs, *Namespace identifier* and *Plan before you build*). This is what exposed A-14 |
| Process Optimization was renamed Process Mining in the Vancouver release | Confirmed (ServiceNow docs and release blog) |

## What is still unverified

Say these out loud when presenting:

0. **The AI brief has only run against a fake model client.** `nexus/ai.py` is tested for what it must never do (send counselling notes or unconsented words, accept invented numbers or departments, write to a critical case, fail when the model fails). How good real Claude wording is, and how often the grounding check rejects it, are unmeasured. It was added after the audit; it is covered by `backend/tests/test_ai.py` but was not part of the first 16 findings (A-17 and A-18 later covered it).
1. **Live instance: smoke-tested once, not fully.** On 2026-12-14 the SDK app was installed on a free Personal Developer Instance with SDK 4.15.0 (`npm run setup`, `build`, `deploy`, `demo:group`, `demo:data`, `verify`, all exit 0). `npm run verify` printed **7 passed, 0 failed**: the three tables exist, the case-manager group resolves, 38 cases and 195 events loaded, all 38 journeys gave the same level on the instance as in the demo and the Python engine, the scan wrote 34 flags, 6 of 6 failing journeys were assigned to the case-manager group, and a second scan changed nothing. Not yet done on the instance: the two ATF tests, the nightly scheduled job running by itself, role-by-role access checks through the UI, the Flow Designer flows, and a screen recording. The run was one smoke test on one developer instance, not a production deployment. Until those are done, treat the platform behaviour as partly verified. Earlier, every ServiceNow script had run only against `servicenow/tests/glide_mock.js`, a small imitation written by the same author; the live run is the first evidence from the real platform, and it agreed with the mock-tested logic on all 38 journeys.
2. **No real students.** The 960-journey benchmark is synthetic and labelled by our own definition of failure. Its precision and recall figures are regression guards, not evidence of real-world accuracy. The loop detector's 63% precision there is the clearest sign of what needs tuning first.
3. **Fairness is simulated.** One synthetic behaviour (slower replies) was tested. Real differences between student groups could be different and larger.
4. **The Claude intake path** is tested with a fake client, never a live API call.
5. **Rate limiting** (A-6) is in-memory and per process: not sufficient behind several workers or without a gateway.
6. **Redaction is pattern-based** and will miss identifiers it has no pattern for (names, addresses, unusual ID formats).
7. **Concurrency in the API** is guarded for writes, not for reads during a write. That is fine for a demo, not for heavy load.
8. **No penetration test, load test or independent code review** has been done.

## Risk register for a real pilot

| Risk | Likelihood | Impact | Mitigation in place | Still needed |
|---|---|---|---|---|
| A student's words reach staff without consent | Low after A-1, A-3, A-4 | High | Consent rules in API and ACLs, tested; explanations never quote | Real-instance ACL test; a privacy review by the university |
| Platform API behaves differently from the mock | Medium | Medium | Documented assumptions, defensive code (A-10), loud failure on missing APIs | Live smoke test, then the ATF suite on the instance |
| Too many false alarms, staff ignore flags | Medium | High | Watchlist vs alert split, false-positive verdicts never re-raised, learned weights | Tune thresholds on real verdicts, starting with loops |
| A failing student is missed | Medium | High | 99% watchlist recall on the benchmark; a student's "no" always alerts | Real outcome data; periodic manual review of unflagged cases |
| Deployment left in open mode | Low after A-5 | High | Locked by default; `/health` reports the mode | Deployment checklist |
| AI provider receives personal data | Low | Medium | Consent, redaction, data fencing | A data-processing agreement; a DPDP Act review |

## How to re-run the audit checks

```bash
cd backend && python -m pytest -q --cov=nexus      # includes one regression test per finding
cd .. && node --test servicenow/tests/*.test.js
python tools/fuzz_engines.py --n 5000 --demo        # needs playwright + chromium for --demo
python tools/check_demo_privacy.py
ruff check backend tools
pip-audit -r backend/requirements.txt
make check-generated                                 # demo, Python and ServiceNow fixtures in sync
```
