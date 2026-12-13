# Questions to expect

**How is this different from ServiceNow's existing case management?**
Case management tracks the work: who has the ticket and whether it was closed. ECHO sits on top and checks the *outcome*. It is built on Now Platform primitives (task table, groups, ACLs, events, Flow Designer, scheduled jobs). It is an add-on layer, not a replacement.

**Isn't "referral loop" detection just a report?**
A report needs someone to look at it. Loops are one of eight detectors, each with a weight, an explanation and a next best action. The system hands the case to a named human with a deadline, then keeps watching until the *student* confirms. The proactive part is the point.

**How do you avoid false alarms?**
Rules are explainable, flags go only to humans, and a case manager can mark a flag `false_positive`. ECHO never re-raises it for that case, and the ratio of false positives per detector is the signal for tuning thresholds. We also report flag precision as a metric.

**What about student privacy?**
The student controls two things at intake: whether departments may read their own words, and whether counselling may share a note. Both are enforced by ACLs on the event table, not only in the UI. The trail is append-only, so it is also the audit log. Flags are never shown to students and ECHO never messages them. Designed with the DPDP Act 2023 in mind; we are not claiming legal compliance.

**What if the AI gets it wrong?**
Three guards. Output is validated and anything malformed falls back to deterministic rules. A safety phrase forces critical urgency *after* the model runs, so the model cannot lower it. And detection itself is rule-based, not LLM-based, so the thing that raises alarms is auditable.

**Why not use an LLM for detection?**
Because a case manager has to trust the flag, and "the model thought so" is not an answer to a student's complaint. The LLM is used where language understanding is needed (intake and brief writing); rules are used where accountability is needed.

**Does it work with the systems we already have?**
The connector uses the standard Table API with configurable table names, so it can read cases from any ServiceNow table that has a case record and an event or journal trail. Non-ServiceNow systems (LMS, ERP, email) would feed events in through Integration Hub spokes or the REST API.

**Did you run it on a real instance?**
The engine, API and connector are tested (54 Python and 5 Node tests), and the connector runs end to end against a fake ServiceNow that implements the Table API calls it uses. The Script Includes, business rule and ACLs are not yet run on a live instance; there is a 10-minute smoke test in `servicenow/README.md`. All data is synthetic.

**What would you build next?**
Threshold tuning from real false-positive data, a student-facing "where is my case" page, Virtual Agent as the front door, Performance Analytics dashboards, embeddings for paraphrase detection, and multi-language intake.

**How would you measure success?**
Median days from request to *student-confirmed* help; share of cases closed that the student confirmed; number of journeys with 3+ referrals; students who told their story more than once; flag precision per detector.

**Does it scale?**
The scan is linear in active cases and events and reads two indexed tables (`case, occurred_at` and `case, detector`). The Python connector pages 200 rows at a time and batches event queries in groups of 50 cases. Inside ServiceNow the scheduled job is a GlideRecord loop; at very large volumes it would be sharded by assignment group.
