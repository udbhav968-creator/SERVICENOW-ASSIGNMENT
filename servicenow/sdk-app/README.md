# NEXUS with ECHO as a ServiceNow app, installed with commands

This folder is the whole scoped application as code, for the official ServiceNow SDK (`@servicenow/sdk`, Fluent): the three tables with every column, choice and index, forms with the event trail and flags on the case, a navigation menu, five roles, ACLs (including the two consent rules), the case-manager property, the `echo.failing` event, the `EchoCore` and `EchoService` script includes, the business rule, the daily scan, and both ATF tests.

It replaces about 40 minutes of clicking in [`../RUNBOOK.md`](../RUNBOOK.md) with about 10 minutes of commands, and ends with a live check that prints PASS or FAIL for each item.

> **Status, honestly.** The logic inside is the same code the rest of the repository tests (30+ Node tests, the Python engine, fuzzing). The scripts that `demo:group`, `demo:data` and `verify` run are tested against the glide mock (`servicenow/tests/sdk_app.test.js`). The real `now-sdk build` (SDK 4.15.0) has compiled this project successfully, on the author's PC and in CI. On 2026-12-14 the author ran every step below on a free developer instance and `npm run verify` printed **7 passed, 0 failed** (see "A real run" further down). If a step fails for you, the error message says what to change.

## What you need

- Node.js **20.18 or newer** (`node --version`). Get it from nodejs.org if needed.
- Your Personal Developer Instance, awake (developer.servicenow.com → *Start building* wakes it), and its admin password.
- Nothing created by hand in Studio for this app. If you started the manual runbook, delete that application first (*System Applications → My Company Applications*), or pass another scope with `--scope`.

## Install (Windows PowerShell, one line at a time)

```powershell
cd C:\Users\Dell\Downloads\SERVICENOW-ASSIGNMENT\servicenow\sdk-app
npm install
npx now-sdk auth --add https://devXXXXX.service-now.com --type basic
npm run setup
npm run build
npm run deploy
npm run demo:group
npm run demo:data
npm run verify
```

What each one does:

| Command | What happens |
|---|---|
| `npm install` | Downloads the ServiceNow SDK into this folder |
| `npx now-sdk auth --add …` | Asks for an alias (type `pdi`), your username (`admin`) and password. The SDK stores them encrypted on your PC; they are never written into this project |
| `npm run setup` | Reads your instance's company code and writes the project for the scope `x_<code>_nexus`. Add `-- --tz Asia/Kolkata` (the default) to change the daily scan's time zone |
| `npm run build` | Compiles and checks everything. Nothing is sent to the instance yet |
| `npm run deploy` | Installs the app on your instance |
| `npm run demo:group` | Creates the group *NEXUS case managers*, gives it the case-manager role, adds you. Runs in global scope because groups are global records |
| `npm run demo:data` | Loads the 38 demo cases, dated relative to today. Running it again does nothing |
| `npm run verify` | The live smoke test, below |

## What success looks like

`npm run verify` should end with:

```
NEXUS with ECHO live check: 7 passed, 0 failed
PASS  install: scope x_1234567_nexus, all three tables exist
PASS  install: case-manager group resolves
PASS  demo data: 38 cases loaded
PASS  engine: all 38 journeys match the demo and the Python engine  (38/38)
PASS  scan: flags written
PASS  scan: failing journeys assigned to the case-manager group
PASS  scan: running it again changes nothing
```

**A real run.** On 2026-12-14, SDK 4.15.0, free developer instance: `deploy` installed the app, `demo:data` seeded 38 cases and 195 events, and `verify` printed `7 passed, 0 failed`, including `engine: all 38 journeys match the demo and the Python engine (38/38)`, `scan: flags written (34 flags)`, `scan: failing journeys assigned to the case-manager group (6/6)` and `scan: running it again changes nothing (34 -> 34 flags)`. Not yet done on the instance: the two ATF tests, the nightly scheduled job running by itself, role-by-role access checks through the UI, the Flow Designer flows, and a screen recording. The run was one smoke test on one developer instance, not a production deployment.

Run `verify` on the same day as `demo:data`: the demo is dated relative to that day.

Then open the instance: **All → NEXUS with ECHO → Failing journeys**. Open *C-1042* (Ananya): the form shows the ECHO level and score, the work note ECHO wrote, and the event trail and flags at the bottom.

## The two ATF tests

They are installed with the app. ATF test execution is switched off on new instances: turn it on at *Automated Test Framework → Administration → Properties* (*Enable test/test suite execution*), then open *Automated Test Framework → Tests*, open each `ECHO:` test and click *Run Test*.

## Things that can go wrong

| Message | What to do |
|---|---|
| `Could not reach your instance` | Run the `auth` line again; check the URL; wake the instance |
| `will not work: a scope here must…` | Your company code is unusually long. Pass a shorter scope: `npm run setup -- --scope x_<code>_nx` |
| `an application with scope … already exists` | You created it in Studio earlier. Delete it, or use another scope |
| A build error | Paste it to whoever is helping you, along with the file and line it names |
| A `FAIL` line in verify | The text in brackets says why. `demo:group` or `demo:data` missing are the common ones |

## Changing it

Do not edit `src/` or `exec/`: `npm run setup` rewrites them. The sources are `template/`, which is generated by `tools/make_sdk_app.py` from `servicenow/schema/tables.json` and the scripts in `servicenow/` (run `make generate` at the repository root). After a change, `npm run setup`, `npm run build`, `npm run deploy` again; the app is updated in place.
