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
            # the offline demo page and the API run separate engines: their replay numbers must agree
            import json
            waiting = json.load(urllib.request.urlopen(base + "/api/insights"))["waiting"]
            dp = b.new_page(viewport={"width": 1280, "height": 900})
            dp.goto(base + "/app/index.html#command")
            expect(dp.locator("#truth")).to_contain_text(f"{waiting['total_days']} student-days in total; the longest {waiting['longest_days']} days")
            dp.goto(base + "/app/index.html#case-1042")
            flagged_for = json.load(urllib.request.urlopen(base + "/api/cases/C-1042/replay"))["flagged_for_days"]
            expect(dp.locator("#rpSum")).to_contain_text(f"{flagged_for} day(s) ago")
            dp.click("#rpPlay")
            expect(dp.locator("#rpOut")).to_contain_text("This is the day ECHO would have raised this journey.", timeout=20000)
            dp.close()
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
            # replay: the bar, the day ECHO would have raised it, and Play
            pg.click("#rgo")
            expect(pg.locator("#replay")).to_contain_text("ECHO would have flagged this journey on day")
            pg.locator("#replay input[type=range]").fill("0")
            expect(pg.locator("#replay .frame")).to_contain_text("Day -16")
            expect(pg.locator("#replay .strip .cell.failing").first).to_be_visible()
            pg.click("#replay button:has-text('Play')")
            expect(pg.locator("#replay")).to_contain_text("This is the day ECHO would have raised this journey.", timeout=20000)
            # action
            pg.click(".nba button")
            expect(pg.locator("#status")).to_contain_text(re.compile("Case manager assigned|Escalated|Welfare|Check-in|Context"))
            # advance the clock
            pg.click("nav.tabs button[data-tab=dash]")
            pg.click("#adv")
            expect(pg.locator("#advout")).to_contain_text("Day 1")
            expect(pg.locator("#tiles")).to_contain_text("Student-days flagged")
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
            expect(pg.locator("#tout")).to_contain_text("you are here")
            expect(pg.locator("#tout")).to_contain_text("14416")
            assert "score" not in pg.inner_text("#tout").lower()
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
            # guided tour: walk all ten steps; each must load and spotlight something
            pg.click("nav.tabs button[data-tab=dash]")
            pg.click("#tourbtn")
            for n in range(1, 11):
                expect(pg.locator("#tour")).to_contain_text(f"{n} of 10")
                expect(pg.locator("#tourtxt")).not_to_have_text("Loading…")
                expect(pg.locator(".spot")).to_have_count(1)
                assert "could not load" not in pg.inner_text("#tourtxt")
                if n < 10:
                    pg.click("#tnext")
            pg.click("#tour button:has-text('Finish')")
            expect(pg.locator("#tour")).to_be_hidden()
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
                    ap.click("#rgo")
                    expect(ap.locator("#replay")).to_contain_text("ECHO would have flagged")
                    ap.locator("#replay input[type=range]").fill("8")
                    for tabname in ("dash", "cases", "intake", "track"):
                        ap.click(f"nav.tabs button[data-tab={tabname}]")
                        ap.evaluate(axe)
                        res = ap.evaluate("axe.run(document,{runOnly:['wcag2a','wcag2aa','wcag21a','wcag21aa']})")
                        bad += [f"{scheme}/{tabname}: {v['id']} {[n['target'] for n in v['nodes']][:3]}" for v in res["violations"]]
                    ap.click("#tourbtn")                       # with the tour panel and a spotlight on screen
                    expect(ap.locator("#tour")).to_contain_text("1 of 10")
                    for n in range(1, 10):
                        expect(ap.locator("#tourtxt")).not_to_have_text("Loading…")
                        if n in (1, 6, 9):
                            ap.evaluate(axe)
                            res = ap.evaluate("axe.run(document,{runOnly:['wcag2a','wcag2aa','wcag21a','wcag21aa']})")
                            bad += [f"{scheme}/tour{n}: {v['id']} {[x['target'] for x in v['nodes']][:3]}" for v in res["violations"]]
                        ap.click("#tnext")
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
