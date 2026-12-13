/**
 * Business Rule on <scope>_case_event (your app scope, as set in EchoService.SCOPE)
 *   When: after   Insert: true   Advanced: true   Run asynchronously: true
 * Re-assesses a journey the moment something happens on it (a referral, a student reply, a
 * check-in answer), so a "help didn't work" reply raises its flag within seconds rather than at
 * the next daily scan. Async so it never slows down the user saving the event.
 */
(function executeRule(current, previous /*null when async*/) {
    var caseGr = current['case'].getRefRecord();
    // getValue() returns a string for booleans; accept both "1" and "true" rather than depend on which.
    if (caseGr.isValidRecord() && /^(1|true)$/.test(String(caseGr.getValue('active')))) {
        new EchoService().reassess(caseGr);
    }
})(current, previous);
