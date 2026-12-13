// Run with:  node --test servicenow/tests/*.test.js
// Checks the ServiceNow-side EchoCore against the browser demo's output for all 38 seeded cases.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const EchoCore = require('../script_includes/EchoCore.js');

const FIX = path.join(__dirname, '..', '..', 'backend', 'tests', 'fixtures');
const load = (f) => JSON.parse(fs.readFileSync(path.join(FIX, f), 'utf8'));

for (const day of [0, 3]) {
    test(`EchoCore matches the demo on day ${day}`, () => {
        const state = load(`state_day${day}.json`);
        const expected = new Map(load(`expected_day${day}.json`).map((e) => [e.id, e]));
        assert.strictEqual(state.cases.length, 38);
        for (const c of state.cases) {
            const r = EchoCore.assess({ events: c.ev, urgency: c.u, day: state.day });
            const e = expected.get(c.id);
            assert.deepStrictEqual(
                [r.status, r.level, r.score, r.findings.map((f) => f.k), r.path],
                [e.status, e.level, e.score, e.kinds, e.path], c.id);
        }
    });
}

test('suppressing a detector removes it and lowers the score', () => {
    const c = load('state_day0.json').cases.find((x) => x.id === 'C-1070');
    const a = EchoCore.assess({ events: c.ev, urgency: c.u, day: 0 });
    const b = EchoCore.assess({ events: c.ev, urgency: c.u, day: 0, suppressed: ['loop'] });
    assert.ok(a.findings.some((f) => f.k === 'loop'));
    assert.ok(!b.findings.some((f) => f.k === 'loop') && b.score < a.score && b.level === 'ok');
});

test('input events are not mutated and order does not matter', () => {
    const c = load('state_day0.json').cases.find((x) => x.id === 'C-1042');
    const snapshot = JSON.stringify(c.ev);
    const shuffled = c.ev.slice().reverse();
    const a = EchoCore.assess({ events: c.ev, urgency: c.u, day: 0 });
    const b = EchoCore.assess({ events: shuffled, urgency: c.u, day: 0 });
    assert.strictEqual(JSON.stringify(c.ev), snapshot);
    assert.strictEqual(a.score, b.score);
    assert.deepStrictEqual(a.findings.map((f) => f.k).sort(), b.findings.map((f) => f.k).sort());
});

test('similarity handles empty and unrelated text', () => {
    assert.strictEqual(EchoCore.similarity('', 'fees'), 0);
    assert.strictEqual(EchoCore.similarity('visa letter', 'hostel leak'), 0);
    assert.strictEqual(EchoCore.similarity('fees unpaid exams', 'fees unpaid exams'), 1);
});

test('EchoCore matches the Python engine on crafted edge cases, including explanation text', () => {
    for (const c of load('crafted_cases.json')) {
        const r = EchoCore.assess({ events: c.events, urgency: c.urgency, day: 0 });
        assert.deepStrictEqual(
            { status: r.status, level: r.level, score: r.score, kinds: r.findings.map((f) => f.k), details: r.findings.map((f) => f.x) },
            c.expected, c.name);
    }
});

test('dayNumber counts calendar days, which is what local-date offsets need', () => {
    assert.strictEqual(EchoCore.dayNumber('2026-12-13') - EchoCore.dayNumber('2026-12-12'), 1);
    assert.strictEqual(EchoCore.dayNumber('2027-01-01') - EchoCore.dayNumber('2026-12-31'), 1);
    assert.strictEqual(EchoCore.dayNumber('2028-03-01') - EchoCore.dayNumber('2028-02-28'), 2);   // leap year
    assert.strictEqual(EchoCore.dayNumber('2026-12-13 23:30:00'), EchoCore.dayNumber('2026-12-13'));
    assert.ok(Number.isNaN(EchoCore.dayNumber('not a date')));
});

for (const day of [0, 3]) {
    test(`nextAction picks the same action as the demo on day ${day}`, () => {
        const state = load(`state_day${day}.json`);
        const expected = new Map(load(`expected_day${day}.json`).map((e) => [e.id, e]));
        for (const c of state.cases) {
            const r = EchoCore.assess({ events: c.ev, urgency: c.u, day: state.day });
            assert.strictEqual(EchoCore.nextAction(r, c.u).key, expected.get(c.id).action, c.id);
        }
    });
}
