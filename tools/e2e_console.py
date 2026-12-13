"""Click through the live console against a real server: dashboard, case, brief, actions, intake, tracker, XSS.

    python tools/e2e_console.py            (needs playwright + chromium; starts its own server)
"""
import os
import re
import pathlib
import socket
import subprocess
import sys
import time
import urllib.request

from playwright.sync_api import expect, sync_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent


def free_port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> int:
    port = free_port()
    env = {**os.environ, "NEXUS_OPEN_DEMO": "1", "NEXUS_DB": ":memory:", "NEXUS_INTAKE_LIMIT": "1000"}
    env.pop("NEXUS_TOKENS", None)
    srv = subprocess.Popen([sys.executable, "-m", "uvicorn", "nexus.api:app", "--port", str(port)], cwd=ROOT / "backend",
                           env=env, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    base = f"http://127.0.0.1:{port}"
    try:
        for _ in range(50):
            try:
                urllib.request.urlopen(base + "/health", timeout=1)
                break
            except Exception:
                time.sleep(0.2)
        else:
            print("server did not start")
            return 1
        with sync_playwright() as p:
            b = p.chromium.launch()
            pg = b.new_page(viewport={"width": 1280, "height": 900})
            errors = []
            pg.on("console", lambda m: errors.append(m.text) if m.type == "error" else None)
            pg.on("pageerror", lambda e: errors.append(str(e)))
            pg.goto(base + "/app/live.html")
            expect(pg.locator("#status")).to_contain_text("Open demo mode")
            expect(pg.locator("#tiles")).to_contain_text("Failing")
            expect(pg.locator("#insight")).not_to_have_text("Connect to see insights.")
            # cases, brief, evidence
            pg.click("nav.tabs button[data-tab=cases]")
            expect(pg.locator("#list .item").first).to_be_visible()
            pg.fill("#q", "C-1042")
            expect(pg.locator("#list .item")).to_have_count(1)
            pg.click("#list .item")
            expect(pg.locator("#detail")).to_contain_text("Why ECHO flagged it")
            pg.click("#bgo")
            expect(pg.locator("#brief")).to_contain_text("Built from rules")
            expect(pg.locator("#brief")).to_contain_text("Draft message to the student")
            pg.locator("#brief a").first.click()
            expect(pg.locator("#tl li.hit")).to_have_count(1)
            # action
            pg.click(".nba button")
            expect(pg.locator("#status")).to_contain_text(re.compile("Case manager assigned|Escalated|Welfare|Check-in|Context"))
            # advance the clock
            pg.click("nav.tabs button[data-tab=dash]")
            pg.click("#adv")
            expect(pg.locator("#advout")).to_contain_text("Day 1")
            # student intake with hostile text in the name and message
            evil = "<img src=x onerror=window.__pwn=1>"
            pg.click("nav.tabs button[data-tab=intake]")
            pg.fill("#itext", "I cannot pay my hostel fees and I am not sleeping, please help. " + evil)
            pg.fill("#iname", evil)
            pg.click("#ipreview")
            expect(pg.locator("#iout")).to_contain_text("Understood by")
            pg.click("#icreate")
            expect(pg.locator("#iout")).to_contain_text("created")
            token = pg.locator("#iout .msg").inner_text().strip()
            assert len(token) >= 16, "tracking token missing"
            # tracker: look up, then say the help did not work
            pg.click("nav.tabs button[data-tab=track]")
            pg.click("#tgo")
            expect(pg.locator("#tout")).to_contain_text("Did you get the help you needed?")
            pg.click("#tout button.bad")
            expect(pg.locator("#status")).to_contain_text("case manager will see this")
            # a wrong token must not reveal anything
            pg.fill("#ttok", "wrong-token-value")
            pg.click("#tgo")
            expect(pg.locator("#status")).to_contain_text("case not found")
            # the case is now failing for staff, and the hostile text is inert
            pg.click("nav.tabs button[data-tab=cases]")
            pg.select_option("#lv", "failing")
            pg.locator("#list .item", has_text="Anonymous").count()
            pg.fill("#q", "img")
            expect(pg.locator("#list .item").first).to_be_visible()
            pg.locator("#list .item").first.click()
            expect(pg.locator("#detail")).to_contain_text("Failing")
            assert pg.evaluate("window.__pwn") is None, "script ran from student-supplied text"
            assert pg.locator("#detail img, #list img").count() == 0, "student text was rendered as HTML"
            # accessibility: WCAG 2.x A/AA, every tab, light and dark (needs axe-core; CI sets NEXUS_AXE_JS)
            axe_path = os.environ.get("NEXUS_AXE_JS")
            if axe_path:
                axe = pathlib.Path(axe_path).read_text(encoding="utf-8")
                bad = []
                for scheme in ("light", "dark"):
                    ap = b.new_page(viewport={"width": 1280, "height": 900}, color_scheme=scheme)
                    ap.goto(base + "/app/live.html")
                    expect(ap.locator("#tiles")).to_contain_text("Failing")
                    ap.click("nav.tabs button[data-tab=cases]")
                    ap.fill("#q", "C-1042")
                    ap.click("#list .item")
                    ap.click("#bgo")
                    expect(ap.locator("#brief")).to_contain_text("Built from rules")
                    for tabname in ("dash", "cases", "intake", "track"):
                        ap.click(f"nav.tabs button[data-tab={tabname}]")
                        ap.evaluate(axe)
                        res = ap.evaluate("axe.run(document,{runOnly:['wcag2a','wcag2aa','wcag21a','wcag21aa']})")
                        bad += [f"{scheme}/{tabname}: {v['id']} {[n['target'] for n in v['nodes']][:3]}" for v in res["violations"]]
                    ap.close()
                assert not bad, bad
            else:
                print("accessibility check skipped (set NEXUS_AXE_JS to axe.min.js to run it)")
            errors = [e for e in errors if "404 (Not Found)" not in e]   # the wrong-token check is a deliberate 404
            assert not errors, errors
            b.close()
        print("console e2e: ok")
        return 0
    finally:
        srv.terminate()


if __name__ == "__main__":
    sys.exit(main())
