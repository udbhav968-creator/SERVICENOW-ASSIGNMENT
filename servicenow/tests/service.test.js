// Runs the real EchoService.js (unmodified) against the in-memory glide mock.
// Run with:  node --test servicenow/tests/*.test.js
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const { makePlatform, seedDemo } = require('./glide_mock');

const FIX = path.join(__dirname, '..', '..', 'backend', 'tests', 'fixtures');
const state = JSON.parse(fs.readFileSync(path.join(FIX, 'state_day0.json'), 'utf8'));
const expected = new Map(JSON.parse(fs.readFileSync(path.join(FIX, 'expected_day0.json'), 'utf8')).map((e) => [e.id, e]));

function setup(opts = {}) {
    const p = makePlatform({ now: '2026-12-13 04:00:00', properties: { 'x_nexus.case_manager_group': GRP }, ...opts });
    const ids = seedDemo(p, state.cases, opts);
    return { p, ids, svc: new p.EchoService() };
}
const GRP = '0123456789abcdef0123456789abcdef';   // a sys_id-shaped group id
const caseRow = (p, sid) => p.table(p.T.CASE).find((r) => r.sys_id === sid);
const flagsOf = (p, sid) => p.table(p.T.FLAG).filter((f) => f.support_case === sid);

test('scanAll reproduces the demo: level, score and flags for all 38 cases', () => {
    const { p, ids, svc } = setup();
    const r = svc.scanAll();
    assert.strictEqual(r.scanned, 38);
    for (const [num, sid] of Object.entries(ids)) {
        const e = expected.get(num), row = caseRow(p, sid);
        assert.deepStrictEqual([row.echo_level, Number(row.echo_score)], [e.level, e.score], num);
        assert.deepStrictEqual(flagsOf(p, sid).map((f) => f.detector).sort(), [...e.kinds].sort(), num);
    }
    const failing = [...expected.values()].filter((e) => e.level === 'failing').map((e) => e.id).sort();
    assert.deepStrictEqual(p.log.events.map(([, sid]) => Object.keys(ids).find((k) => ids[k] === sid)).sort(), failing);
    assert.ok(failing.every((n) => caseRow(p, ids[n]).assignment_group === GRP && /^\[ECHO\]/.test(caseRow(p, ids[n]).work_notes)));
});

test('a second scan writes nothing', () => {
    const { p, svc } = setup();
    svc.scanAll();
    const before = p.log.writes.length, events = p.log.events.length;
    svc.scanAll();
    assert.strictEqual(p.log.writes.length, before);
    assert.strictEqual(p.log.events.length, events);
});

test('false positives are respected; acknowledged stays acknowledged; recurrence reopens', () => {
    const { p, ids, svc } = setup();
    svc.scanAll();
    const fl = flagsOf(p, ids['C-1070']).find((f) => f.detector === 'loop');
    fl.state = 'false_positive';
    svc.scanAll();
    assert.strictEqual(fl.state, 'false_positive');
    assert.strictEqual(caseRow(p, ids['C-1070']).echo_level, 'ok');

    const st = flagsOf(p, ids['C-1042']).find((f) => f.detector === 'stall');
    st.state = 'acknowledged'; st.weight = 1;
    svc.scanAll();
    assert.strictEqual(st.state, 'acknowledged'); assert.notStrictEqual(String(st.weight), '1');
    st.state = 'resolved';
    svc.scanAll();
    assert.strictEqual(st.state, 'open');
});

test('flags resolve when the student confirms help', () => {
    const { p, ids, svc } = setup();
    svc.scanAll();
    const sid = ids['C-1042'];
    [['esc', 'dos', 'f'], ['sup', 'fin', 'f'], ['vyes', 'fin', 's']].forEach(([t, dep, by], i) =>
        p.table('x_nexus_case_event').push({ sys_id: 'n' + i, support_case: sid, event_type: t, department: dep, actor: by, note: t,
            occurred_at: '2026-12-13 03:0' + i + ':00', sys_created_on: 'z' + i }));
    const gr = new p.GlideRecord('x_nexus_support_case');
    gr.get(sid);
    const r = svc.reassess(gr);
    assert.strictEqual(r.level, 'resolved');
    assert.ok(flagsOf(p, sid).every((f) => f.state === 'resolved'));
});

test('race: a duplicate insert caught by the unique index becomes an update', () => {
    const { p, ids, svc } = setup();
    const sid = ids['C-1042'];
    p.table('x_nexus_echo_flag').push({ sys_id: 'other-process', support_case: sid, detector: 'loop', state: 'open', weight: 1, headline: 'old', detail: 'old' });
    svc._insertFlag(sid, { k: 'loop', w: 35, h: 'Circular referral', x: 'fresh' });
    const loops = flagsOf(p, sid).filter((f) => f.detector === 'loop');
    assert.strictEqual(loops.length, 1);
    assert.deepStrictEqual([String(loops[0].weight), loops[0].detail], ['35', 'fresh']);
});

test('days are counted on the local (IST) calendar date, not the UTC date', () => {
    // An event at 00:30 IST on 13 Dec is 19:00 UTC on 12 Dec. It must count as "today".
    const p = makePlatform({ tzOffsetMinutes: 330, now: '2026-12-13 04:00:00' });
    p.table('x_nexus_support_case').push({ sys_id: 'c1', number: 'T', priority: '2', active: 'true' });
    p.table('x_nexus_case_event').push({ sys_id: 'e1', support_case: 'c1', event_type: 'sub', department: 'cou', actor: 's', note: 'x',
        occurred_at: '2026-12-12 19:00:00', sys_created_on: '1' });
    const ev = new p.EchoService()._eventsFor(['c1'], new p.EchoService()._localDay());
    assert.strictEqual(ev.c1[0].d, 0);
    const utc = makePlatform({ tzOffsetMinutes: 0, now: '2026-12-13 04:00:00' });
    utc.table('x_nexus_case_event').push({ sys_id: 'e1', support_case: 'c1', event_type: 'sub', department: 'cou', actor: 's', note: 'x',
        occurred_at: '2026-12-12 19:00:00', sys_created_on: '1' });
    assert.strictEqual(new utc.EchoService()._eventsFor(['c1'], new utc.EchoService()._localDay()).c1[0].d, -1);
});

test('scanAll batches its reads instead of querying per case', () => {
    const { p, svc } = setup();
    let queries = 0;
    const orig = p.GlideRecord.prototype.query;
    p.GlideRecord.prototype.query = function () { queries++; return orig.call(this); };
    svc.scanAll();
    p.GlideRecord.prototype.query = orig;
    assert.ok(queries <= 6, `expected a handful of batched queries for 38 cases, got ${queries}`);
});

test('a real scope prefix: tables, event and property all follow EchoService.SCOPE', () => {
    const sc = 'x_1234567_nexus';
    const p = makePlatform({ scope: sc, now: '2026-12-13 04:00:00', properties: { [sc + '.case_manager_group']: GRP } });
    const ids = seedDemo(p, state.cases);
    const svc = new p.EchoService();
    assert.deepStrictEqual(JSON.parse(JSON.stringify(svc.checkInstall())), { scope: sc, ok: true, caseManagerGroup: true,
        tables: { [sc + '_support_case']: true, [sc + '_case_event']: true, [sc + '_echo_flag']: true } });
    svc.scanAll();
    assert.ok(p.table(sc + '_echo_flag').length > 0);
    assert.ok(p.log.events.every(([name]) => name === sc + '.echo.failing'));
    assert.strictEqual(caseRow(p, ids['C-1042']).assignment_group, GRP);
});

test('checkInstall reports a scope that does not match the tables you created', () => {
    const p = makePlatform({ scope: 'x_nexus', tables: ['x_1234567_nexus_support_case'] });
    const r = new p.EchoService().checkInstall();
    assert.strictEqual(r.ok, false);
    assert.strictEqual(r.tables.x_nexus_support_case, false);
});

test('the case-manager group can be given by name instead of sys_id', () => {
    const p = makePlatform({ now: '2026-12-13 04:00:00', properties: { 'x_nexus.case_manager_group': 'NEXUS case managers' } });
    p.table('sys_user_group').push({ sys_id: 'a'.repeat(32), name: 'NEXUS case managers' });
    const ids = seedDemo(p, state.cases);
    const svc = new p.EchoService();
    assert.strictEqual(svc.caseManagerGroup(), 'a'.repeat(32));
    assert.strictEqual(svc.checkInstall().caseManagerGroup, true);
    svc.scanAll();
    assert.strictEqual(caseRow(p, ids['C-1042']).assignment_group, 'a'.repeat(32));
});

test('a group name that does not exist resolves to nothing, and checkInstall says so', () => {
    const p = makePlatform({ properties: { 'x_nexus.case_manager_group': 'No such group' } });
    const svc = new p.EchoService();
    assert.strictEqual(svc.caseManagerGroup(), '');
    assert.strictEqual(svc.checkInstall().caseManagerGroup, false);
});
