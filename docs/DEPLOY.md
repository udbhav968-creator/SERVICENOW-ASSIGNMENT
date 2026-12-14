# Deploying

Two pieces go live: the **demo** on GitHub Pages (a public link for judges, no account needed) and the **API** on Render. Both deploy from this repository automatically once set up. Setting them up needs your GitHub and Render accounts, so these steps are yours; everything they deploy has been tested locally exactly as the platforms run it.

## 1. Demo on GitHub Pages (2 minutes, once)

1. On GitHub, open the repo → **Settings** → **Pages**.
2. Under **Build and deployment**, set **Source** to **GitHub Actions**.
3. Open the **Actions** tab → **pages** → **Run workflow** (or push any change under `demo/`).
4. When it finishes, the demo is live at **https://udbhav968-creator.github.io/SERVICENOW-ASSIGNMENT/**.

From then on, every push that changes `demo/` republishes it. The workflow is `.github/workflows/pages.yml`.

On Pages the demo has no AI available, so intake uses the built-in rules and says so. Everything else works the same.

## 2. API on Render (5 minutes, once)

1. Sign in at render.com with GitHub, and allow Render to read this repository.
2. **New** → **Blueprint** → pick `SERVICENOW-ASSIGNMENT`. Render reads `render.yaml`.
3. Render asks for **`NEXUS_TOKENS`**. Use long random tokens, not the examples in this repo. For example, generate three on your own computer:
   ```powershell
   python -c "import secrets; print(secrets.token_urlsafe(24))"
   ```
   and enter them as:
   ```
   <token1>=admin::You,<token2>=case_manager::Judges,<token3>=staff:fin:FinanceDemo
   ```
   Give judges only the `case_manager` token. Keep the admin token to yourself.
4. **Apply**. The first build takes a few minutes. Render shows the URL, normally `https://nexus-echo-api.onrender.com` (if that name is taken, Render adds a suffix).
5. Open `<your URL>/` to see the web console (it redirects to `/app/live.html`; paste a staff token in the page header to see staff views). Then check it: open `<your URL>/health`. It should show `"auth":"tokens"`. Then open `<your URL>/docs`, click **Authorize**, paste the judges' token, and try `GET /api/summary`.

### What the free plan means (say this if asked)

* The service **sleeps when idle**. The first request after a quiet spell is slow while it wakes up. Open `/health` a minute before you present.
* There is **no persistent disk** on the free plan. The database lives in `/tmp` and resets to the 38 demo cases on every restart or wake-up. For a demo that is a feature; for real use, attach a Render disk or a managed Postgres.
* Python is pinned to 3.13.5 in `render.yaml`. Render's default is newer than the versions the tests cover.
* Rate limits are per process and in memory (see `docs/AUDIT.md`, A-6).

## 3. ServiceNow

ServiceNow is not "deployed" from here: the pack is installed into an instance. Follow `servicenow/README.md`, then run the smoke test and the two ATF tests. The install and smoke test have been run once on a developer instance and passed (7 of 7); the two ATF tests and a recording have not been done (see `docs/AUDIT.md`, "What is still unverified").

## Checklist before presenting

- [ ] Actions tab: `ci` and `pages` green
- [ ] Demo link opens on a phone
- [ ] `/health` on Render returns `"auth":"tokens"` (open it a minute before you start)
- [ ] The judges' token works in `/docs` → Authorize
- [ ] ServiceNow: smoke test passed on your instance
