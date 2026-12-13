// A small in-memory imitation of the ServiceNow server-side APIs EchoService uses: GlideRecord,
// GlideDateTime, gs and Class.create. Enough to run the real Script Include files unmodified in Node.
// It is a mock: it proves our logic and our use of these calls, not ServiceNow's own behaviour.
'use strict';
const fs = require('fs');
const path = require('path');
const vm = require('vm');

function makePlatform({ tzOffsetMinutes = 330, now = '2026-12-13 06:00:00', properties = {}, scope = 'x_nexus', tables = null,
                        scriptsDir = path.join(__dirname, '..', 'script_includes') } = {}) {
    const db = {};                   // table -> array of rows
    const T = { CASE: scope + '_support_case', EVENT: scope + '_case_event', FLAG: scope + '_echo_flag' };
    const existing = new Set(tables || Object.values(T));   // tables 'created' on this instance
    const unique = { [T.FLAG]: ['support_case', 'detector'] };
    const log = { writes: [], events: [], info: [] };
    let seq = 0;
    const newId = () => (++seq).toString(16).padStart(32, '0');
    const table = (t) => (db[t] = db[t] || []);

    const parseUtc = (v) => {        // 'yyyy-MM-dd HH:mm:ss' stored in UTC, like glide_date_time
        const m = /^(\d{4})-(\d{2})-(\d{2})[ T](\d{2}):(\d{2}):(\d{2})/.exec(v);
        return Date.UTC(+m[1], +m[2] - 1, +m[3], +m[4], +m[5], +m[6]);
    };
    const pad = (n) => String(n).padStart(2, '0');

    class GlideDateTime {
        constructor(v) { this.ms = parseUtc(v || now); }
        getNumericValue() { return this.ms; }
        setDisplayValueInternal(local) { this.ms = parseUtc(local) - tzOffsetMinutes * 60000; }   // local wall time in
        getValue() { const d = new Date(this.ms);
            return `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())} ${pad(d.getUTCHours())}:${pad(d.getUTCMinutes())}:${pad(d.getUTCSeconds())}`; }
        getLocalDate() {
            const d = new Date(this.ms + tzOffsetMinutes * 60000);
            const val = `${d.getUTCFullYear()}-${pad(d.getUTCMonth() + 1)}-${pad(d.getUTCDate())}`;
            return { getValue: () => val };
        }
    }

    class GlideRecord {
        isValid() { return existing.has(this._t); }
        constructor(t) { this._t = t; this._q = []; this._order = []; this._rows = null; this._i = -1; this._cur = null; this._new = null; }
        setLimit(n) { this._limit = n; }
        addQuery(f, op, v) { if (v === undefined) { v = op; op = '='; } this._q.push([f, op, v]); }
        addActiveQuery() { this._q.push(['active', '=', 'true']); }
        addEncodedQuery(q) {            // the subset the scripts use: a=b, aSTARTSWITHb, ^ for AND, ORDERBY ignored
            for (const part of String(q).split('^')) {
                if (!part || part.startsWith('ORDERBY')) { continue; }
                const m = /^(\w+?)(STARTSWITH|=)(.*)$/.exec(part);
                if (!m) { throw new Error('mock: unsupported encoded query part ' + part); }
                this._q.push([m[1], m[2], m[3]]);
            }
        }
        orderBy(f) { this._order.push(f); }
        query() {
            let rows = table(this._t).filter((r) => this._q.every(([f, op, v]) =>
                op === 'IN' ? String(v).split(',').includes(String(r[f]))
                    : op === 'STARTSWITH' ? String(r[f] ?? '').startsWith(String(v)) : String(r[f] ?? '') === String(v)));
            rows = rows.slice().sort((a, b) => { for (const f of this._order) { if (a[f] < b[f]) return -1; if (a[f] > b[f]) return 1; } return 0; });
            this._rows = rows; this._i = -1;
        }
        next() { this._i++; this._cur = this._rows[this._i] || null; this._pending = {}; return !!this._cur; }
        hasNext() { return this._i + 1 < this._rows.length; }
        get(f, v) { if (v === undefined) { v = f; f = 'sys_id'; }
            this._cur = table(this._t).find((r) => String(r[f]) === String(v)) || null; this._pending = {}; return !!this._cur; }
        getValue(f) { const r = this._new || this._cur; const v = r ? r[f] : null; return v === undefined || v === null ? null : String(v); }
        getUniqueValue() { return (this._new || this._cur).sys_id; }
        setValue(f, v) { (this._new ? this._new : this._pending)[f] = v; }
        initialize() { this._new = {}; }
        insert() {
            const row = { sys_id: newId(), sys_created_on: String(seq).padStart(8, '0'), ...this._new };
            const keys = unique[this._t];
            if (keys && table(this._t).some((r) => keys.every((k) => String(r[k]) === String(row[k])))) { return null; }  // unique index
            table(this._t).push(row); log.writes.push(['insert', this._t, row.sys_id]); this._new = null; this._cur = row;
            return row.sys_id;
        }
        update() {
            const extra = {};
            if (this.work_notes !== undefined) { extra.work_notes = this.work_notes; delete this.work_notes; }
            Object.assign(this._cur, this._pending, extra); this._pending = {};
            log.writes.push(['update', this._t, this._cur.sys_id]);
            return this._cur.sys_id;
        }
    }

    class GlideAggregate extends GlideRecord {
        addAggregate(fn) { this._agg = fn; }
        next() { if (this._done) { return false; } this._done = true; this._count = this._rows.length; return true; }
        getAggregate() { return String(this._count); }
    }

    const gs = {
        getProperty: (k, d) => (k in properties ? properties[k] : d),
        eventQueue: (name, gr, p1, p2) => log.events.push([name, gr.getUniqueValue(), p1, p2]),
        info: (m) => log.info.push(m),
        getUserID: () => 'user-admin',
        getUserName: () => 'admin',
    };
    const Class = { create: () => function () { this.initialize.apply(this, arguments); } };

    const ctx = vm.createContext({ GlideRecord, GlideAggregate, GlideDateTime, gs, Class, JSON, Math, String, Date, RegExp, Object, parseInt });
    for (const f of ['EchoCore.js', 'EchoService.js']) {
        vm.runInContext(fs.readFileSync(path.join(scriptsDir, f), 'utf8'), ctx, { filename: f });
    }
    ctx.EchoService.prototype.SCOPE = scope;   // what the installer sets once (setup.mjs writes it into the file)
    const run = (file) => vm.runInContext(fs.readFileSync(file, 'utf8'), ctx, { filename: path.basename(file) });
    return { db, table, log, ctx, run, T, EchoService: ctx.EchoService, GlideRecord, newId };
}

// Load the demo's 38 cases into the mock tables, with event times as UTC strings for local dates near `today`.
function seedDemo(platform, cases, { today = '2026-12-13', localTime = '09:00', tzOffsetMinutes = 330 } = {}) {
    const [Y, M, D] = today.split('-').map(Number);
    const [h, mi] = localTime.split(':').map(Number);
    const ids = {};
    for (const c of cases) {
        const sid = platform.newId();
        ids[c.id] = sid;
        platform.table(platform.T.CASE).push({ sys_id: sid, number: c.id, priority: String(5 - c.u), active: 'true',
            echo_level: null, echo_score: null, assignment_group: '' });
        c.ev.forEach((e, i) => {
            const ms = Date.UTC(Y, M - 1, D + e.d, h, mi, i) - tzOffsetMinutes * 60000;   // local time -> UTC
            const d = new Date(ms);
            const p = (n) => String(n).padStart(2, '0');
            platform.table(platform.T.EVENT).push({ sys_id: platform.newId(), support_case: sid, event_type: e.t, department: e.dep,
                actor: e.by, note: e.x, sys_created_on: p(i),
                occurred_at: `${d.getUTCFullYear()}-${p(d.getUTCMonth() + 1)}-${p(d.getUTCDate())} ${p(d.getUTCHours())}:${p(d.getUTCMinutes())}:${p(d.getUTCSeconds())}` });
        });
    }
    return ids;
}

module.exports = { makePlatform, seedDemo };
