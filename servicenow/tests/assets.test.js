// The generated ATF specs and the in-instance demo loader, run against the glide mock.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const { makePlatform } = require('./glide_mock');

const FIX = path.join(__dirname, '..', '..', 'backend', 'tests', 'fixtures');
const expected = new Map(JSON.parse(fs.readFileSync(path.join(FIX, 'expected_day0.json'), 'utf8')).map((e) => [e.id, e]));

// Minimal Jasmine: enough for the matchers the specs use.
// Like ATF, specs only run when the script calls jasmine.getEnv().execute(): a spec that forgets it runs nothing.
function jasmine(ctx) {
    const results = [], queue = [];
    const deepEq = (a, b) => JSON.stringify(a) === JSON.stringify(b);
    ctx.describe = (name, fn) => fn();
    ctx.it = (name, fn) => queue.push([name, fn]);
    ctx.jasmine = { getEnv: () => ({ execute: () => queue.splice(0).forEach(([name, fn]) => {
        try { fn(); results.push([name, null]); } catch (e) { results.push([name, e.message]); } }) }) };
    ctx.expect = (a) => ({
        toBe: (b) => { if (a !== b) throw new Error(`expected ${JSON.stringify(a)} to be ${JSON.stringify(b)}`); },
        toEqual: (b) => { if (!deepEq(a, b)) throw new Error(`expected ${JSON.stringify(a)} to equal ${JSON.stringify(b)}`); },
    });
    Object.assign(ctx, { outputs: {}, steps: () => ({}), params: {}, stepResult: {}, assertEqual: () => {} });
    return results;
}

for (const spec of ['ATF_EchoCore_spec.js', 'ATF_EchoService_spec.js']) {
    test(`ATF spec ${spec} passes`, () => {
        const p = makePlatform({ now: '2026-12-13 04:00:00' });
        const results = jasmine(p.ctx);
        p.run(path.join(__dirname, '..', 'atf', spec));
        assert.ok(results.length >= 2, 'spec ran no tests');
        const failed = results.filter(([, err]) => err);
        assert.deepStrictEqual(failed, []);
    });
}

test('the ATF spec really fails when the engine is wrong', () => {
    const p = makePlatform({ now: '2026-12-13 04:00:00' });
    const results = jasmine(p.ctx);
    const real = p.ctx.EchoCore.assess;
    p.ctx.EchoCore.assess = (i) => { const r = real(i); r.score = Math.max(0, r.score - 1); return r; };
    p.run(path.join(__dirname, '..', 'atf', 'ATF_EchoCore_spec.js'));
    assert.ok(results.some(([, err]) => err));
});

test('the background-script loader seeds 38 cases that ECHO assesses exactly like the demo', () => {
    const p = makePlatform({ now: '2026-12-13 04:00:00', tzOffsetMinutes: 330 });
    p.run(path.join(__dirname, '..', 'seed', 'seed_demo_data.js'));
    assert.strictEqual(p.table('x_nexus_support_case').length, 38);
    assert.match(p.log.info.at(-1), /seeded 38 cases/);
    new p.EchoService().scanAll();
    for (const row of p.table('x_nexus_support_case')) {
        const e = expected.get(row.number);
        assert.deepStrictEqual([row.echo_level, Number(row.echo_score)], [e.level, e.score], row.number);
    }
});
