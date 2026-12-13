// The ServiceNow SDK project in servicenow/sdk-app: setup.mjs, the generated Fluent files, and the scripts
// that `npm run demo:group`, `demo:data` and `verify` run on the instance, exercised against the glide mock.
'use strict';
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const os = require('os');
const path = require('path');
const { spawnSync } = require('child_process');
const { makePlatform } = require('./glide_mock');

const APP = path.join(__dirname, '..', 'sdk-app');
const SCOPE = 'x_1234567_nexus';
const schema = JSON.parse(fs.readFileSync(path.join(__dirname, '..', 'schema', 'tables.json'), 'utf8'));

function setUp(scope = SCOPE) {
    const dir = fs.mkdtempSync(path.join(os.tmpdir(), 'nexus-sdk-'));
    fs.cpSync(APP, dir, { recursive: true, filter: (p) => !/^(node_modules|src|exec)([\\/]|$)/.test(path.relative(APP, p)) });
    const r = spawnSync(process.execPath, [path.join(dir, 'setup.mjs'), '--scope', scope, '--offline'], { encoding: 'utf8' });
    assert.strictEqual(r.status, 0, r.stderr);
    return dir;
}
const files = (dir) => fs.readdirSync(dir, { recursive: true }).filter((f) => fs.statSync(path.join(dir, f)).isFile());

test('setup.mjs writes a project for the real scope, with nothing left on the placeholder', () => {
    const dir = setUp();
    const cfg = JSON.parse(fs.readFileSync(path.join(dir, 'now.config.json'), 'utf8'));
    assert.strictEqual(cfg.scope, SCOPE);
    assert.match(cfg.scopeId, /^[0-9a-f]{32}$/);
    for (const sub of ['src', 'exec']) {
        for (const f of files(path.join(dir, sub))) {
            const text = fs.readFileSync(path.join(dir, sub, f), 'utf8');
            assert.ok(!/x_nexus(?![a-z0-9])/.test(text.replaceAll(SCOPE, '')), `${f} still mentions x_nexus`);
            assert.ok(!text.includes('__NEXUS_TZ__'), f);
        }
    }
    assert.match(fs.readFileSync(path.join(dir, 'src/scripts/EchoService.js'), 'utf8'), /SCOPE: 'x_1234567_nexus',/);
    assert.ok(!fs.readFileSync(path.join(dir, 'src/scripts/EchoCore.js'), 'utf8').includes('module.exports'));
    // running it again keeps the application id, so a second deploy updates the same app
    spawnSync(process.execPath, [path.join(dir, 'setup.mjs'), '--scope', SCOPE, '--offline']);
    assert.strictEqual(JSON.parse(fs.readFileSync(path.join(dir, 'now.config.json'), 'utf8')).scopeId, cfg.scopeId);
});

test('setup.mjs refuses scopes the platform would reject', () => {
    for (const bad of ['x_123456789012_nexus', 'X_ABC_nexus', 'y_1_nexus', 'x_1_nexus_']) {
        const r = spawnSync(process.execPath, [path.join(APP, 'setup.mjs'), '--scope', bad, '--offline'], { encoding: 'utf8' });
        assert.notStrictEqual(r.status, 0, bad);
    }
});

test('the Fluent template matches the schema: tables, columns, includes, form fields, name lengths', () => {
    const dir = setUp();
    const fluent = files(path.join(dir, 'src/fluent')).map((f) => fs.readFileSync(path.join(dir, 'src/fluent', f), 'utf8')).join('\n');
    for (const t of schema.tables) {
        const name = t.name.replace(schema.scope, SCOPE);
        assert.ok(name.length <= 30, name);
        assert.match(fluent, new RegExp(`export const ${name} = Table\\(\\{\\n    name: "${name}"`));
        for (const c of t.columns) { assert.match(fluent, new RegExp(`\\b${c.name}: \\w+Column\\(`), `${name}.${c.name}`); }
    }
    for (const [, rel] of fluent.matchAll(/Now\.include\('\.\.\/scripts\/([^']+)'\)/g)) {
        assert.ok(fs.existsSync(path.join(dir, 'src/scripts', rel)), rel);
    }
    const own = new Set(schema.tables.flatMap((t) => t.columns.map((c) => c.name)));
    const task = new Set(['number', 'short_description', 'priority', 'state', 'assignment_group', 'assigned_to', 'work_notes']);
    for (const [, f] of fluent.matchAll(/field: "(\w+)", type: 'table_field'/g)) { assert.ok(own.has(f) || task.has(f), f); }
    assert.ok(`${SCOPE}.echo.failing`.length <= 40);   // sysevent_register.event_name is truncated at 40
});

function instance(dir) {
    const p = makePlatform({ scope: SCOPE, now: '2026-12-13 04:00:00', tzOffsetMinutes: 330, scriptsDir: path.join(dir, 'src/scripts'),
        properties: { [`${SCOPE}.case_manager_group`]: 'NEXUS case managers' } });   // the Property's installed value
    p.table('sys_user_role').push({ sys_id: 'r'.repeat(32), name: `${SCOPE}.case_manager` });
    const run = (f) => p.run(path.join(dir, 'exec', f));
    return { p, run };
}

test('demo:group, demo:data and verify work end to end, and running them twice changes nothing', () => {
    const dir = setUp();
    const { p, run } = instance(dir);
    assert.match(fs.readFileSync(path.join(dir, 'src/scripts/EchoService.js'), 'utf8'), /SCOPE: 'x_1234567_nexus'/);

    run('group.js'); run('group.js');
    assert.strictEqual(p.table('sys_user_group').length, 1);
    assert.strictEqual(p.table('sys_group_has_role').length, 1);
    assert.strictEqual(p.table('sys_user_grmember').length, 1);

    run('seed.js'); run('seed.js');
    assert.strictEqual(p.table(`${SCOPE}_support_case`).length, 38);
    assert.ok(p.log.info.some((m) => /already loaded/.test(m)));

    p.log.info.length = 0;
    run('verify.js');
    const out = p.log.info.filter((l) => !l.startsWith('[ECHO]'));   // scanAll logs its own progress too
    assert.strictEqual(out[0], 'NEXUS with ECHO live check: 7 passed, 0 failed', out.join('\n'));
    assert.ok(out.slice(1).every((l) => l.startsWith('PASS')), out.join('\n'));
});

test('verify reports FAIL when the engine on the instance disagrees with the demo', () => {
    const dir = setUp();
    const { p, run } = instance(dir);
    run('group.js'); run('seed.js');
    const real = p.ctx.EchoCore.assess;
    p.ctx.EchoCore.assess = (i) => { const r = real(i); if (r.score > 0) { r.score -= 1; } return r; };
    p.log.info.length = 0;
    run('verify.js');
    assert.ok(p.log.info.some((l) => /live check: \d+ passed, [1-9]\d* failed/.test(l)), p.log.info.join('\n'));
    assert.ok(p.log.info.some((l) => /^FAIL {2}engine/.test(l)), p.log.info.join('\n'));
});

test('verify reports FAIL when the demo data or the group is missing', () => {
    const dir = setUp();
    const { p, run } = instance(dir);
    run('verify.js');
    assert.ok(p.log.info.some((l) => /^FAIL {2}install: case-manager group/.test(l)));
    assert.ok(p.log.info.some((l) => /^FAIL {2}demo data/.test(l)));
});
