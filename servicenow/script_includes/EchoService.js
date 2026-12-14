/**
 * EchoService - reads cases/events with GlideRecord, runs EchoCore, writes flags back.
 *
 * Script Include:  Name = EchoService,  Client callable = false,  Accessible from = This application scope only.
 * Depends on:      EchoCore (script_includes/EchoCore.js)
 * Set SCOPE below to your application's scope. Then, with <scope> standing for it:
 * System property: <scope>.case_manager_group  (the group that receives failing cases: its sys_id, or its exact name)
 * Event registry:  <scope>.echo.failing        (fired once when a case newly becomes "failing")
 *
 * Days are counted on LOCAL calendar dates (GlideDateTime.getLocalDate), in the time zone of the user the
 * script runs as. Run the scheduled job as a user whose time zone is the university's (e.g. Asia/Kolkata),
 * or set the instance default time zone; otherwise an event at 23:30 IST would count on the wrong day.
 *
 * Status: logic tested via EchoCore (node) and the ATF suite in servicenow/atf; this glide layer passed the
 * live smoke test once on a developer instance (2026-12-14, 7 of 7). See docs/AUDIT.md for what is still open.
 */
var EchoService = Class.create();
EchoService.prototype = {
    // ServiceNow prefixes everything in a scoped app with its scope, which on a developer instance includes
    // your company code. Set this ONE value to your app's scope, as Studio shows it (e.g. x_1234567_nexus).
    // Tables, roles, the event and the property names below all follow from it.
    SCOPE: 'x_nexus',
    BATCH: 100,

    initialize: function () {
        this.CASE = this.SCOPE + '_support_case';
        this.EVENT = this.SCOPE + '_case_event';
        this.FLAG = this.SCOPE + '_echo_flag';
        this.FAILING_EVENT = this.SCOPE + '.echo.failing';
        this.GROUP_PROPERTY = this.SCOPE + '.case_manager_group';
    },

    /** Run this first after installing: says whether SCOPE matches the tables you created. Writes nothing. */
    checkInstall: function () {
        var out = { scope: this.SCOPE, ok: true, tables: {}, caseManagerGroup: !!this.caseManagerGroup() };
        [this.CASE, this.EVENT, this.FLAG].forEach(function (t) {
            var ok = new GlideRecord(t).isValid();
            out.tables[t] = ok;
            if (!ok) { out.ok = false; }
        });
        return out;
    },

    /**
     * sys_id of the group that receives failing cases. The property may hold the sys_id itself or the group's
     * exact name (an install can preset a name; a sys_id is only known once the group exists). '' if none.
     */
    caseManagerGroup: function () {
        if (this._group !== undefined) { return this._group; }       // looked up once per service instance
        var v = String(gs.getProperty(this.GROUP_PROPERTY, '') || '');
        if (v && !/^[0-9a-f]{32}$/.test(v)) {
            var g = new GlideRecord('sys_user_group');
            g.addQuery('name', v);
            g.setLimit(1);
            g.query();
            v = g.next() ? g.getUniqueValue() : '';
        }
        this._group = v;
        return v;
    },

    // ---------- reading ----------

    _localDay: function (gdtValue) {
        var gdt = gdtValue ? new GlideDateTime(gdtValue) : new GlideDateTime();
        return EchoCore.dayNumber(gdt.getLocalDate().getValue());
    },

    /** Priority 1 (critical) .. 4 (low) on the case -> ECHO urgency 4 .. 1. */
    _urgency: function (priority) {
        var p = parseInt(priority, 10);
        return isNaN(p) ? 2 : Math.min(4, Math.max(1, 5 - p));
    },

    /** Events for many cases in one query: { caseSysId: [ {d,t,dep,by,x}, ... ] }, oldest first. */
    _eventsFor: function (caseIds, today) {
        var out = {}, gr = new GlideRecord(this.EVENT);
        caseIds.forEach(function (id) { out[id] = []; });
        gr.addQuery('support_case', 'IN', caseIds.join(','));
        gr.orderBy('occurred_at');
        gr.orderBy('sys_created_on');          // stable order for events in the same second
        gr.query();
        while (gr.next()) {
            out[gr.getValue('support_case')].push({
                d: this._localDay(gr.getValue('occurred_at')) - today,
                t: gr.getValue('event_type'), dep: gr.getValue('department'),
                by: gr.getValue('actor') || 'sys', x: gr.getValue('note') || ''
            });
        }
        return out;
    },

    /** Existing flags for many cases: { caseSysId: { detector: {sys_id, state, weight, headline, detail} } } */
    _flagsFor: function (caseIds) {
        var out = {}, gr = new GlideRecord(this.FLAG);
        caseIds.forEach(function (id) { out[id] = {}; });
        gr.addQuery('support_case', 'IN', caseIds.join(','));
        gr.query();
        while (gr.next()) {
            out[gr.getValue('support_case')][gr.getValue('detector')] = {
                sys_id: gr.getUniqueValue(), state: gr.getValue('state'), weight: gr.getValue('weight'),
                headline: gr.getValue('headline'), detail: gr.getValue('detail')
            };
        }
        return out;
    },

    _suppressedFrom: function (flags) {
        var s = [], k;
        for (k in flags) { if (flags[k].state === 'false_positive') { s.push(k); } }
        return s;
    },

    // ---------- public API ----------

    /** Assess one case without writing anything (use from Scripts - Background or ATF). */
    assess: function (caseGr) {
        var id = caseGr.getUniqueValue(), today = this._localDay();
        var flags = this._flagsFor([id])[id];
        return EchoCore.assess({ events: this._eventsFor([id], today)[id], urgency: this._urgency(caseGr.getValue('priority')),
            day: 0, suppressed: this._suppressedFrom(flags) });
    },

    /** Assess + write back one case (business rule path). */
    reassess: function (caseGr) {
        var id = caseGr.getUniqueValue(), today = this._localDay();
        var flags = this._flagsFor([id])[id];
        var result = EchoCore.assess({ events: this._eventsFor([id], today)[id], urgency: this._urgency(caseGr.getValue('priority')),
            day: 0, suppressed: this._suppressedFrom(flags) });
        this._write(caseGr, result, flags);
        return result;
    },

    /** The daily scan: every active case, events and flags read in batches. */
    scanAll: function () {
        var today = this._localDay(), ids = [], gr = new GlideRecord(this.CASE), n = 0, failing = 0, i;
        gr.addActiveQuery();
        gr.query();
        while (gr.next()) { ids.push(gr.getUniqueValue()); }

        for (i = 0; i < ids.length; i += this.BATCH) {
            var chunk = ids.slice(i, i + this.BATCH);
            var events = this._eventsFor(chunk, today), flags = this._flagsFor(chunk);
            var cg = new GlideRecord(this.CASE);
            cg.addQuery('sys_id', 'IN', chunk.join(','));
            cg.query();
            while (cg.next()) {
                var id = cg.getUniqueValue();
                var r = EchoCore.assess({ events: events[id], urgency: this._urgency(cg.getValue('priority')), day: 0,
                    suppressed: this._suppressedFrom(flags[id]) });
                this._write(cg, r, flags[id]);
                n++;
                if (r.level === 'failing') { failing++; }
            }
        }
        gs.info('[ECHO] scanned ' + n + ' active cases, ' + failing + ' failing');
        return { scanned: n, failing: failing };
    },

    // ---------- writing (only what changed: a second run writes nothing) ----------

    _write: function (caseGr, result, existing) {
        var id = caseGr.getUniqueValue(), active = {}, i, f, old, k;
        for (i = 0; i < result.findings.length; i++) {
            f = result.findings[i];
            active[f.k] = true;
            old = existing[f.k];
            if (!old) {
                this._insertFlag(id, f);
            } else if (old.state === 'false_positive') {
                // a human said no: never touch it
            } else if (old.state === 'resolved') {
                this._updateFlag(old.sys_id, { state: 'open', weight: f.w, headline: f.h, detail: f.x });   // it came back
            } else if (String(old.weight) !== String(f.w) || old.headline !== f.h || old.detail !== f.x) {
                this._updateFlag(old.sys_id, { weight: f.w, headline: f.h, detail: f.x });   // acknowledged stays acknowledged
            }
        }
        for (k in existing) {
            if (!active[k] && (existing[k].state === 'open' || existing[k].state === 'acknowledged')) {
                this._updateFlag(existing[k].sys_id, { state: 'resolved' });
            }
        }

        var prevLevel = caseGr.getValue('echo_level'), prevScore = caseGr.getValue('echo_score');
        if (prevLevel !== result.level || String(prevScore) !== String(result.score)) {
            caseGr.setValue('echo_level', result.level);
            caseGr.setValue('echo_score', result.score);
            if (result.level === 'failing' && prevLevel !== 'failing') {
                var top = result.findings[0], group = this.caseManagerGroup();
                caseGr.work_notes = '[ECHO] Journey flagged as failing (score ' + result.score + '). ' + top.h + ': ' + top.x;
                if (group) { caseGr.setValue('assignment_group', group); }
                gs.eventQueue(this.FAILING_EVENT, caseGr, String(result.score), top.h);
            }
            caseGr.update();
        }
    },

    /**
     * Insert, tolerating a race: the async business rule and the daily scan can assess the same case at
     * once. The unique index on (case, detector) makes the second insert fail; we then update instead.
     */
    _insertFlag: function (caseId, f) {
        var gr = new GlideRecord(this.FLAG);
        gr.initialize();
        gr.setValue('support_case', caseId); gr.setValue('detector', f.k); gr.setValue('state', 'open');
        gr.setValue('weight', f.w); gr.setValue('headline', f.h); gr.setValue('detail', f.x);
        if (gr.insert()) { return; }
        var again = new GlideRecord(this.FLAG);
        again.addQuery('support_case', caseId);
        again.addQuery('detector', f.k);
        again.query();
        if (again.next() && again.getValue('state') !== 'false_positive') {
            again.setValue('weight', f.w); again.setValue('headline', f.h); again.setValue('detail', f.x);
            again.update();
        }
    },

    _updateFlag: function (sysId, values) {
        var gr = new GlideRecord(this.FLAG), k;
        if (!gr.get(sysId)) { return; }
        for (k in values) { gr.setValue(k, values[k]); }
        gr.update();
    },

    type: 'EchoService'
};
