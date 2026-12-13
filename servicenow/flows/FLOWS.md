# Flow Designer and platform wiring

These are built in the UI, not in code, so they are specified here step by step. Each one maps to one of the four NEXUS layers.

## Flow 1: Understand (record created on `x_nexus_support_case`)

| Step | Action | Detail |
|---|---|---|
| Trigger | Created | Table `x_nexus_support_case`, condition `category` is empty |
| 1 | Look up record | The student's `sys_user` and their programme |
| 2 | **REST step** (Integration Hub spoke or REST Message) | `POST` the student's description to the NEXUS API `POST /api/intake`. Returns category, urgency, route, safety flag, first step. If your instance licenses **Now Assist**, use its summarisation/categorisation skill here instead and keep the same output shape |
| 3 | Update record | `category`, `ai_summary`, `priority = 5 - urgency`, `primary_department` = `route[0].dept` |
| 4 | If `safety` is true | Set priority 1, assign to the duty counsellor group, send an immediate notification, and add the 112 / Tele-MANAS 14416 text to the student's confirmation |
| 5 | Create record | `x_nexus_case_event` of type `sub` (student's words) and `ctx` (context passport shared) |
| 6 | Create record | `x_nexus_case_event` of type `ack` due in `STALL_DAYS[urgency]` days, plus an SLA on the assignment group |

Fallback: if step 2 fails, the flow continues with category "General support", priority 3 and routes to Academic Advising. A model outage must never stop a student's request being logged.

## Flow 2: Connect (record updated: `assignment_group` changes)

1. Trigger on `x_nexus_support_case` when `assignment_group` changes.
2. Create a `ref` event for the new department.
3. Build the **context passport** for the receiving team: structured summary + urgency + departments seen, plus the student's own words only if `consent_words`, plus the counselling note only if `consent_counselling`. Post it as a work note visible to the new group. The ACLs in `servicenow/acls/` enforce the same rules on direct reads.
4. Create a `ctx` event so ECHO knows the student will not need to repeat their story.

## Flow 3: Orchestrate (record created on `x_nexus_echo_flag`, state = open)

1. Trigger when a flag is created or reopened.
2. Decision by `detector`:
   * `loop`, `chain`, `close`, `vno`: assign to the case-manager group, create a joint-meeting task, add the departments seen as watchers.
   * `silent`: create a task for a welfare call/SMS (high urgency) or a nudge message (otherwise).
   * `stall`: notify the department lead with a 24-hour due date; include the department's open load.
   * `retell`: post the context passport to the current group.
3. Never message the student from this flow. Flags are for staff.

## Flow 4: Verify (the check-in)

1. Trigger on `x_nexus_case_event` where `event_type = sup`.
2. Wait 1 day (Flow Designer "Wait for a duration").
3. If no `vsent` event exists after the `sup`: send the student a two-button message ("Yes, sorted" / "No, still need help") via Notification or Virtual Agent and create a `vsent` event.
4. Each button posts an event: `vyes` closes the case (`active = false`), `vno` creates a `vno` event, which fires the business rule and raises the flag within seconds.
5. If there is no answer after 4 days, ECHO raises "No answer to the check-in".

## Dashboards (Performance Analytics or Reporting)

* Open journeys by ECHO level (stacked by department).
* "Closed in the old process vs confirmed by the student": the headline number of the demo.
* Detectors firing now, and trend over 30 days.
* Median days from request to student-confirmed help, by category.
* Flag precision: `false_positive` / all closed flags, per detector. This is how thresholds get tuned.
