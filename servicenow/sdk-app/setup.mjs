#!/usr/bin/env node
// Prepares this ServiceNow SDK project for YOUR instance.
//
//   node setup.mjs                      look up your company code and use the scope x_<code>_nexus
//   node setup.mjs --scope x_1234_nexus use this scope
//   node setup.mjs --tz Asia/Kolkata    the university's time zone for the daily scan (default Asia/Kolkata)
//   node setup.mjs --scope x_nexus --offline   no instance needed (used by CI to check the build)
//
// It writes src/ and exec/ from template/, with the placeholder scope x_nexus replaced by yours,
// and now.config.json. Run it again any time; it never touches src/fluent/generated (the sys_id keys).
import { spawnSync } from 'node:child_process'
import { randomBytes } from 'node:crypto'
import fs from 'node:fs'
import path from 'node:path'
import { fileURLToPath } from 'node:url'

const HERE = path.dirname(fileURLToPath(import.meta.url))
const PLACEHOLDER = 'x_nexus'
const SDK_BIN = path.join(HERE, 'node_modules', '@servicenow', 'sdk', 'bin', 'index.js')

function arg(name, fallback = '') {
    const i = process.argv.indexOf(`--${name}`)
    return i > -1 && process.argv[i + 1] && !process.argv[i + 1].startsWith('--') ? process.argv[i + 1] : fallback
}
const offline = process.argv.includes('--offline')
function stop(msg) { console.error(`\n${msg}\n`); process.exit(1) }

/** Runs `now-sdk <args>` with node directly (no shell, so ^ and quotes survive on Windows). Returns stdout or null. */
function sdk(args) {
    const r = spawnSync(process.execPath, [SDK_BIN, ...args], { cwd: HERE, encoding: 'utf8' })
    if (r.status !== 0) { return null }
    const lines = String(r.stdout).split(/\r?\n/).map((l) => l.trim()).filter(Boolean)
    return lines.length ? lines[lines.length - 1] : ''
}

if (!offline && !fs.existsSync(SDK_BIN)) { stop('Run "npm install" in this folder first.') }

// ---- 1. the scope
let scope = arg('scope')
if (!scope) {
    if (offline) { stop('--offline needs --scope.') }
    const code = sdk(['query', 'sys_properties', '-q', 'name=glide.appcreator.company.code', '-f', 'value',
        '--select', 'records[0].value', '-o', 'raw'])
    if (code === null) {
        stop('Could not reach your instance. Connect the SDK to it first (it asks for your password and stores it\n'
            + 'encrypted on this PC; it is never written into this project):\n\n'
            + '    npx now-sdk auth --add https://devXXXXX.service-now.com --type basic\n\n'
            + 'Then run "npm run setup" again. Or pass the scope yourself: node setup.mjs --scope x_<code>_nexus')
    }
    if (!/^[a-z0-9]+$/.test(code)) { stop(`Unexpected company code "${code}". Pass the scope yourself: node setup.mjs --scope x_<code>_nexus`) }
    scope = `x_${code}_nexus`
    if (scope.length > 17) { scope = `x_${code}_nx` }
    console.log(`Company code ${code}: scope ${scope}`)
}
// Scopes are at most 18 characters; table names at most 30, and the longest table adds 13 ("_support_case").
if (!/^x_[a-z0-9_]+$/.test(scope) || scope.length > 17 || scope.endsWith('_')) {
    stop(`"${scope}" will not work: a scope here must look like x_<code>_nexus, use a-z 0-9 _ and be at most 17 characters.`)
}

// ---- 2. the application id: reuse it if this project or the instance already has the app
const configPath = path.join(HERE, 'now.config.json')
let scopeId = ''
if (fs.existsSync(configPath)) {
    const old = JSON.parse(fs.readFileSync(configPath, 'utf8'))
    if (old.scope === scope) { scopeId = old.scopeId }
}
if (!scopeId && !offline) {
    const existing = sdk(['query', 'sys_scope', '-q', `scope=${scope}`, '-f', 'sys_id', '--select', 'records[0].sys_id', '-o', 'raw'])
    if (existing && /^[0-9a-f]{32}$/.test(existing)) {
        scopeId = existing
        console.log(`Note: an application with scope ${scope} already exists on your instance. "npm run deploy" will update it.\n`
            + '      If you built parts of it by hand in Studio, delete that application first or use another scope (--scope).')
    }
}
if (!scopeId) { scopeId = randomBytes(16).toString('hex') }   // a new application id, as "now-sdk init" makes one

// ---- 3. write the project
const tz = arg('tz', 'Asia/Kolkata')
let written = 0
function copyTree(from, to) {
    for (const entry of fs.readdirSync(from, { withFileTypes: true })) {
        const src = path.join(from, entry.name), dst = path.join(to, entry.name)
        if (entry.isDirectory()) { copyTree(src, dst); continue }
        const text = fs.readFileSync(src, 'utf8').replaceAll(PLACEHOLDER, scope).replaceAll('__NEXUS_TZ__', tz)
        fs.mkdirSync(to, { recursive: true })
        fs.writeFileSync(dst, text)
        written++
    }
}
copyTree(path.join(HERE, 'template', 'fluent'), path.join(HERE, 'src', 'fluent'))
copyTree(path.join(HERE, 'template', 'scripts'), path.join(HERE, 'src', 'scripts'))
copyTree(path.join(HERE, 'template', 'exec'), path.join(HERE, 'exec'))
fs.writeFileSync(configPath, JSON.stringify({
    scope,
    scopeId,
    name: 'NEXUS with ECHO',
    description: 'Student support orchestration with ECHO, which catches failing referral journeys',
    npmUpdateCheck: false,
}, null, 4) + '\n')

console.log(`\nReady: ${written} files for scope ${scope}, daily scan in ${tz}.\n
Next:
    npm run build        compile and check
    npm run deploy       install the app on your instance
    npm run demo:group   create the "NEXUS case managers" group and add you
    npm run demo:data    load the 38 demo cases (dated relative to today)
    npm run verify       the live smoke test: every line should say PASS
`)
