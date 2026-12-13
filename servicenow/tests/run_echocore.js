// stdin: JSON [{events, urgency, day}] -> stdout: JSON [{status, level, score, kinds, details, action} | {error}]
// Used by tools/fuzz_engines.py to compare EchoCore with the Python engine on random journeys.
const EchoCore = require('../script_includes/EchoCore.js');
let buf = '';
process.stdin.on('data', (d) => { buf += d; });
process.stdin.on('end', () => {
    const out = JSON.parse(buf).map((c) => {
        try {
            const r = EchoCore.assess({ events: c.events, urgency: c.urgency, day: c.day });
            return { status: r.status, level: r.level, score: r.score, kinds: r.findings.map((f) => f.k),
                details: r.findings.map((f) => f.x), action: EchoCore.nextAction(r, c.urgency).key };
        } catch (e) { return { error: String(e && e.message || e) }; }
    });
    process.stdout.write(JSON.stringify(out));
});
