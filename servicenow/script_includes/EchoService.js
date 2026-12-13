/**
 * EchoService - reads cases/events with GlideRecord, runs EchoCore, writes flags back.
 *
 * Script Include:  Name = EchoService,  Client callable = false,  Accessible from = This application scope only.
 * Depends on:      EchoCore (script_includes/EchoCore.js)
 * System property: x_nexus.case_manager_group  (sys_id of the group that receives failing cases)
 * Event registry:  x_nexus.echo.failing        (fired once when a case newly becomes "failing")
 *
 * NOTE: written against the documented GlideRecord / GlideDateTime APIs but NOT yet run on a live
 * instance. Run it first from Scripts - Background against a few records (see servicenow/README.md).
 */
var EchoService = Class.create();
EchoService.prototype = {
    CASE: 'x_nexus_support_case',
    EVENT: 'x_nexus_case_event',
    FLAG: 'x_nexus_echo_flag',
    DAY_MS: 86400000,

    initialize: function () {},

    /** Whole UTC days between `today` and a glide_date_time value (negative = past). */
    _dayOffset: function (glideValue, todayMs) {
        var ms = new GlideDateTime(glideValue).getNumericValue();
        return Math.floor(ms / this.DAY_MS) - Math.floor(todayMs / this.DAY_MS);
    },

    /** Events of one case, oldest first, in the shape EchoCore expects. */
    _events: function (caseSysId, todayMs) {
        var out = [], gr = new GlideRecord(this.EVENT);
        gr.addQuery('case', caseSysId);
        gr.orderBy('occurred_at');
        gr.orderBy('sys_created_on');          // stable order for events in the same second
        gr.query();
        while (gr.next()) {
            out.push({
                d: this._dayOffset(gr.getValue('occurred_at'), todayMs),
                t: gr.getValue('event_type'), dep: gr.getValue('department'),
                by: gr.getValue('actor') || 'sys', x: gr.getValue('note') || ''
            });
        }
        return out;
    },

    /** Priority 1 (critical) .. 4 (low) on the case -> ECHO urgency 4 .. 1. */
    _urgency: function (priority) {
        var p = parseInt(priority, 10);
        return isNaN(p) ? 2 : Math.min(4, Math.max(1, 5 - p));
    },

    /** Detectors a case manager marked as false positives for this case. */
    _suppressed: function (caseSysId) {
        var s = [], gr = new GlideRecord(this.FLAG);
        gr.addQuery('case', caseSysId);
        gr.addQuery('state', 'false_positive');
        gr.query();
        while (gr.next()) { s.push(gr.getValue('detector')); }
        return s;
    },

    /** Assess one case record (GlideRecord positioned on a case). Does not write anything. */
    assess: function (caseGr, nowMs) {
        nowMs = nowMs || new GlideDateTime().getNumericValue();
        var id = caseGr.getUniqueValue();
        return EchoCore.assess({
            events: this._events(id, nowMs), urgency: this._urgency(caseGr.getValue('priority')),
            day: 0, suppressed: this._suppressed(id)
        });
    },

    /** Assess + write back: flags, score/level on the case, escalation when newly failing. */
    reassess: function (caseGr) {
        var result = this.assess(caseGr), id = caseGr.getUniqueValue();
        var prevLevel = caseGr.getValue('echo_level'), prevScore = caseGr.getValue('echo_score');
        var active = {}, f, i;

        for (i = 0; i < result.findings.length; i++) {
            f = result.findings[i];
            active[f.k] = true;
            this._upsertFlag(id, f);
        }
        this._resolveGoneFlags(id, active);

        if (prevLevel !== result.level || String(prevScore) !== String(result.score)) {
            caseGr.setValue('echo_level', result.level);
            caseGr.setValue('echo_score', result.score);
            if (result.level === 'failing' && prevLevel !== 'failing') {
                var top = result.findings[0], group = gs.getProperty('x_nexus.case_manager_group', '');
                caseGr.work_notes = '[ECHO] Journey flagged as failing (score ' + result.score + '). ' + top.h + ': ' + top.x;
                if (group) { caseGr.setValue('assignment_group', group); }
                gs.eventQueue('x_nexus.echo.failing', caseGr, String(result.score), top.h);
            }
            caseGr.update();
        }
        return result;
    },

    _upsertFlag: function (caseId, f) {
        var gr = new GlideRecord(this.FLAG);
        gr.addQuery('case', caseId);
        gr.addQuery('detector', f.k);
        gr.query();
        if (!gr.next()) {                       // new finding
            gr.initialize();
            gr.setValue('case', caseId); gr.setValue('detector', f.k); gr.setValue('state', 'open');
            gr.setValue('weight', f.w); gr.setValue('headline', f.h); gr.setValue('detail', f.x);
            gr.insert();
            return;
        }
        if (gr.getValue('state') === 'false_positive') { return; }          // a human said no: respect it
        if (gr.getValue('state') === 'resolved') { gr.setValue('state', 'open'); }   // it came back
        gr.setValue('weight', f.w); gr.setValue('headline', f.h); gr.setValue('detail', f.x);   // acknowledged stays acknowledged
        gr.update();
    },

    _resolveGoneFlags: function (caseId, active) {
        var gr = new GlideRecord(this.FLAG);
        gr.addQuery('case', caseId);
        gr.addQuery('state', 'IN', 'open,acknowledged');
        gr.query();
        while (gr.next()) {
            if (!active[gr.getValue('detector')]) { gr.setValue('state', 'resolved'); gr.update(); }
        }
    },

    /** The daily scan: every active case. Returns a small summary for the job log. */
    scanAll: function () {
        var gr = new GlideRecord(this.CASE), n = 0, failing = 0, r;
        gr.addActiveQuery();
        gr.query();
        while (gr.next()) {
            r = this.reassess(gr);
            n++;
            if (r.level === 'failing') { failing++; }
        }
        gs.info('[ECHO] scanned ' + n + ' active cases, ' + failing + ' failing');
        return { scanned: n, failing: failing };
    },

    type: 'EchoService'
};
