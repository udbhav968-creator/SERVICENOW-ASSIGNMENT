/**
 * ACL script for READ on x_nexus_case_event (row level).  Operation: read.  Requires role: x_nexus.staff
 *
 * Counselling events are visible to Counselling staff and case managers only, unless the student
 * ticked "Counselling may share a short note with other departments" (consent_counselling).
 * Everything else on the trail is visible to any staff member working the case.
 */
answer = (function () {
    if (gs.hasRole('x_nexus.case_manager') || gs.hasRole('x_nexus.counselling')) { return true; }
    if (current.getValue('department') !== 'cou') { return true; }
    // getValue() returns a string for booleans; accept both "1" and "true" rather than depend on which.
    return /^(1|true)$/.test(String(current.case.getRefRecord().getValue('consent_counselling')));
})();
