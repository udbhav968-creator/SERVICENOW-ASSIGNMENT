/**
 * EchoCore - the ECHO failed-journey detectors as a pure function (no GlideRecord, no I/O).
 *
 * Script Include:  Name = EchoCore,  Client callable = false,  Accessible from = This application scope only.
 * Written in ES5 on purpose so it runs on every ServiceNow JavaScript engine.
 * The identical rules exist in backend/nexus/echo.py and demo/index.html; all three are tested
 * against the same fixtures (backend/tests/test_parity.py, servicenow/tests/parity.test.js).
 *
 * input:  { events: [{d, t, dep, by, x}], urgency: 1..4, day: 0, suppressed: ['loop', ...] }
 *         d = whole days relative to today (negative = past); see EchoService for how it is derived.
 *         t = sub|ref|ack|smsg|stf|appt|sup|done|vsent|vyes|vno|esc|ctx
 *         by = s (student) | f (staff) | sys
 * output: { status, findings: [{k, w, h, x}], score: 0..100, level: failing|risk|ok|resolved }
 */
var EchoCore = (function () {
    'use strict';

    var DEPT = {
        adv: { name: 'Academic Advising', short: 'Advising' }, cou: { name: 'Counselling', short: 'Counselling' },
        fin: { name: 'Financial Aid', short: 'Fin. Aid' }, reg: { name: 'Registrar', short: 'Registrar' },
        dis: { name: 'Disability Services', short: 'Disability' }, hou: { name: 'Housing', short: 'Housing' },
        int: { name: 'International Office', short: 'Intl Office' }, car: { name: 'Career Services', short: 'Careers' },
        dos: { name: 'Dean of Students', short: 'Case mgr' }
    };
    var URGENCY = { 1: 'low', 2: 'medium', 3: 'high', 4: 'critical' };
    var STALL_DAYS = { 1: 7, 2: 4, 3: 2, 4: 1 };
    var AGE_DAYS = { 1: 21, 2: 14, 3: 7, 4: 3 };
    var MULT = { 1: 0.8, 2: 1.0, 3: 1.2, 4: 1.4 };
    var MEANINGFUL = { ack: 1, stf: 1, appt: 1, sup: 1, esc: 1, ctx: 1 };
    var STOP = {};
    ("i my me the and a an to of for in on is it am be but so that this was have has not can at with we are " +
        "i'm i've don't can't still need from because before about been " +
        "mera mere meri mujhe main hai hain nahi nahin aur bhi raha rahi rahe tha thi kya kar karna par toh yeh woh hum")
        .split(' ').forEach(function (w) { STOP['$' + w] = 1; });
    // Romanised Hindi -> English, kept identical to backend/nexus/echo.py _NORMALISE
    var NORM = { paise: 'money', paisa: 'money', neend: 'sleep', pareshan: 'stress', tension: 'stress', pariksha: 'exam',
        imtihan: 'exam', kiraya: 'rent', padhai: 'study', naukri: 'job', akela: 'lonely', udaas: 'sad', bimar: 'ill',
        chutti: 'leave', bhari: 'paid' };
    var RESOLVED = /thank|sorted|resolved|solved|fixed now|ho gaya|all good|no longer need/;

    // Own-property checks: a code such as 'constructor' must not resolve to Object.prototype members.
    function known(dep) { return Object.prototype.hasOwnProperty.call(DEPT, dep); }
    function name(dep) { return known(dep) ? DEPT[dep].name : (dep || 'Unknown department'); }
    function short(dep) { return known(dep) ? DEPT[dep].short : (dep || 'Unknown'); }
    function ago(n) { return n <= 0 ? 'today' : n === 1 ? 'yesterday' : n + ' days ago'; }

    // Rhino-era engines do not guarantee a stable sort, so sort on (key, original position).
    function stableSort(arr, key, desc) {
        return arr.map(function (v, i) { return { v: v, i: i, k: key(v) }; })
            .sort(function (a, b) { return a.k === b.k ? a.i - b.i : (desc ? b.k - a.k : a.k - b.k); })
            .map(function (o) { return o.v; });
    }
    function filter(arr, fn) { return arr.filter(fn); }
    function last(arr) { return arr.length ? arr[arr.length - 1] : null; }
    function lastOfType(ev, t) { return last(filter(ev, function (e) { return e.t === t; })); }

    function tokens(s) {
        var set = {}, n = 0;
        String(s || '').toLowerCase().replace(/[^a-z' ]/g, ' ').split(/\s+/).forEach(function (w) {
            if (w.length > 2 && !STOP['$' + w]) {
                var stem = '$' + (Object.prototype.hasOwnProperty.call(NORM, w) ? NORM[w] : w).replace(/s$/, '');
                if (!set[stem]) { set[stem] = 1; n++; }
            }
        });
        return { set: set, n: n };
    }
    function similarity(a, b) {
        var A = tokens(a), B = tokens(b), hit = 0, k;
        if (!A.n || !B.n) { return 0; }
        for (k in A.set) { if (B.set[k]) { hit++; } }
        return hit / Math.sqrt(A.n * B.n);
    }

    function visible(events, day) { return stableSort(events, function (e) { return e.d; }).filter(function (e) { return e.d <= day; }); }

    function journeyPath(ev) {
        var p = [];
        ev.forEach(function (e) {
            if ((e.t === 'sub' || e.t === 'ref' || e.t === 'esc') && p[p.length - 1] !== e.dep) { p.push(e.dep); }
        });
        return p;
    }

    function statusOf(ev) {
        var idx = -1, i, after;
        for (i = 0; i < ev.length; i++) { if (ev[i].t === 'sup') { idx = i; } }
        if (idx < 0) {   // no support recorded: resolved only if the student told us they are fine
            var v = last(filter(ev, function (e) { return e.t === 'vyes' || e.t === 'vno'; }));
            return v && v.t === 'vyes' ? 'resolved' : 'open';
        }
        after = ev.slice(idx + 1);
        if (after.some(function (e) { return e.t === 'vyes'; })) { return 'resolved'; }
        if (after.some(function (e) { return e.t === 'vno'; })) { return 'open'; }
        return 'verifying';
    }

    function detect(ev, st, u, day) {
        var F = [], refs = filter(ev, function (e) { return e.t === 'ref'; }), escs = filter(ev, function (e) { return e.t === 'esc'; });
        var lr = last(refs), le = last(escs), owned = !!le && (!lr || le.d >= lr.d);
        var path = journeyPath(ev), hasSup = ev.some(function (e) { return e.t === 'sup'; });
        var ls = lastOfType(ev, 'sup'), vn = lastOfType(ev, 'vno');
        var gap, an, vs, i, loop = null, seen = {};

        if (!owned) {
            path.forEach(function (d) { if (seen['$' + d] && !loop) { loop = d; } seen['$' + d] = 1; });
            if (loop) {
                F.push({ k: 'loop', w: 35, h: 'Circular referral', x: 'Sent back to ' + name(loop) + ': ' + path.map(short).join(' → ') });
            } else if (refs.length >= 3 && !hasSup) {
                F.push({ k: 'chain', w: 25, h: 'Long referral chain', x: refs.length + ' handoffs and no support delivered' });
            }
            var dn = lastOfType(ev, 'done');
            if (dn && !ev.some(function (e) { return e.t === 'sup' && e.d >= dn.d; })) {
                F.push({ k: 'close', w: 25, h: 'Marked complete, nobody helped', x: 'The referral system closed this ' + ago(day - dn.d) + ', but no support was ever recorded' });
            }
        }

        if (vn && (!ls || vn.d >= ls.d) && !(le && le.d >= vn.d)) {
            // Explanations never quote the student: they are copied into work notes and flags that more staff can
            // read than the student's consent covers. The student's own words stay in the event trail, behind the ACLs.
            F.push({ k: 'vno', w: 45, h: "Student says the help didn't work", x: 'The student answered \u201cno\u201d when asked if they got the help they needed.' });
        }

        if (st !== 'verifying') {
            an = last(filter(ev, function (e) { return MEANINGFUL[e.t] || e.t === 'ref' || e.t === 'sub'; }));
            gap = an ? day - an.d : 0;      // no action recorded at all: nothing to measure a stall from
            if (an && gap > STALL_DAYS[u]) {
                F.push({ k: 'stall', w: 15 + Math.min(20, gap * 2), h: 'No progress for ' + gap + ' days',
                    x: 'Last real action was ' + ago(gap) + '. The limit for ' + URGENCY[u] + ' urgency is ' + STALL_DAYS[u] + ' day(s).' });
            }
        } else {
            vs = last(filter(ev, function (e) { return e.t === 'vsent' && e.d >= ls.d; }));
            if (!vs && day - ls.d >= 2) {
                F.push({ k: 'unver', w: 12, h: 'Help recorded, never checked', x: name(ls.dep) + ' recorded support ' + ago(day - ls.d) + '. Nobody has asked the student if it worked.' });
            }
            if (vs && day - vs.d >= 4) {
                F.push({ k: 'unver', w: 10, h: 'No answer to the check-in', x: 'Check-in sent ' + (day - vs.d) + ' days ago with no reply' });
            }
        }

        var stu = last(filter(ev, function (e) { return e.by === 's'; }));
        var ho = last(stableSort(refs.concat(escs), function (e) { return e.d; }));
        var sf = lastOfType(ev, 'stf');
        if (ho && stu && stu.d < ho.d && st !== 'verifying') {
            gap = day - Math.max(ho.d, sf ? sf.d : -1e9);
            if (gap >= (u >= 4 ? 2 : 3)) {
                if (RESOLVED.test(String(stu.x || '').toLowerCase())) {
                    F.push({ k: 'quiet', w: 8, h: 'Quiet, possibly sorted', x: 'Their last message sounded resolved, so check in before chasing.' });
                } else {
                    F.push({ k: 'silent', w: u >= 3 ? 30 : 20, h: 'Student went quiet after handoff', x: 'No reply since being sent to ' + name(ho.dep) + ' ' + (day - ho.d) + ' days ago' });
                }
            }
        }

        var msgs = filter(ev, function (e) { return e.by === 's' && (e.t === 'sub' || e.t === 'smsg'); });
        var k = 0, lre = null, deps = [];
        function addDep(d) { if (deps.indexOf(d) < 0) { deps.push(d); } }
        msgs.forEach(function (m, idx) {
            var earlier = msgs.slice(0, idx);
            if (earlier.some(function (o) { return o.dep !== m.dep && similarity(o.x, m.x) >= 0.3; })) {
                k++; lre = m; addDep(m.dep); earlier.forEach(function (o) { addDep(o.dep); });
            }
        });
        var cx = lastOfType(ev, 'ctx');
        if (k && !(cx && cx.d >= lre.d) && !(le && le.d >= lre.d)) {
            F.push({ k: 'retell', w: 10 + 5 * k, h: 'Told the same story ' + (k + 1) + ' times', x: 'Near-identical messages to ' + deps.map(name).join(', ') });
        }
        var age = day - ev[0].d, nDeps = 0, uniq = {};
        path.forEach(function (d) { if (!uniq['$' + d]) { uniq['$' + d] = 1; nDeps++; } });
        if (st === 'open' && !hasSup && !owned && age > AGE_DAYS[u]) {
            F.push({ k: 'drift', w: 20 + Math.min(15, age - AGE_DAYS[u]), h: 'No help after ' + age + ' days',
                x: 'Asked for help ' + age + ' days ago and has been through ' + nDeps + ' department(s), but nobody has delivered support yet. The limit for ' + URGENCY[u] + ' urgency is ' + AGE_DAYS[u] + ' days.' });
        }
        return F;
    }

    function assess(input) {
        var day = input.day || 0, u = input.urgency || 2, sup = {}, i;
        (input.suppressed || []).forEach(function (k) { sup[k] = 1; });
        var ev = visible(input.events || [], day), st = statusOf(ev), findings = [], score, level;
        if (st !== 'resolved' && ev.length) {
            findings = stableSort(detect(ev, st, u, day).filter(function (f) { return !sup[f.k]; }), function (f) { return f.w; }, true);
        }
        for (i = 0, score = 0; i < findings.length; i++) { score += findings[i].w; }
        score = Math.min(100, Math.round(score * MULT[u]));
        // The student's own "no, I still need help" always reaches a case manager, whatever the score.
        var saidNo = findings.some(function (f) { return f.k === 'vno'; });
        level = st === 'resolved' ? 'resolved' : (score >= 60 || saidNo) ? 'failing' : score >= 25 ? 'risk' : 'ok';
        return { status: st, findings: findings, score: score, level: level, path: journeyPath(ev) };
    }

    /**
     * Whole-day number for a 'yyyy-MM-dd' calendar date (days since 1970-01-01). Pure, so it is testable
     * outside the platform. EchoService feeds it the *local* date of each event (GlideDateTime.getLocalDate),
     * so an event at 23:30 IST counts on the day the student and staff saw it, not on the UTC day.
     */
    function dayNumber(ymd) {
        var m = /^(\d{4})-(\d{2})-(\d{2})/.exec(String(ymd || ''));
        if (!m) { return NaN; }
        return Math.round(Date.UTC(+m[1], +m[2] - 1, +m[3]) / 86400000);
    }

    /**
     * Orchestrate: the next best action for an assessed journey, in the same fixed priority order as
     * backend/nexus/orchestrate.py. `key` is one of own | reach | ver | esc | ctx | null.
     * input: the result of assess(), the case urgency, and optionally { loadPct } for the current department.
     */
    function nextAction(result, urgency, opts) {
        var k = {}, cur = result.path[result.path.length - 1], deps = [], seen = {};
        result.findings.forEach(function (f) { k[f.k] = 1; });
        result.path.forEach(function (d) { if (d !== 'dos' && !seen[d]) { seen[d] = 1; deps.push(name(d)); } });
        opts = opts || {};
        if (k.vno) { return { key: 'own', headline: 'Reopen and assign one case manager' }; }
        if (k.loop || k.chain || k.close) {
            return { key: 'own', headline: 'Stop the loop: one owner and a joint meeting', with: deps };
        }
        if (k.silent) {
            return urgency >= 3 ? { key: 'reach', headline: 'Welfare check: call or SMS the student today' }
                : { key: 'reach', headline: 'Send a friendly nudge with one clear next step' };
        }
        if (k.quiet) { return { key: 'ver', headline: 'Check in: they may already be sorted' }; }
        if (k.stall || k.drift) {
            return { key: 'esc', headline: 'Escalate to the ' + name(cur) + ' lead, 24-hour deadline',
                loadPct: opts.loadPct === undefined ? null : opts.loadPct };
        }
        if (k.retell) { return { key: 'ctx', headline: 'Share the context passport with ' + name(cur) }; }
        if (result.status === 'verifying') { return { key: 'ver', headline: 'Ask the student if it worked' }; }
        if (result.status === 'resolved') { return { key: null, headline: 'Closed and verified' }; }
        return { key: null, headline: 'Keep watching' };
    }

    return { assess: assess, nextAction: nextAction, similarity: similarity, dayNumber: dayNumber, DEPT: DEPT };
})();

if (typeof module !== 'undefined' && module.exports) { module.exports = EchoCore; }   // for node tests only
