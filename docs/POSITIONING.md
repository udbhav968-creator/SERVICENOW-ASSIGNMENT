# Where NEXUS fits

## Against what ServiceNow already has

| | Case management (CSM / HRSD style) | SLAs | Process Mining (called Process Optimization before the Vancouver release) | **NEXUS with ECHO** |
|---|---|---|---|---|
| Unit of attention | One ticket in one team | One timer on one record | The process, across all cases | **One student's whole journey across teams** |
| When it acts | When someone works the ticket | When a timer breaches | Analysis after the fact | **Every day, while there is still time to help** |
| Sees a loop between departments | No: each team sees its own ticket | No | **Yes, in aggregate** ("Advising ↔ Financial Aid is the top rework loop") | **Yes, per student**, with a named owner and next action |
| Knows the student was helped | Ticket closed = done | Stop condition met = done | Case closed = done | **Only when the student says so** |
| Sees silence and retelling | No | Partly (no response) | No | Yes |
| Output | Work items | Breach notifications | Dashboards and process maps | **A flag a case manager acts on today** |

**One-line answer for judges:** Process Mining tells you your process loops. ECHO tells you *Ananya* is in that loop right now, who should own her case, and checks with her afterwards that it worked. Use Process Mining to fix the process and ECHO to rescue the people already inside it.

## Why it belongs on the Now Platform

* The data is already there: tasks, assignment groups, SLAs and the audit trail. ECHO adds one event table and one flag table.
* Detection runs **inside the instance** (`EchoCore` has no outbound calls), so student data does not leave for detection.
* Every action uses platform primitives: assignment, work notes, events, notifications, Flow Designer, Virtual Agent, workspaces.

## The platform play: ECHO is not specific to universities

The pattern is "work handed between teams, where each team closes its own piece and nobody checks the outcome". Change the department list and the check-in wording and the same detectors apply:

| Domain | Journey | Example failure ECHO would catch |
|---|---|---|
| **HR Service Delivery** | New-joiner onboarding across IT, Facilities, Payroll | Laptop ticket closed, but the joiner still cannot log in on day 5 |
| **Customer Service Management** | Escalation across support tiers and engineering | Bounced between L2 and engineering three times, customer gone quiet |
| **IT service management** | Incident reassigned between resolver groups | Ping-pong between Network and Server teams |
| **Healthcare** | Referral from GP to specialist to diagnostics | Referral "sent", appointment never booked |
| **Public sector** | Citizen request across departments | Request closed by each office, citizen still waiting |

That is the pitch to ServiceNow: a reusable **outcome-verification layer** for any multi-team workflow on the platform, starting with student support because the human cost of a lost referral there is so clear.

## Honest limits to say out loud

* All data in this repo is synthetic. Detector thresholds are reasonable defaults, tuned only on a synthetic benchmark (`docs/EVALUATION.md`).
* The ServiceNow scripts run against a glide mock in CI. The app has also been installed on a developer instance, where its smoke test passed (7 of 7 checks). The ATF tests, role-by-role access checks and the nightly job have not yet been run there.
* We have no adoption or outcome evidence yet. The survey in `docs/SURVEY.md` is the first step towards it.
