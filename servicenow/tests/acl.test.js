// The consent ACL scripts, run for every combination of role, department, author and consent value.
const test = require('node:test');
const assert = require('node:assert');
const fs = require('fs');
const path = require('path');
const vm = require('vm');

const src = (f) => fs.readFileSync(path.join(__dirname, '..', 'acls', f), 'utf8');

function runAcl(file, { roles = [], event, caseRec, scope = 'x_nexus' }) {
    const current = {
        getValue: (f) => (f in event ? String(event[f]) : null),
        support_case: { getRefRecord: () => ({ getValue: (f) => (f in caseRec ? String(caseRec[f]) : null) }) },
    };
    const ctx = vm.createContext({ current, gs: { hasRole: (r) => roles.includes(r) }, String, RegExp,
        EchoService: { prototype: { SCOPE: scope } } });
    vm.runInContext(src(file), ctx);
    return ctx.answer;
}

const BOOLS = [['1', '0'], ['true', 'false']];   // the platform's string form, whichever it is

for (const [T, F] of BOOLS) {
    test(`row ACL: counselling events follow consent (booleans as "${T}"/"${F}")`, () => {
        const ev = (dep) => ({ department: dep, actor: 'f', event_type: 'ack' });
        assert.strictEqual(runAcl('case_event_read.js', { roles: ['x_nexus.staff'], event: ev('fin'), caseRec: { consent_counselling: F } }), true);
        assert.strictEqual(runAcl('case_event_read.js', { roles: ['x_nexus.staff'], event: ev('cou'), caseRec: { consent_counselling: F } }), false);
        assert.strictEqual(runAcl('case_event_read.js', { roles: ['x_nexus.staff'], event: ev('cou'), caseRec: { consent_counselling: T } }), true);
        assert.strictEqual(runAcl('case_event_read.js', { roles: ['x_nexus.counselling'], event: ev('cou'), caseRec: { consent_counselling: F } }), true);
        assert.strictEqual(runAcl('case_event_read.js', { roles: ['x_nexus.case_manager'], event: ev('cou'), caseRec: { consent_counselling: F } }), true);
    });

    test(`field ACL: the student's own words follow consent (booleans as "${T}"/"${F}")`, () => {
        const s = (t) => ({ actor: 's', event_type: t });
        assert.strictEqual(runAcl('case_event_note_read.js', { roles: ['x_nexus.staff'], event: s('smsg'), caseRec: { consent_words: F } }), false);
        assert.strictEqual(runAcl('case_event_note_read.js', { roles: ['x_nexus.staff'], event: s('smsg'), caseRec: { consent_words: T } }), true);
        assert.strictEqual(runAcl('case_event_note_read.js', { roles: ['x_nexus.staff'], event: s('vno'), caseRec: { consent_words: F } }), true);
        assert.strictEqual(runAcl('case_event_note_read.js', { roles: ['x_nexus.staff'], event: { actor: 'f', event_type: 'ack' }, caseRec: { consent_words: F } }), true);
        assert.strictEqual(runAcl('case_event_note_read.js', { roles: ['x_nexus.case_manager'], event: s('smsg'), caseRec: { consent_words: F } }), true);
    });
}

test('missing consent value means no consent', () => {
    assert.strictEqual(runAcl('case_event_note_read.js', { roles: ['x_nexus.staff'], event: { actor: 's', event_type: 'smsg' }, caseRec: {} }), false);
    assert.strictEqual(runAcl('case_event_read.js', { roles: ['x_nexus.staff'], event: { department: 'cou', actor: 's' }, caseRec: {} }), false);
});

test('ACL roles follow the configured scope, so a real instance prefix works', () => {
    const sc = 'x_1234567_nexus';
    const ev = { department: 'cou', actor: 'f', event_type: 'ack' };
    assert.strictEqual(runAcl('case_event_read.js', { scope: sc, roles: [sc + '.counselling'], event: ev, caseRec: { consent_counselling: '0' } }), true);
    assert.strictEqual(runAcl('case_event_read.js', { scope: sc, roles: ['x_nexus.counselling'], event: ev, caseRec: { consent_counselling: '0' } }), false);
});
