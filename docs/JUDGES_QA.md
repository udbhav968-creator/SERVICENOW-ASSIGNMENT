# Questions to expect

**How is this different from ServiceNow's existing case management?**
Case management tracks the work: who has the ticket and whether it was closed. ECHO sits on top and checks the *outcome*. It is built on Now Platform primitives (task table, groups, ACLs, events, Flow Designer, scheduled jobs). It is an add-on layer, not a replacement.

**ServiceNow already has Process Mining. Isn't this the same?**
No, and they complement each other. Process Mining analyses the process across all cases after the fact: "Advising and Financial Aid are your top rework loop". ECHO acts on one student while there is still time: "Ananya is in that loop today, here is who should own it". Then it checks with her that it worked. Use Process Mining to fix the process, and ECHO to rescue the people already inside it. See `docs/POSITIONING.md`.

**Isn't "referral loop" detection just a report?**
A report needs someone to look at it. Loops are one of ten detectors, each with a weight, an explanation and a next best action. The system hands the case to a named human with a deadline, then keeps watching until the *student* confirms. The proactive part is the point.

**How much earlier does ECHO catch a failing journey?**
We do not claim a figure for real students, because we have not measured any. What the system can show is, for each journey in the data it holds, the first day ECHO would have flagged it and how long it has been flagged since: the **Replay** on any case, and "student-days flagged" on the dashboard. In the synthetic demo data that is 9 flagged journeys waiting 36 student-days. Those numbers are replayed from recorded events with the same engine, so they are exact for the data, but the data is invented.

**Did you run it on a real ServiceNow instance?**
Yes, once, as a smoke test. In CI the real `EchoService.js` also runs unmodified against a mock of the server APIs, which proves our logic and our use of them but not ServiceNow's own behaviour. We installed the app on a free developer instance with the official SDK and ran our own live check, which passed 7 of 7: tables exist, 38 demo journeys loaded, every journey got the same level on the instance as in our Python engine, 6 of 6 failing journeys were assigned to the case-manager group, and a second scan changed nothing. We have not yet run the two ATF tests there, checked access role by role, or watched the nightly job run by itself, and it was a developer instance, not a production deployment.

**How do you avoid false alarms? How do you know it works?**
We measured it. On a labelled benchmark of 960 journeys from 16 scenario types (`docs/EVALUATION.md`), every alert was a real failure and 99% of failures reached the watchlist. The benchmark includes fine journeys designed to fool it, such as approval round trips and "thanks, sorted" students. It also shows the weak spot honestly: the loop detector is 63% precise, because approval round trips look like loops. Those only reach the watchlist, never an alert.

In production, a case manager marks each flag confirmed or false positive. ECHO never re-raises a false positive for that case, and the verdicts re-fit the weights (`/api/learned-weights`). On the benchmark's held-out split, learned weights improve F1 from 88% to 96%. Be clear that the benchmark is synthetic: it measures ECHO against our own definition of failure.

**Couldn't it be unfair to some students?**
We test for that. The benchmark includes a cohort of low-access students who reply 2 to 4 days later. Their false-alarm rate is no higher than other students', and CI fails if any cohort's gap exceeds 10 points. The design rule stands anyway: the first response to "went quiet" is a call or SMS, never an escalation. Detectors never see cohort tags.

**What about student privacy?**
The student controls two things at intake: whether departments may read their own words, and whether counselling may share a note. Both are enforced by ACLs on the event table, not only in the UI. The trail is append-only, so it is also the audit log. Flags are never shown to students and ECHO never messages them. Designed with the DPDP Act 2023 in mind; we are not claiming legal compliance.

**What if the AI gets it wrong? What about prompt injection?**
The model only sees a message if the student opted in, and only after phone numbers, emails, Aadhaar, PAN and roll numbers are replaced. The message is fenced as data. Output is validated: a route to a staff-only queue is rejected, and anything malformed falls back to deterministic rules. A safety phrase forces critical urgency *after* the model runs, so the model cannot lower it. And detection itself is rule-based, not LLM-based, so the thing that raises alarms is auditable.

**Why not use an LLM for detection?**
Because a case manager has to trust the flag, and "the model thought so" is not an answer to a student's complaint. The LLM is used where language understanding is needed (intake and brief writing); rules are used where accountability is needed.

**Does it work with the systems we already have?**
The connector uses the standard Table API with configurable table names, so it can read cases from any ServiceNow table that has a case record and an event or journal trail. Non-ServiceNow systems (LMS, ERP, email) would feed events in through Integration Hub spokes or the REST API.

**How do we know it isn't just a polished demo?**
We audited it hard and published the result: `docs/AUDIT.md`. Differential fuzzing between three independent implementations, mutation checks, and checking our ServiceNow assumptions against the documentation found 18 real problems. Two examples: an explanation that leaked a student's words into work notes, and ATF tests that would never have run. All are fixed with regression tests. The audit also lists, plainly, what is still unverified: the ATF tests and role checks on the live instance, and real students.

**Who can see what?**
Staff see only journeys that passed through their own department. Counselling records are hidden from other departments unless the student agreed, and so are the student's own words. Case managers see everything, because they own the outcome. Students see their own case's stage and next step through a private link: never scores or flags. Every action is in an audit log. The same rules are in the API and in the ServiceNow ACLs.

**Where does AI actually help, and can it go wrong?**
Three places: Understand (free text to a structured request), Explain (a brief that links every finding to the events behind it), and wording of the message to the student. The model never decides who is flagged, the score or the next action: those are deterministic and fuzz-tested. It only rewords, sees a numbered fact list with counselling notes and unconsented words masked, and its answer is discarded if it cites a number or department that is not in the facts. Critical cases are never model-written. It is off by default and the demo works with no network. Honest limit: tested with a fake model, so real wording quality is unmeasured.

**Is this only for universities?**
No. The pattern is work handed between teams, where each team closes its own piece and nobody checks the outcome. The same detectors apply to HR onboarding, customer escalations, IT incident reassignment and healthcare referrals. Starting with students is a choice: the human cost of a lost referral is clearest there.

**What would you build next?**
The ATF tests and a screen recording on the live instance, tuning the loop threshold from real verdicts, the Virtual Agent front door and check-in, the UI Builder workspace, Performance Analytics dashboards, and embeddings for paraphrase and non-Latin-script matching.

**How would you measure success?**
Median days from request to *student-confirmed* help; share of cases closed that the student confirmed; number of journeys with 3+ referrals; students who told their story more than once; flag precision per detector.

**Does it scale?**
The scan is linear in active cases and events and reads two indexed tables (`support_case, occurred_at` and `support_case, detector`). Inside ServiceNow, `scanAll` reads events and flags for 100 cases per query and writes only what changed, so a second run writes nothing (both are tested). The Python connector pages 200 rows at a time. At very large volumes the job would be sharded by assignment group.

**What if the scheduled scan and the business rule run at the same moment?**
The unique index on (support_case, detector) makes the second insert fail, and `EchoService` turns that into an update. There is a test for exactly this race.

**What about case managers being flooded?**
The queue is limited by capacity (managers × cases each). Failing journeys that don't fit are shown as overflow, a staffing problem for a human to see. At-risk ones are deferred to the department lead for a day. Nothing is silently dropped.
