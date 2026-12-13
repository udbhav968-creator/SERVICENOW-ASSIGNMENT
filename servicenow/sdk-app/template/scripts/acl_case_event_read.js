/**
 * ACL script for READ on <scope>_case_event (row level).  Operation: read.  Requires role: <scope>.staff
 *
 * Counselling events are visible to Counselling staff and case managers only, unless the student
 * ticked "Counselling may share a short note with other departments" (consent_counselling).
 * Everything else on the trail is visible to any staff member working the case.
 */
answer = (function () {
    var R = EchoService.prototype.SCOPE;   // the app's scope, set once in EchoService
    if (gs.hasRole(R + '.case_manager') || gs.hasRole(R + '.counselling')) { return true; }
    if (current.getValue('department') !== 'cou') { return true; }
    // getValue() returns a string for booleans; accept both "1" and "true" rather than depend on which.
    return /^(1|true)$/.test(String(current.support_case.getRefRecord().getValue('consent_counselling')));
})();
