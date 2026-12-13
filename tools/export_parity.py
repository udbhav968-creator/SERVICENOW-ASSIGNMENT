"""Export the demo's seed state and its engine output as test fixtures.

The browser demo (demo/index.html) is the reference implementation of ECHO.
This script loads a *temporary copy* of it with a tiny debug hook, dumps the
case data and what the demo computes for it (day 0 and after 3 simulated
days), and writes JSON fixtures that the Python engine and the ServiceNow
Script Include are both tested against.

Needs: pip install playwright && playwright install chromium
Usage: python tools/export_parity.py
"""
import asyncio
import json
import pathlib
import tempfile
from playwright.async_api import async_playwright

ROOT = pathlib.Path(__file__).resolve().parent.parent
OUT = ROOT / "backend" / "tests" / "fixtures"
HOOK = ("window.__dbg=()=>{const A=S.cases.map(assess);return{day:S.day,cases:S.cases,"
        "expected:A.map(a=>({id:a.c.id,status:a.st,level:a.lv,score:a.r,kinds:a.F.map(f=>f.k),"
        "action:nba(a,A).k,current:cur(a.c),path:path(a.c)}))}};\nrender();\n}")

async def main():
    html = (ROOT / "demo" / "index.html").read_text()
    assert html.count("render();\n}") == 1, "hook anchor changed"
    html = html.replace("render();\n}", HOOK)
    with tempfile.TemporaryDirectory() as td:
        f = pathlib.Path(td) / "demo_hooked.html"
        f.write_text(html)
        async with async_playwright() as p:
            b = await p.chromium.launch()
            pg = await b.new_page()
            await pg.route("**/fonts.g*/**", lambda r: r.abort())
            await pg.goto(f.as_uri())
            await pg.wait_for_timeout(400)
            OUT.mkdir(parents=True, exist_ok=True)
            for day in (0, 3):
                while (await pg.evaluate("window.__dbg().day")) < day:
                    await pg.click("#adv")
                d = await pg.evaluate("window.__dbg()")
                (OUT / f"state_day{day}.json").write_text(json.dumps({"day": d["day"], "cases": d["cases"]}, indent=1))
                (OUT / f"expected_day{day}.json").write_text(json.dumps(d["expected"], indent=1))
                print(f"day {day}: {len(d['cases'])} cases exported")
            await b.close()

asyncio.run(main())
