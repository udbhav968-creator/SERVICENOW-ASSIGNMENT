/**
 * ACL script for READ on the field <scope>_case_event.note (field level).  Operation: read.
 *
 * The student's own words are only shown to staff outside the case-manager group when the student
 * ticked "Departments helping me may read my message" (consent_words). The structured summary,
 * urgency and the departments seen are always visible, which is what the consent screen promises.
 * Check-in answers (vyes / vno) are always visible: they are the student's verdict on the service.
 */
answer = (function () {
    var R = EchoService.prototype.SCOPE;   // the app's scope, set once in EchoService
    if (gs.hasRole(R + '.case_manager')) { return true; }
    if (current.getValue('actor') !== 's') { return true; }
    if (current.getValue('event_type') === 'vyes' || current.getValue('event_type') === 'vno') { return true; }
    // getValue() returns a string for booleans; accept both "1" and "true" rather than depend on which.
    return /^(1|true)$/.test(String(current.support_case.getRefRecord().getValue('consent_words')));
})();
