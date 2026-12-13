/**
 * Scheduled Script Execution: "ECHO daily scan"
 * Run: Daily at 06:00 (and optionally every 2 hours on working days).
 * Why a scan as well as the business rule: stalled and silent journeys are caused by
 * events that did NOT happen, so no insert ever fires. Only the passage of time reveals them.
 */
(function () {
    new EchoService().scanAll();
})();
