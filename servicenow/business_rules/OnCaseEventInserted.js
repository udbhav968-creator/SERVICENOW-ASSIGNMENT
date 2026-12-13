/**
 * Business Rule on x_nexus_case_event
 *   When: after   Insert: true   Advanced: true   Run asynchronously: true
 * Re-assesses a journey the moment something happens on it (a referral, a student reply, a
 * check-in answer), so a "help didn't work" reply raises its flag within seconds rather than at
 * the next daily scan. Async so it never slows down the user saving the event.
 */
(function executeRule(current, previous /*null when async*/) {
    var caseGr = current.case.getRefRecord();
    if (caseGr.isValidRecord() && caseGr.getValue('active') === '1') {
        new EchoService().reassess(caseGr);
    }
})(current, previous);
